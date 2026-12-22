"""Security guards, 0o700/0o600 permissions, zero .env autoload, and 0-byte privileged-text leakage."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.local_eval import build_keyed_client
from api.security import MAX_BODY_BYTES, is_office_web_origin
from api.server import create_app, main, parse_args, resolve_tls_paths

TOKEN = "tok_security_guard_001"
HEADERS = {"X-Workbench-Token": TOKEN}


def test_security_headers_token_host_origin_and_size_caps(tmp_path: Path) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")

        # Missing token -> 401
        assert client.get("/api/usage").status_code == 401
        # Wrong token -> 401
        assert client.get("/api/usage", headers={"X-Workbench-Token": "wrong"}).status_code == 401

        # Foreign Host -> 403
        bad_host = client.get("/api/usage", headers={**HEADERS, "Host": "evil.example:8790"})
        assert bad_host.status_code == 403

        # Foreign Origin -> 403
        bad_origin = client.post(
            "/api/precheck",
            json={"text": "hello"},
            headers={**HEADERS, "Origin": "https://evil.example"},
        )
        assert bad_origin.status_code == 403

        # Cross-site fetch metadata without token -> 403
        cross_site_no_token = client.get(
            "/api/usage",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert cross_site_no_token.status_code == 403

        # Cross-site POST with loopback Origin but missing token -> 403
        cross_site_post_no_token = client.post(
            "/api/precheck",
            json={"text": "hello"},
            headers={"Origin": "https://localhost:8790", "Sec-Fetch-Site": "cross-site"},
        )
        assert cross_site_post_no_token.status_code == 403

        # Cross-site POST with non-loopback Origin (even with valid token) -> 403
        cross_site_bad_origin = client.post(
            "/api/precheck",
            json={"text": "hello"},
            headers={
                **HEADERS,
                "Origin": "https://outlook.office.com",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        assert cross_site_bad_origin.status_code == 403

        # Cross-site POST without Origin header (even with valid token) -> 403
        cross_site_missing_origin = client.post(
            "/api/precheck",
            json={"text": "hello"},
            headers={**HEADERS, "Sec-Fetch-Site": "cross-site"},
        )
        assert cross_site_missing_origin.status_code == 403

        # Cross-site POST from framed loopback Origin + valid token -> 200
        cross_site_ok = client.post(
            "/api/precheck",
            json={"text": "framed office check"},
            headers={
                **HEADERS,
                "Origin": "https://localhost:8790",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        assert cross_site_ok.status_code == 200

        # Cross-site GET from framed loopback page + valid token -> 200
        cross_site_get_ok = client.get(
            "/api/usage",
            headers={**HEADERS, "Sec-Fetch-Site": "cross-site"},
        )
        assert cross_site_get_ok.status_code == 200

        # Oversized body (> 64 KB) -> 413
        oversized = '{"text":"' + ("A" * (MAX_BODY_BYTES + 2048)) + '"}'
        too_big = client.post(
            "/api/precheck",
            content=oversized.encode("utf-8"),
            headers={**HEADERS, "Content-Type": "application/json"},
        )
        assert too_big.status_code == 413

        # Valid loopback Origin -> 200 with strict response security headers
        ok = client.post(
            "/api/precheck",
            json={"text": "clean administrative docket summary"},
            headers={**HEADERS, "Origin": "http://127.0.0.1:8790"},
        )
        assert ok.status_code == 200
        assert ok.headers["x-content-type-options"] == "nosniff"
        assert ok.headers["cache-control"] == "no-store"
        assert ok.headers["referrer-policy"] == "no-referrer"
    finally:
        app.state.service.close()


def test_private_file_permissions_0700_and_0600(tmp_path: Path) -> None:
    state_dir = tmp_path / "private_state"
    app = create_app(mode="local", data_dir=state_dir, session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        res = client.post(
            "/api/evaluate",
            json={"scenario_id": "filing_unverified_cite", "include_repair_trace": True},
            headers=HEADERS,
        )
        assert res.status_code == 200

        dir_mode = stat.S_IMODE(os.stat(state_dir).st_mode)
        assert dir_mode == 0o700

        expected_files = [
            state_dir / "legal_ledger.sqlite",
            state_dir / "block_store.sqlite",
            state_dir / "decision_journal.jsonl",
            state_dir / "usage_store.sqlite",
            state_dir / "harness_checkpoints.sqlite",
        ]
        for path in expected_files:
            assert path.is_file(), f"Missing state file: {path}"
            file_mode = stat.S_IMODE(os.stat(path).st_mode)
            assert file_mode == 0o600, f"Expected 0o600 on {path}, got {oct(file_mode)}"
    finally:
        app.state.service.close()


def test_zero_byte_privileged_text_leakage_across_all_stores_and_routes(tmp_path: Path) -> None:
    state_dir = tmp_path / "zero_leak_state"
    app = create_app(mode="local", data_dir=state_dir, session_token=TOKEN)
    canary = "PRIV_CANARY_8F3A19E2B74C_CONFIDENTIAL_BOTTOM_LINE"
    privileged_doc = (
        f"ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. Work-product strategy: {canary}. "
        "FRE 408 settlement authority notes [CITE]."
    )
    try:
        # Verify block_store_arguments=False on all three gates.
        svc = app.state.service
        assert svc._filing_gate._engine._recorder._record_arguments is False
        assert svc._privilege_gate._engine._recorder._record_arguments is False
        assert svc._binding_gate._engine._recorder._record_arguments is False

        client = TestClient(app, base_url="http://127.0.0.1:8790")

        r_pre = client.post("/api/precheck", json={"text": privileged_doc}, headers=HEADERS)
        assert r_pre.status_code == 200
        assert canary not in r_pre.text

        for gate in ("filing", "privilege", "binding"):
            r_eval = client.post(
                "/api/evaluate",
                json={"gate": gate, "document_text": privileged_doc},
                headers=HEADERS,
            )
            assert r_eval.status_code == 200, (gate, r_eval.text)
            assert canary not in r_eval.text

        r_audit = client.get("/api/audit", headers=HEADERS)
        assert r_audit.status_code == 200
        assert canary not in r_audit.text

        r_shadow = client.get("/api/shadow-report", headers=HEADERS)
        assert r_shadow.status_code == 200
        assert canary not in r_shadow.text
    finally:
        app.state.service.close()

    # Scan raw bytes of every persisted SQLite, WAL, SHM, and JSONL file on disk.
    canary_bytes = canary.encode("utf-8")
    scanned = 0
    for artifact in state_dir.rglob("*"):
        if artifact.is_file():
            scanned += 1
            raw = artifact.read_bytes()
            assert canary_bytes not in raw, f"Raw privileged canary leaked into {artifact}"
    assert scanned >= 5


def test_refuses_non_loopback_host_and_ignores_dotenv_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit):
        main(["--local", "--host", "0.0.0.0"])

    # Place a .env file in a temp cwd and clear RAMEN_API_KEY from process env.
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("RAMEN_API_KEY=ramen_ak_should_never_autoload\n", encoding="utf-8")
    monkeypatch.delenv("RAMEN_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RAMEN_API_KEY"):
        build_keyed_client()


def test_office_web_static_cors_csp_frame_ancestors_and_https_args(tmp_path: Path) -> None:
    assert is_office_web_origin("https://word-edit.officeapps.live.com") is True
    assert is_office_web_origin("https://outlook.office.com") is True
    assert is_office_web_origin("https://outlook.live.com") is True
    assert is_office_web_origin("https://contoso.sharepoint.com") is True
    assert is_office_web_origin("http://outlook.office.com") is False
    assert is_office_web_origin("https://office.com.evil.example") is False
    assert is_office_web_origin("https://evil.example") is False

    app = create_app(mode="local", data_dir=tmp_path / "office_web_state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="https://localhost:8790")

        # Root HTML includes strict frame-ancestors CSP and no X-Frame-Options blocker.
        root = client.get("/")
        assert root.status_code == 200
        csp = root.headers.get("content-security-policy", "")
        assert "frame-ancestors" in csp
        assert "'self'" in csp
        assert "https://*.officeapps.live.com" in csp
        assert "https://*.office.com" in csp
        assert "https://*.live.com" in csp
        assert "x-frame-options" not in root.headers

        # Microsoft Office Web origins allowed strictly on /word-addin/assets/* and /outlook-addin/*.
        for asset_path, office_origin in (
            ("/word-addin/assets/icon-32.png", "https://word-edit.officeapps.live.com"),
            ("/outlook-addin/launchevent.js", "https://outlook.office.com"),
            ("/outlook-addin/launchevent.html", "https://outlook.live.com"),
        ):
            r = client.get(asset_path, headers={"Origin": office_origin})
            assert r.status_code == 200, (asset_path, r.text)
            assert r.headers.get("access-control-allow-origin") == office_origin
            assert r.headers.get("vary") == "Origin"

        # Preflight OPTIONS on Office static assets succeeds cleanly.
        preflight = client.options(
            "/outlook-addin/launchevent.js",
            headers={"Origin": "https://outlook.office.com"},
        )
        assert preflight.status_code == 204
        assert preflight.headers.get("access-control-allow-origin") == "https://outlook.office.com"

        # Untrusted Origin on Office static asset is rejected with 403.
        bad_asset = client.get(
            "/word-addin/assets/icon-32.png",
            headers={"Origin": "https://evil.example"},
        )
        assert bad_asset.status_code == 403

        # Office Web Origin on /api/* is still rejected with 403.
        api_from_office = client.get(
            "/api/usage",
            headers={**HEADERS, "Origin": "https://outlook.office.com"},
        )
        assert api_from_office.status_code == 403
    finally:
        app.state.service.close()

    # Verify --https CLI parsing and missing-cert fail-closed error.
    args = parse_args(
        [
            "--local",
            "--https",
            "--host",
            "localhost",
            "--ssl-cert",
            str(tmp_path / "missing.crt"),
            "--ssl-key",
            str(tmp_path / "missing.key"),
        ]
    )
    assert args.https is True
    assert args.host == "localhost"
    with pytest.raises(SystemExit, match="office-addin-dev-certs"):
        resolve_tls_paths(args)
