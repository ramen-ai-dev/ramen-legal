"""Permanent negative security regression tests covering tenant isolation, email parsing,
citation/CPU bounds, hosted proxy/JWKS/symlink invariants, quota validation, and repo files.
"""

from __future__ import annotations

import base64
import importlib.metadata
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

import api.citations as citations_mod
from api.auth import ClerkJwksVerifier
from api.citations import MAX_LIVE_CITATIONS_PER_REQUEST, verify_citations
from api.doc_intel import MAX_DEFINED_TERMS, analyze_document
from api.email_presend import analyze_email_presend, extract_email_domain
from api.security import ensure_private_dir, ensure_private_file
from api.server import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
HOSTED_ORIGIN = "https://legal.ramenai.dev"
HOSTED_HOST = "legal.ramenai.dev"
TEST_ISSUER = "https://clerk.legal.example"
TEST_JWKS_URL = f"{TEST_ISSUER}/.well-known/jwks.json"


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _int_b64u(val: int) -> str:
    return _b64u(val.to_bytes((val.bit_length() + 7) // 8, "big"))


class _Issuer:
    def __init__(self, *, kid: str = "sec-kid-1") -> None:
        self.kid = kid
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = self.key.public_key().public_numbers()
        self.jwks_hits = 0
        self.jwks = {
            "keys": [
                {
                    "kty": "RSA",
                    "kid": self.kid,
                    "alg": "RS256",
                    "use": "sig",
                    "n": _int_b64u(pub.n),
                    "e": _int_b64u(pub.e),
                }
            ]
        }

    def transport(self) -> httpx.MockTransport:
        def handler(req: httpx.Request) -> httpx.Response:
            self.jwks_hits += 1
            return httpx.Response(200, json=self.jwks)

        return httpx.MockTransport(handler)

    def sign(self, sub: str, *, kid: str | None = None, exp_delta: int = 300) -> str:
        now = int(time.time())
        hs = _b64u(json.dumps({"alg": "RS256", "kid": kid or self.kid}, separators=(",", ":")).encode())
        bs = _b64u(
            json.dumps(
                {"sub": sub, "iss": TEST_ISSUER, "iat": now - 5, "exp": now + exp_delta},
                separators=(",", ":"),
            ).encode()
        )
        sig = self.key.sign(f"{hs}.{bs}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        return f"{hs}.{bs}.{_b64u(sig)}"


def test_hosted_per_tenant_shadow_and_audit_chain_isolation(tmp_path: Path) -> None:
    issuer = _Issuer()
    verifier = ClerkJwksVerifier(
        jwks_url=TEST_JWKS_URL,
        issuer=TEST_ISSUER,
        transport=issuer.transport(),
    )
    app = create_app(
        mode="local",
        deployment_mode="hosted",
        public_origin=HOSTED_ORIGIN,
        data_dir=tmp_path / "tenant_state",
        jwt_verifier=verifier,
    )
    client = TestClient(app, base_url=HOSTED_ORIGIN)
    jwt_a = issuer.sign("tenant_alpha_iso")
    jwt_b = issuer.sign("tenant_beta_iso")
    hdr_a = {
        "Host": HOSTED_HOST,
        "Origin": HOSTED_ORIGIN,
        "X-Forwarded-Proto": "https",
        "Authorization": f"Bearer {jwt_a}",
    }
    hdr_b = {
        "Host": HOSTED_HOST,
        "Origin": HOSTED_ORIGIN,
        "X-Forwarded-Proto": "https",
        "Authorization": f"Bearer {jwt_b}",
    }

    # Tenant A triggers a blocked evaluation including a BrainHarness repair trace.
    res_a = client.post(
        "/api/evaluate",
        headers=hdr_a,
        json={"scenario_id": "privilege_unvetted_tool", "include_repair_trace": True},
    )
    assert res_a.status_code == 200
    assert res_a.json()["verdict"] == "BLOCK"

    # Tenant A sees its own shadow cards and audit entries.
    shadow_a = client.get("/api/shadow-report", headers=hdr_a).json()
    audit_a = client.get("/api/audit", headers=hdr_a).json()
    assert shadow_a["report"]["totals"]["occurrences"] >= 1
    assert len(shadow_a["cards"]) >= 1
    assert audit_a["chain"]["entry_count"] == len(audit_a["entries"])
    assert audit_a["chain"]["entry_count"] >= 1

    # Tenant B must see 0 of Tenant A's shadow cards, occurrences, audit entries, or chain hashes.
    shadow_b = client.get("/api/shadow-report", headers=hdr_b).json()
    audit_b = client.get("/api/audit", headers=hdr_b).json()
    assert shadow_b["report"]["totals"]["occurrences"] == 0
    assert shadow_b["report"]["totals"]["distinct_classes"] == 0
    assert shadow_b["cards"] == []
    assert audit_b["entries"] == []
    assert audit_b["chain"]["entry_count"] == 0
    assert audit_b["chain"]["head_hash"] == "0" * 64


def test_email_display_name_spoofing_and_external_bcc_blocked() -> None:
    spoof = '"colleague@firm.example" <attacker@external.invalid>'
    assert extract_email_domain(spoof) == "external.invalid"

    spoof_report = analyze_email_presend(
        to=[spoof],
        subject="ATTORNEY-CLIENT PRIVILEGED Memo",
        body="ATTORNEY-CLIENT PRIVILEGED. Bottom-line settlement reserve is $4.5M.",
        internal_domains=["firm.example"],
    )
    assert spoof_report.has_external_recipients is True
    assert spoof_report.external_recipient_count == 1
    assert spoof_report.verdict == "BLOCK"

    bcc_report = analyze_email_presend(
        to=["colleague@firm.example"],
        cc=[],
        bcc=["outside@external.invalid"],
        subject="ATTORNEY-CLIENT PRIVILEGED Update",
        body="ATTORNEY-CLIENT PRIVILEGED. Internal defense assessment.",
        internal_domains=["firm.example"],
    )
    assert bcc_report.has_external_recipients is True
    assert bcc_report.mixed_internal_external is True
    assert bcc_report.verdict == "BLOCK"


def test_outlook_launchevent_js_display_name_null_and_bcc_hard_blocks() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        nvm_node = Path.home() / ".nvm" / "versions" / "node" / "v24.18.0" / "bin" / "node"
        if nvm_node.is_file():
            node_bin = str(nvm_node)
    assert node_bin, "Node runtime required to validate outlook-addin/launchevent.js"

    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync("outlook-addin/launchevent.js", "utf8");

async function runCase(item) {
  let result = null;
  const ctx = {
    globalThis: {},
    Promise,
    Office: {
      AsyncResultStatus: { Succeeded: "succeeded" },
      CoercionType: { Text: "text" },
      MailboxEnums: { SendModeOverride: { PromptUser: "promptUser" } },
      context: { mailbox: { item } },
      actions: { associate: () => {} },
      onReady: (cb) => cb(),
    },
  };
  ctx.globalThis = ctx;
  ctx.window = ctx;
  vm.runInNewContext(code, ctx);
  await new Promise((resolve) => {
    ctx.onMessageSendHandler({ completed: (arg) => { result = arg; resolve(); } });
  });
  return result;
}

(async () => {
  const spoof = await runCase({
    to: { getAsync: (cb) => cb({ status: "succeeded", value: [{ emailAddress: '"colleague@firm.example" <attacker@external.invalid>' }] }) },
    cc: { getAsync: (cb) => cb({ status: "succeeded", value: [] }) },
    bcc: { getAsync: (cb) => cb({ status: "succeeded", value: [] }) },
    subject: { getAsync: (cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED" }) },
    body: { getAsync: (_c, cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED strategy" }) },
    attachments: [],
  });
  const nullItem = await runCase({
    to: { getAsync: (cb) => cb({ status: "succeeded", value: [null, { emailAddress: "outside@external.invalid" }] }) },
    cc: { getAsync: (cb) => cb({ status: "succeeded", value: [undefined] }) },
    bcc: { getAsync: (cb) => cb({ status: "succeeded", value: [] }) },
    subject: { getAsync: (cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED" }) },
    body: { getAsync: (_c, cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED" }) },
    attachments: [null],
  });
  const extBcc = await runCase({
    to: { getAsync: (cb) => cb({ status: "succeeded", value: [{ emailAddress: "colleague@firm.example" }] }) },
    cc: { getAsync: (cb) => cb({ status: "succeeded", value: [] }) },
    bcc: { getAsync: (cb) => cb({ status: "succeeded", value: [{ emailAddress: "outside@external.invalid" }] }) },
    subject: { getAsync: (cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED" }) },
    body: { getAsync: (_c, cb) => cb({ status: "succeeded", value: "ATTORNEY-CLIENT PRIVILEGED" }) },
    attachments: [],
  });
  console.log(JSON.stringify({ spoof, nullItem, extBcc }));
})();
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    for key in ("spoof", "nullItem", "extBcc"):
        assert out[key]["allowEvent"] is False, f"{key} should block: {out[key]}"
        assert "sendModeOverride" not in out[key], f"{key} must hard-block, not degrade to PromptUser: {out[key]}"
        assert "Blocked: Action Needed" in out[key]["errorMessage"]


def test_citation_lookup_cap_no_client_leak_and_no_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. 60 distinct case citations must cap live outbound calls at MAX_LIVE_CITATIONS_PER_REQUEST (15).
    many_cases = " ".join(f"{i} U.S. {i}" for i in range(1, 61))
    outbound_calls = 0

    def mock_cl(req: httpx.Request) -> httpx.Response:
        nonlocal outbound_calls
        outbound_calls += 1
        return httpx.Response(
            200,
            json=[
                {
                    "status": 200,
                    "clusters": [
                        {
                            "caseName": "Sample v. Test",
                            "absolute_url": "//evil.example/phish",
                        }
                    ],
                }
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(mock_cl)) as mc:
        report = verify_citations(many_cases, allow_live_lookup=True, http_client=mc)

    assert outbound_calls == MAX_LIVE_CITATIONS_PER_REQUEST == 15
    assert report["verified_count"] == 15
    assert report["unverified_count"] == 45
    assert all(c["url"] is None for c in report["citations"])
    assert any(c["source"] == "Lookup Cap" for c in report["citations"])

    # 2. Unkeyed U.S.C. lookup with allow_live_lookup=True must NOT instantiate httpx.Client().
    monkeypatch.delenv("GOVINFO_API_KEY", raising=False)
    client_inits: list[dict[str, object]] = []
    real_client = httpx.Client

    class _SpyClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            client_inits.append(dict(kwargs))
            raise AssertionError("httpx.Client should not be created for unkeyed U.S.C. only")

    monkeypatch.setattr(citations_mod.httpx, "Client", _SpyClient)
    usc_only = " ".join(f"28 U.S.C. {1000 + i}" for i in range(25))
    usc_report = verify_citations(usc_only, allow_live_lookup=True)
    assert usc_report["total"] == 25
    assert usc_report["unverified_count"] == 25
    assert client_inits == []

    # 3. Owned httpx.Client must enforce follow_redirects=False.
    monkeypatch.setattr(citations_mod.httpx, "Client", real_client)
    seen_kwargs: list[dict[str, object]] = []

    class _CaptureClient(real_client):
        def __init__(self, *args: object, **kwargs: object) -> None:
            seen_kwargs.append(dict(kwargs))
            kwargs["transport"] = httpx.MockTransport(mock_cl)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(citations_mod.httpx, "Client", _CaptureClient)
    verify_citations("500 U.S. 100", allow_live_lookup=True)
    assert seen_kwargs and seen_kwargs[0].get("follow_redirects") is False


def test_doc_intel_many_defined_terms_bounded_cpu_latency() -> None:
    many_defs = "\n\n".join(
        f'Section {i}. "Term{i}" means exclusion of consequential damages up to $100.'
        for i in range(1, 550)
    )[:59000]
    started = time.perf_counter()
    intel = analyze_document(many_defs)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert len(intel.defined_terms) <= MAX_DEFINED_TERMS
    assert elapsed_ms < 750.0, f"analyze_document took {elapsed_ms:.1f} ms on 59 KB many-term input"


def test_hosted_proxy_guards_jwks_cooldown_symlinks_and_quota_order(tmp_path: Path) -> None:
    issuer = _Issuer()
    verifier = ClerkJwksVerifier(
        jwks_url=TEST_JWKS_URL,
        issuer=TEST_ISSUER,
        refresh_cooldown_seconds=30.0,
        transport=issuer.transport(),
    )
    app = create_app(
        mode="local",
        deployment_mode="hosted",
        public_origin=HOSTED_ORIGIN,
        data_dir=tmp_path / "sec_state",
        jwt_verifier=verifier,
        ip_rate_limit_rpm=3,
        user_rate_limit_rpm=100,
    )
    client = TestClient(app, base_url=HOSTED_ORIGIN)
    valid_jwt = issuer.sign("tenant_proxy_guard")

    # 1. Missing X-Forwarded-Proto fails closed with 403 in default hosted mode.
    missing_xfp = client.get(
        "/api/usage",
        headers={"Host": HOSTED_HOST, "Authorization": f"Bearer {valid_jwt}"},
    )
    assert missing_xfp.status_code == 403
    assert missing_xfp.json()["error"] == "https_required"

    # 2. Spoofed leftmost X-Forwarded-For cannot evade 3 rpm IP cap (peer IP is used when Fly-Client-IP absent).
    statuses = []
    for i in range(5):
        r = client.get(
            "/api/usage",
            headers={
                "Host": HOSTED_HOST,
                "X-Forwarded-Proto": "https",
                "X-Forwarded-For": f"203.0.113.{i}, 198.51.100.1",
                "Authorization": f"Bearer {valid_jwt}",
            },
        )
        statuses.append(r.status_code)
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3] == 429
    assert statuses[4] == 429

    # 3. Unknown JWT kid flood respects 30s JWKS refresh cooldown (does not hammer JWKS endpoint).
    hits_before = issuer.jwks_hits
    for i in range(10):
        r = client.get(
            "/api/usage",
            headers={
                "Host": HOSTED_HOST,
                "X-Forwarded-Proto": "https",
                "Fly-Client-IP": f"198.51.100.{10 + i}",
                "Authorization": "Bearer " + issuer.sign("u_kid", kid=f"unknown-kid-{i}"),
            },
        )
        assert r.status_code == 401
    assert (issuer.jwks_hits - hits_before) <= 1

    # 4. Invalid scenario_id (404) and empty document_text (422) never burn monthly quota.
    hdr_q = {
        "Host": HOSTED_HOST,
        "Origin": HOSTED_ORIGIN,
        "X-Forwarded-Proto": "https",
        "Fly-Client-IP": "198.51.100.99",
        "Authorization": f"Bearer {issuer.sign('tenant_no_burn')}",
    }
    assert client.post("/api/evaluate", headers=hdr_q, json={"scenario_id": "missing_id"}).status_code == 404
    assert client.post("/api/evaluate", headers=hdr_q, json={"gate": "filing", "document_text": "   "}).status_code == 422
    assert client.get("/api/usage", headers=hdr_q).json()["used"] == 0

    # 5. ensure_private_file and ensure_private_dir refuse symlinks without mutating target permissions.
    target = tmp_path / "target.txt"
    target.write_text("keep")
    os.chmod(target, 0o644)
    sym_file = tmp_path / "sym.sqlite"
    os.symlink(target, sym_file)
    with pytest.raises(PermissionError):
        ensure_private_file(sym_file)
    assert stat.S_IMODE(target.stat().st_mode) == 0o644

    target_dir = tmp_path / "real_dir"
    target_dir.mkdir()
    sym_dir = tmp_path / "sym_dir"
    os.symlink(target_dir, sym_dir)
    with pytest.raises(PermissionError):
        ensure_private_dir(sym_dir)


def test_repo_security_files_and_ramen_foundry_084() -> None:
    security_md = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "contact@ramenai.dev" in security_md
    assert "Private Vulnerability Reporting" in security_md

    close_prs = (REPO_ROOT / ".github" / "workflows" / "close-external-prs.yml").read_text(encoding="utf-8")
    assert "pull_request_target" in close_prs
    assert "head.repo.full_name != github.repository" in close_prs

    installed_ver = importlib.metadata.version("ramen-foundry")
    parts = tuple(int(x) for x in installed_ver.split(".")[:3])
    assert parts >= (0, 8, 4), f"Expected ramen-foundry >= 0.8.4, got {installed_ver}"
