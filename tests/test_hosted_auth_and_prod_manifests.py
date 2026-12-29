"""Milestone 4 offline tests: hosted JWKS auth, per-user quota, rate limits, privacy, prod manifests, and container config."""

from __future__ import annotations

import base64
import json
import logging
import re
import stat
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from api.auth import ClerkJwksVerifier, sha256_user_digest
from api.server import create_app
from scripts.build_manifests import (
    DEFAULT_PROD_ORIGIN,
    DEFAULT_SUPPORT_URL,
    OUTLOOK_DEV_GUID,
    OUTLOOK_PROD_GUID,
    WORD_DEV_GUID,
    WORD_PROD_GUID,
    render_prod_manifest,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TEST_ISSUER = "https://clerk.legal.example"
TEST_JWKS_URL = f"{TEST_ISSUER}/.well-known/jwks.json"
HOSTED_ORIGIN = "https://legal.ramenai.dev"
HOSTED_HOST = "legal.ramenai.dev"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _int_to_b64url(val: int) -> str:
    length = (val.bit_length() + 7) // 8
    return _b64url(val.to_bytes(length, "big"))


class EphemeralRsaIssuer:
    """Offline RSA-2048 JWT issuer + mocked httpx JWKS transport."""

    def __init__(self, *, kid: str = "clerk-kid-1", issuer: str = TEST_ISSUER) -> None:
        self.kid = kid
        self.issuer = issuer
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub_numbers = self.private_key.public_key().public_numbers()
        self.jwks_payload = {
            "keys": [
                {
                    "kty": "RSA",
                    "kid": self.kid,
                    "alg": "RS256",
                    "use": "sig",
                    "n": _int_to_b64url(pub_numbers.n),
                    "e": _int_to_b64url(pub_numbers.e),
                }
            ]
        }

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == TEST_JWKS_URL:
                return httpx.Response(200, json=self.jwks_payload)
            return httpx.Response(404, json={"error": "not_found"})

        return httpx.MockTransport(handler)

    def sign(
        self,
        *,
        sub: str = "user_alpha_001",
        iss: str | None = None,
        exp: int | None = None,
        iat: int | None = None,
        nbf: int | None = None,
        aud: str | list[str] | None = None,
        alg: str = "RS256",
        kid: str | None = None,
        corrupt_sig: bool = False,
    ) -> str:
        now = int(time.time())
        header: dict[str, object] = {"alg": alg, "typ": "JWT"}
        if kid is not None:
            header["kid"] = kid
        else:
            header["kid"] = self.kid
        claims: dict[str, object] = {
            "sub": sub,
            "iss": self.issuer if iss is None else iss,
            "iat": (now - 10) if iat is None else iat,
            "exp": (now + 300) if exp is None else exp,
        }
        if nbf is not None:
            claims["nbf"] = nbf
        if aud is not None:
            claims["aud"] = aud

        head_seg = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        body_seg = _b64url(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{head_seg}.{body_seg}".encode("ascii")
        sig = self.private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        if corrupt_sig:
            sig = bytes([sig[0] ^ 0xFF]) + sig[1:]
        return f"{head_seg}.{body_seg}.{_b64url(sig)}"


def _build_hosted_client(
    tmp_path: Path,
    rsa_issuer: EphemeralRsaIssuer,
    *,
    audience: str | None = None,
    clerk_frontend_api_url: str = "https://clerk.legal.ramenai.dev",
    ip_rpm: int = 200,
    user_rpm: int = 200,
    monthly_limit: int = 20,
) -> TestClient:
    verifier = ClerkJwksVerifier(
        jwks_url=TEST_JWKS_URL,
        issuer=TEST_ISSUER,
        audience=audience,
        transport=rsa_issuer.transport(),
    )
    app = create_app(
        mode="local",
        deployment_mode="hosted",
        public_origin=HOSTED_ORIGIN,
        data_dir=tmp_path / "hosted_state",
        jwt_verifier=verifier,
        clerk_publishable_key="pk_test_isolated_legal_demo",
        clerk_frontend_api_url=clerk_frontend_api_url,
        ip_rate_limit_rpm=ip_rpm,
        user_rate_limit_rpm=user_rpm,
        monthly_limit=monthly_limit,
    )
    return TestClient(app, base_url=HOSTED_ORIGIN)


def test_hosted_health_and_public_routes_and_csp(tmp_path: Path) -> None:
    issuer = EphemeralRsaIssuer()
    client = _build_hosted_client(tmp_path, issuer)

    # /health bypasses Host allowlist so Fly.io internal probes succeed cleanly.
    health = client.get("/health", headers={"Host": "10.0.0.9:8080"})
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["mode"] == "hosted"

    # Root HTML injects hosted deploymentMode and empty local token.
    root = client.get("/", headers={"Host": HOSTED_HOST, "X-Forwarded-Proto": "https"})
    assert root.status_code == 200
    assert '"deploymentMode":"hosted"' in root.text
    assert '"token":""' in root.text
    csp = root.headers.get("content-security-policy", "")
    assert "script-src" in csp
    assert "connect-src" in csp
    assert "frame-src" in csp
    assert "img-src" in csp
    assert "worker-src 'self' blob:" in csp
    assert "https://clerk.legal.ramenai.dev" in csp
    assert "https://accounts.legal.ramenai.dev" in csp
    assert "https://*.protect.clerk.com:*" in csp
    assert "https://challenges.cloudflare.com" in csp
    assert "https://img.clerk.com" in csp
    assert "https://clerk-telemetry.com" in csp
    assert "frame-ancestors" in csp
    assert HOSTED_ORIGIN in csp
    assert "https://*.officeapps.live.com" in csp
    assert "https://*.office.com" in csp
    assert "strict-transport-security" in root.headers

    # /auth/dialog is publicly reachable, loads Clerk Core 3 (@clerk/ui@1 + @clerk/clerk-js@6),
    # and delivers tokens via messageParent without browser storage or cookie writes.
    dialog = client.get("/auth/dialog", headers={"Host": HOSTED_HOST})
    assert dialog.status_code == 200
    assert "Office.context.ui.messageParent" in dialog.text
    assert "/npm/@clerk/ui@1/dist/ui.browser.js" in dialog.text
    assert "/npm/@clerk/clerk-js@6/dist/clerk.browser.js" in dialog.text
    assert "@clerk/clerk-js@5" not in dialog.text
    assert "localStorage" not in dialog.text
    assert "sessionStorage" not in dialog.text
    assert "document.cookie" not in dialog.text

    # Frontend hostedAuth.ts uses Clerk Core 3 and never writes JWTs to storage or app cookies.
    hosted_auth_src = (REPO_ROOT / "web" / "src" / "lib" / "hostedAuth.ts").read_text(encoding="utf-8")
    assert "/npm/@clerk/ui@1/dist/ui.browser.js" in hosted_auth_src
    assert "/npm/@clerk/clerk-js@6/dist/clerk.browser.js" in hosted_auth_src
    assert "@clerk/clerk-js@5" not in hosted_auth_src
    assert "localStorage" not in hosted_auth_src
    assert "sessionStorage" not in hosted_auth_src
    assert re.search(r"document\.cookie\s*=", hosted_auth_src) is None

    # Dynamic custom CLERK_FRONTEND_API_URL updates CSP without hardcoding.
    custom_client = _build_hosted_client(
        tmp_path / "custom",
        issuer,
        clerk_frontend_api_url="https://clerk.custom-firm.example",
    )
    custom_csp = custom_client.get("/", headers={"Host": HOSTED_HOST}).headers.get("content-security-policy", "")
    assert "https://clerk.custom-firm.example" in custom_csp
    assert "https://accounts.custom-firm.example" in custom_csp

    # Unlisted Host rejected with 403.
    bad_host = client.get("/", headers={"Host": "evil.example"})
    assert bad_host.status_code == 403


def test_hosted_jwt_verification_rejects_all_invalid_tokens(tmp_path: Path) -> None:
    issuer = EphemeralRsaIssuer()
    client = _build_hosted_client(tmp_path, issuer, audience="ramen-legal")
    base_headers = {"Host": HOSTED_HOST, "X-Forwarded-Proto": "https"}

    # Missing header on all 5 /api/* routes -> 401
    for method, route in (
        ("GET", "/api/usage"),
        ("GET", "/api/audit"),
        ("GET", "/api/shadow-report"),
        ("POST", "/api/precheck"),
        ("POST", "/api/evaluate"),
    ):
        resp = client.request(method, route, headers=base_headers, json={"text": "hello"} if method == "POST" else None)
        assert resp.status_code == 401, f"{method} {route} expected 401, got {resp.status_code}"
        assert "bearer" in resp.headers.get("www-authenticate", "").lower()

    now = int(time.time())
    bad_tokens = [
        ("non_bearer", "Basic dXNlcjpwYXNz"),
        ("malformed", "Bearer not-a-jwt"),
        ("wrong_alg", "Bearer " + issuer.sign(alg="HS256", aud="ramen-legal")),
        ("unknown_kid", "Bearer " + issuer.sign(kid="unknown-kid", aud="ramen-legal")),
        ("bad_sig", "Bearer " + issuer.sign(corrupt_sig=True, aud="ramen-legal")),
        ("expired", "Bearer " + issuer.sign(exp=now - 60, aud="ramen-legal")),
        ("future_nbf", "Bearer " + issuer.sign(nbf=now + 600, aud="ramen-legal")),
        ("wrong_issuer", "Bearer " + issuer.sign(iss="https://other-app.clerk.example", aud="ramen-legal")),
        ("wrong_audience", "Bearer " + issuer.sign(aud="wrong-app")),
        ("empty_sub", "Bearer " + issuer.sign(sub="", aud="ramen-legal")),
    ]
    for label, auth_val in bad_tokens:
        resp = client.get("/api/usage", headers={**base_headers, "Authorization": auth_val})
        assert resp.status_code == 401, f"Case {label} expected 401, got {resp.status_code}"

    # X-Forwarded-Proto: http rejected with 403 even with valid JWT.
    valid_jwt = issuer.sign(sub="user_valid_1", aud="ramen-legal")
    http_resp = client.get(
        "/api/usage",
        headers={"Host": HOSTED_HOST, "X-Forwarded-Proto": "http", "Authorization": f"Bearer {valid_jwt}"},
    )
    assert http_resp.status_code == 403

    # Valid RS256 JWT succeeds on /api/usage and /api/precheck.
    ok_usage = client.get(
        "/api/usage",
        headers={**base_headers, "Authorization": f"Bearer {valid_jwt}"},
    )
    assert ok_usage.status_code == 200
    assert ok_usage.json()["used"] == 0
    assert ok_usage.json()["limit"] == 20

    ok_precheck = client.post(
        "/api/precheck",
        headers={**base_headers, "Origin": HOSTED_ORIGIN, "Authorization": f"Bearer {valid_jwt}"},
        json={"text": "Section 1. Draft filing with [CITE] placeholder."},
    )
    assert ok_precheck.status_code == 200
    assert ok_precheck.json()["has_unresolved_cite_placeholders"] is True


def test_hosted_jwt_clock_skew_leeway_issuer_normalization_and_safe_logging(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    issuer = EphemeralRsaIssuer()
    verifier = ClerkJwksVerifier(
        jwks_url=TEST_JWKS_URL,
        issuer=TEST_ISSUER + "/",
        transport=issuer.transport(),
    )
    app = create_app(
        mode="local",
        deployment_mode="hosted",
        public_origin=HOSTED_ORIGIN,
        data_dir=tmp_path / "skew_state",
        jwt_verifier=verifier,
        clerk_publishable_key="pk_test_isolated_legal_demo",
        clerk_frontend_api_url="https://clerk.legal.ramenai.dev",
    )
    client = TestClient(app, base_url=HOSTED_ORIGIN)
    base_headers = {"Host": HOSTED_HOST, "X-Forwarded-Proto": "https"}
    now = int(time.time())

    # Trailing-slash normalization on CLERK_ISSUER + 30s leeway for exp/nbf/iat all succeed.
    for token in (
        issuer.sign(sub="user_skew_1", iss=TEST_ISSUER, exp=now - 15),
        issuer.sign(sub="user_skew_2", iss=TEST_ISSUER + "/", nbf=now + 15),
        issuer.sign(sub="user_skew_3", iss=TEST_ISSUER, iat=now + 15),
    ):
        resp = client.get("/api/usage", headers={**base_headers, "Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    # Beyond 30s leeway is rejected with 401 and logs only safe non-secret reason codes.
    expired_sub = "user_secret_expired_99104"
    expired_tok = issuer.sign(sub=expired_sub, exp=now - 45)
    future_nbf_tok = issuer.sign(sub="user_skew_nbf", nbf=now + 45)
    future_iat_tok = issuer.sign(sub="user_skew_iat", iat=now + 45)

    with caplog.at_level(logging.WARNING, logger="ramen_legal.auth"):
        assert client.get("/api/usage", headers={**base_headers, "Authorization": f"Bearer {expired_tok}"}).status_code == 401
        assert client.get("/api/usage", headers={**base_headers, "Authorization": f"Bearer {future_nbf_tok}"}).status_code == 401
        assert client.get("/api/usage", headers={**base_headers, "Authorization": f"Bearer {future_iat_tok}"}).status_code == 401

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "reason=jwt_expired" in joined_logs
    assert "reason=jwt_not_yet_valid" in joined_logs
    assert "reason=jwt_iat_future" in joined_logs
    assert expired_tok not in joined_logs
    assert expired_sub not in joined_logs


def test_hosted_per_user_sha256_quota_isolation_and_zero_leak_on_disk(tmp_path: Path) -> None:
    issuer = EphemeralRsaIssuer()
    client = _build_hosted_client(tmp_path, issuer, monthly_limit=20)
    raw_sub_a = "user_secret_sub_alpha_99182"
    raw_sub_b = "user_secret_sub_beta_77412"
    jwt_a = issuer.sign(sub=raw_sub_a)
    jwt_b = issuer.sign(sub=raw_sub_b)

    headers_a = {
        "Host": HOSTED_HOST,
        "Origin": HOSTED_ORIGIN,
        "X-Forwarded-Proto": "https",
        "Authorization": f"Bearer {jwt_a}",
    }
    headers_b = {
        "Host": HOSTED_HOST,
        "Origin": HOSTED_ORIGIN,
        "X-Forwarded-Proto": "https",
        "Authorization": f"Bearer {jwt_b}",
    }

    secret_body = "ATTORNEY-CLIENT PRIVILEGED SENTINEL_HOSTED_PRIV_90421 bottom-line reserve $4.2M"
    secret_subject = "SENTINEL_HOSTED_SUBJ_88310 Confidential Settlement Authority"
    secret_recipient = "counsel.sentinel99@opposing.example"

    # First call for User A contains sensitive email/privilege sentinels.
    first_eval = client.post(
        "/api/evaluate",
        headers=headers_a,
        json={
            "document_text": secret_body,
            "email_context": {
                "to": [secret_recipient],
                "cc": [],
                "subject": secret_subject,
                "attachment_names": ["Privileged_Strategy_SENTINEL_90421.docx"],
                "internal_domains": ["firm.example"],
            },
        },
    )
    assert first_eval.status_code == 200
    assert first_eval.json()["verdict"] == "BLOCK"
    assert first_eval.json()["usage"]["used"] == 1

    # Complete remaining 19 evaluations for User A to reach 20/20 limit.
    for _ in range(19):
        resp = client.post(
            "/api/evaluate",
            headers=headers_a,
            json={"scenario_id": "filing_verified_brief"},
        )
        assert resp.status_code == 200

    # 21st evaluation for User A hits 429 quota_exceeded.
    over_quota = client.post(
        "/api/evaluate",
        headers=headers_a,
        json={"scenario_id": "filing_verified_brief"},
    )
    assert over_quota.status_code == 429
    assert over_quota.json()["error"] == "quota_exceeded"

    # User B has an isolated quota bucket (0/20 -> 1/20) and succeeds.
    user_b_usage = client.get("/api/usage", headers=headers_b)
    assert user_b_usage.status_code == 200
    assert user_b_usage.json()["used"] == 0
    assert user_b_usage.json()["remaining"] == 20

    user_b_eval = client.post(
        "/api/evaluate",
        headers=headers_b,
        json={"scenario_id": "filing_verified_brief"},
    )
    assert user_b_eval.status_code == 200
    assert user_b_eval.json()["usage"]["used"] == 1

    # Audit entries are isolated per user digest (ALLOW emits authorized + execution with same request_id).
    audit_a = client.get("/api/audit", headers=headers_a).json()
    audit_b = client.get("/api/audit", headers=headers_b).json()
    req_ids_a = {entry["request_id"] for entry in audit_a["entries"]}
    req_ids_b = {entry["request_id"] for entry in audit_b["entries"]}
    assert len(req_ids_a) == 20
    assert req_ids_b == {user_b_eval.json()["request_id"]}
    assert req_ids_a.isdisjoint(req_ids_b)

    # Verify 0o700 dir, 0o600 SQLite/JSONL modes, SHA-256 digest stored, and 0-byte raw leaks on disk.
    state_dir = tmp_path / "hosted_state"
    assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700
    digest_a = sha256_user_digest(raw_sub_a)
    found_digest = False
    sentinels = (
        raw_sub_a.encode(),
        raw_sub_b.encode(),
        b"SENTINEL_HOSTED_PRIV_90421",
        b"SENTINEL_HOSTED_SUBJ_88310",
        secret_recipient.encode(),
        b"$4.2M",
    )
    for file_path in state_dir.rglob("*"):
        if not file_path.is_file():
            continue
        assert stat.S_IMODE(file_path.stat().st_mode) == 0o600, f"Mode mismatch on {file_path}"
        blob = file_path.read_bytes()
        if digest_a.encode() in blob:
            found_digest = True
        for sentinel in sentinels:
            assert sentinel not in blob, f"Leaked {sentinel!r} in {file_path}"
    assert found_digest, "Expected SHA-256 user digest to be persisted in quota store."


def test_hosted_rate_limits_enforce_429_with_retry_after(tmp_path: Path) -> None:
    issuer = EphemeralRsaIssuer()
    # Test per-user rate limit (2 rpm) while IP limit is higher.
    client_user = _build_hosted_client(tmp_path / "u", issuer, ip_rpm=50, user_rpm=2)
    jwt = issuer.sign(sub="user_rl_1")
    hdrs = {"Host": HOSTED_HOST, "X-Forwarded-Proto": "https", "Authorization": f"Bearer {jwt}"}
    assert client_user.get("/api/usage", headers=hdrs).status_code == 200
    assert client_user.get("/api/usage", headers=hdrs).status_code == 200
    limited = client_user.get("/api/usage", headers=hdrs)
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1

    # Test per-IP rate limit (2 rpm) across distinct users.
    client_ip = _build_hosted_client(tmp_path / "i", issuer, ip_rpm=2, user_rpm=50)
    jwt1 = issuer.sign(sub="user_ip_1")
    jwt2 = issuer.sign(sub="user_ip_2")
    jwt3 = issuer.sign(sub="user_ip_3")
    ip_hdr = {"Host": HOSTED_HOST, "X-Forwarded-Proto": "https", "Fly-Client-IP": "198.51.100.42"}
    assert client_ip.get("/api/usage", headers={**ip_hdr, "Authorization": f"Bearer {jwt1}"}).status_code == 200
    assert client_ip.get("/api/usage", headers={**ip_hdr, "Authorization": f"Bearer {jwt2}"}).status_code == 200
    ip_limited = client_ip.get("/api/usage", headers={**ip_hdr, "Authorization": f"Bearer {jwt3}"})
    assert ip_limited.status_code == 429
    assert int(ip_limited.headers["retry-after"]) >= 1


def test_appsource_prod_manifests_and_container_specs() -> None:
    word_dev = (REPO_ROOT / "word-addin" / "manifest.xml").read_text(encoding="utf-8")
    word_prod = (REPO_ROOT / "word-addin" / "manifest.prod.xml").read_text(encoding="utf-8")
    outlook_dev = (REPO_ROOT / "outlook-addin" / "manifest.xml").read_text(encoding="utf-8")
    outlook_prod = (REPO_ROOT / "outlook-addin" / "manifest.prod.xml").read_text(encoding="utf-8")

    # Deterministic builder matches tracked production manifests byte-for-byte.
    assert (
        render_prod_manifest(
            word_dev,
            dev_guid=WORD_DEV_GUID,
            prod_guid=WORD_PROD_GUID,
            origin=DEFAULT_PROD_ORIGIN,
            support_url=DEFAULT_SUPPORT_URL,
        )
        == word_prod
    )
    assert (
        render_prod_manifest(
            outlook_dev,
            dev_guid=OUTLOOK_DEV_GUID,
            prod_guid=OUTLOOK_PROD_GUID,
            origin=DEFAULT_PROD_ORIGIN,
            support_url=DEFAULT_SUPPORT_URL,
        )
        == outlook_prod
    )

    ns = {"o": "http://schemas.microsoft.com/office/appforoffice/1.1"}
    ids = set()
    for name, xml_text in (
        ("word_dev", word_dev),
        ("word_prod", word_prod),
        ("outlook_dev", outlook_dev),
        ("outlook_prod", outlook_prod),
    ):
        root = ET.fromstring(xml_text)
        id_el = root.find("o:Id", ns)
        assert id_el is not None and id_el.text
        ids.add(id_el.text.strip())
        if name.endswith("_prod"):
            assert "localhost" not in xml_text.lower()
            assert "127.0.0.1" not in xml_text
            assert DEFAULT_PROD_ORIGIN in xml_text
            assert DEFAULT_SUPPORT_URL in xml_text
    # All 4 manifests have distinct GUIDs so dev and prod coexist cleanly.
    assert len(ids) == 4

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:24-slim AS web-builder" in dockerfile
    assert "FROM python:3.12-slim AS runtime" in dockerfile
    assert "USER ramen" in dockerfile
    assert "RAMEN_LEGAL_DATA_DIR=/data" in dockerfile
    assert "/health" in dockerfile

    fly_toml = (REPO_ROOT / "fly.toml").read_text(encoding="utf-8")
    assert 'RAMEN_PUBLIC_ORIGIN = "https://legal.ramenai.dev"' in fly_toml
    assert 'RAMEN_LEGAL_DATA_DIR = "/data"' in fly_toml
    assert 'path = "/health"' in fly_toml

    ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "pytest -q" in ci_yml
    assert "office-addin-manifest validate word-addin/manifest.prod.xml" in ci_yml
    assert "office-addin-manifest validate outlook-addin/manifest.prod.xml" in ci_yml
    assert "docker build" in ci_yml
