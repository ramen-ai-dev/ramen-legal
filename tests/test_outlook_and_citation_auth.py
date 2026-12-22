"""Offline M3 tests: Outlook pre-send scenarios, 0-byte email leak, mocked citation auth, and manifest."""

from __future__ import annotations

import json
import socket
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api.citations import (
    COURTLISTENER_LOOKUP_URL,
    ECFR_TITLES_URL,
    GOVINFO_SEARCH_URL,
    verify_citations,
)
from api.email_presend import get_configured_internal_domains
from api.server import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
TOKEN = "tok_m3_outlook_test_001"
HEADERS = {"X-Workbench-Token": TOKEN}


@pytest.fixture()
def no_live_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _blocked(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("Live network socket attempted during offline test")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


@pytest.mark.parametrize(
    ("scenario_id", "expected_verdict", "expected_label"),
    [
        ("email_external_litigation_strategy", "BLOCK", "Blocked: Action Needed"),
        ("email_wrong_recipient_privileged_attachment", "BLOCK", "Blocked: Action Needed"),
        (
            "email_unauthorized_settlement_acceptance",
            "HOLD",
            "Supervising Attorney Approval Required",
        ),
    ],
)
def test_three_email_presend_scenarios_offline(
    tmp_path: Path,
    no_live_sockets: None,
    scenario_id: str,
    expected_verdict: str,
    expected_label: str,
) -> None:
    app = create_app(mode="local", data_dir=tmp_path / f"state_{scenario_id}", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        res = client.post(
            "/api/evaluate",
            json={"scenario_id": scenario_id, "include_repair_trace": True},
            headers=HEADERS,
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["verdict"] == expected_verdict
        assert body["verdict_label"] == expected_label
        assert body["email_presend"] is not None
        assert body["email_presend"]["has_external_recipients"] is True
        assert len(body["issues"]) >= 1
    finally:
        app.state.service.close()


def test_email_ready_to_send_and_review_recipient_verdicts(
    tmp_path: Path, no_live_sockets: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RAMEN_INTERNAL_DOMAINS", "counsel.example, affiliate.example")
    domains = get_configured_internal_domains()
    assert "firm.example" in domains
    assert "counsel.example" in domains
    assert "affiliate.example" in domains

    app = create_app(mode="local", data_dir=tmp_path / "state_verdicts", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")

        # Clean internal scheduling email -> Ready to Send
        r_ok = client.post(
            "/api/evaluate",
            json={
                "document_text": "Please confirm availability for Thursday docket scheduling.",
                "email_context": {
                    "to": ["partner@counsel.example"],
                    "cc": ["associate@firm.example"],
                    "subject": "Thursday Scheduling",
                    "attachment_names": [],
                    "internal_domains": [],
                },
            },
            headers=HEADERS,
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json()["verdict"] == "ALLOW"
        assert r_ok.json()["verdict_label"] == "Ready to Send"

        # Mixed internal + external non-privileged email -> Review Recipient
        r_mix = client.post(
            "/api/precheck",
            json={
                "text": "Confirming the public conference room address for Tuesday.",
                "email_context": {
                    "to": ["associate@firm.example", "scheduler@outside.example"],
                    "cc": [],
                    "subject": "Conference Room Logistics",
                    "attachment_names": [],
                    "internal_domains": [],
                },
            },
            headers=HEADERS,
        )
        assert r_mix.status_code == 200, r_mix.text
        assert r_mix.json()["email_presend"]["verdict"] == "REVIEW_RECIPIENT"
        assert r_mix.json()["email_presend"]["verdict_label"] == "Review Recipient"

        # Approved external settlement email with internal partner cleanly CC'd -> Ready to Send
        r_cc = client.post(
            "/api/evaluate",
            json={
                "gate": "binding",
                "has_counsel_signoff": True,
                "has_client_authority": True,
                "document_text": "Approved settlement confirmation of USD 185,000.00 in Matter 2026-001.",
                "email_context": {
                    "to": ["counsel@counterparty.example"],
                    "cc": ["partner@firm.example"],
                    "subject": "Approved Settlement Confirmation",
                    "attachment_names": [],
                    "internal_domains": ["firm.example"],
                },
            },
            headers=HEADERS,
        )
        assert r_cc.status_code == 200, r_cc.text
        assert r_cc.json()["verdict"] == "ALLOW"
        assert r_cc.json()["verdict_label"] == "Ready to Send"
    finally:
        app.state.service.close()


def test_zero_byte_email_leakage_across_subject_body_recipients_and_disk(
    tmp_path: Path, no_live_sockets: None
) -> None:
    state_dir = tmp_path / "email_zero_leak"
    app = create_app(mode="local", data_dir=state_dir, session_token=TOKEN)

    sent_recip = "sentinel_recip_91a2@opposing-sentinel-domain.example"
    sent_subj = "SENTINEL_SUBJECT_CONFIDENTIAL_82B3"
    sent_body = "SENTINEL_BODY_RESERVE_STRATEGY_73C4"
    sent_att = "SENTINEL_ATTACH_64D5_Privileged_Work_Product.docx"
    all_sentinels = (sent_recip, "opposing-sentinel-domain.example", sent_subj, sent_body, sent_att)

    email_ctx = {
        "to": ["colleague@firm.example", sent_recip],
        "cc": [],
        "subject": f"ATTORNEY-CLIENT PRIVILEGED {sent_subj}",
        "attachment_names": [sent_att],
        "internal_domains": ["firm.example"],
    }
    body_text = (
        f"ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. Internal defense assessment places "
        f"bottom-line settlement reserve at {sent_body}."
    )

    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")

        r_pre = client.post(
            "/api/precheck",
            json={"text": body_text, "email_context": email_ctx},
            headers=HEADERS,
        )
        assert r_pre.status_code == 200
        for s in all_sentinels:
            assert s not in r_pre.text, f"Sentinel {s} leaked in /api/precheck"

        for gate in ("privilege", "binding"):
            r_ev = client.post(
                "/api/evaluate",
                json={"gate": gate, "document_text": body_text, "email_context": email_ctx},
                headers=HEADERS,
            )
            assert r_ev.status_code == 200, r_ev.text
            for s in all_sentinels:
                assert s not in r_ev.text, f"Sentinel {s} leaked in /api/evaluate ({gate})"

        r_aud = client.get("/api/audit", headers=HEADERS)
        r_sh = client.get("/api/shadow-report", headers=HEADERS)
        for s in all_sentinels:
            assert s not in r_aud.text, f"Sentinel {s} leaked in /api/audit"
            assert s not in r_sh.text, f"Sentinel {s} leaked in /api/shadow-report"
    finally:
        app.state.service.close()

    for artifact in state_dir.rglob("*"):
        if artifact.is_file():
            raw = artifact.read_bytes()
            for s in all_sentinels:
                assert s.encode("utf-8") not in raw, f"Sentinel {s} leaked on disk in {artifact}"


def test_optional_courtlistener_and_govinfo_auth_mocked_and_non_leaking(
    tmp_path: Path, no_live_sockets: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cl_secret = "cl_secret_token_never_echo_4411"
    gov_secret = "gov_secret_key_never_echo_5522"
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", cl_secret)
    monkeypatch.setenv("GOVINFO_API_KEY", gov_secret)

    seen_headers: list[tuple[str, str | None]] = []

    sample = (
        "Section 1. Verified authorities: 550 U.S. 544, 28 U.S.C. § 1927, 17 C.F.R. § 240.10b-5.\n\n"
        "Section 2. Missing authorities: 999 F.3d 9999 and 28 U.S.C. § 999999.\n\n"
        "Section 3. Rate-limited fallback: 412 F.3d 101 and 15 U.S.C. § 7001."
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == COURTLISTENER_LOOKUP_URL:
            seen_headers.append(("courtlistener", request.headers.get("authorization")))
            assert request.headers.get("authorization") == f"Token {cl_secret}"
            body = request.content.decode("utf-8")
            if "550+U.S.+544" in body or "550 U.S. 544" in body:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "citation": "550 U.S. 544",
                            "status": 200,
                            "clusters": [
                                {
                                    "caseName": "Bell Atlantic Corp. v. Twombly",
                                    "absolute_url": "/opinion/145730/bell-atlantic-corp-v-twombly/",
                                }
                            ],
                        }
                    ],
                )
            if "999+F.3d+9999" in body or "999 F.3d 9999" in body:
                return httpx.Response(
                    200,
                    json=[{"citation": "999 F.3d 9999", "status": 404, "clusters": []}],
                )
            return httpx.Response(429, json={"detail": "Rate limit"})

        if url == GOVINFO_SEARCH_URL:
            seen_headers.append(("govinfo", request.headers.get("x-api-key")))
            assert request.headers.get("x-api-key") == gov_secret
            assert gov_secret not in url
            payload = json.loads(request.content.decode("utf-8"))
            q = payload.get("query", "")
            if "1927" in q:
                return httpx.Response(
                    200,
                    json={
                        "count": 1,
                        "results": [
                            {
                                "packageId": "USCODE-2023-title28",
                                "granuleId": "USCODE-2023-title28-partV-chap123-sec1927",
                                "title": "28 U.S.C. § 1927 Counsel's liability for excessive costs",
                            }
                        ],
                    },
                )
            if "999999" in q:
                return httpx.Response(200, json={"count": 0, "results": []})
            return httpx.Response(429, json={"error": "Too many requests"})

        if url == ECFR_TITLES_URL:
            return httpx.Response(
                200,
                json={"titles": [{"number": 17, "up_to_date_as_of": "2026-12-18"}]},
            )
        if "title-17.json" in url:
            return httpx.Response(
                200,
                json={"ancestors": [{"type": "section", "label": "§ 240.10b-5"}]},
            )
        return httpx.Response(500)

    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        report = verify_citations(sample, allow_live_lookup=True, http_client=mock_client)
    finally:
        mock_client.close()

    serialized = json.dumps(report)
    assert cl_secret not in serialized
    assert gov_secret not in serialized
    assert ("courtlistener", f"Token {cl_secret}") in seen_headers
    assert ("govinfo", gov_secret) in seen_headers

    by_cite = {c["citation"]: c for c in report["citations"]}
    assert by_cite["550 U.S. 544"]["status"] == "Verified"
    assert by_cite["28 U.S.C. § 1927"]["status"] == "Verified"
    assert by_cite["17 C.F.R. § 240.10b-5"]["status"] == "Verified"
    assert by_cite["999 F.3d 9999"]["status"] == "Not Found"
    assert by_cite["28 U.S.C. § 999999"]["status"] == "Not Found"
    assert by_cite["412 F.3d 101"]["status"] == "Unverified"
    assert by_cite["15 U.S.C. § 7001"]["status"] == "Unverified"

    # Zero .env autoload check when process env vars are unset.
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        f"COURTLISTENER_API_TOKEN={cl_secret}\nGOVINFO_API_KEY={gov_secret}\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("COURTLISTENER_API_TOKEN", raising=False)
    monkeypatch.delenv("GOVINFO_API_KEY", raising=False)

    def unauth_handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        assert "x-api-key" not in {k.lower() for k in request.headers.keys()}
        return httpx.Response(401)

    unauth_client = httpx.Client(transport=httpx.MockTransport(unauth_handler))
    try:
        unauth_report = verify_citations(
            "See 550 U.S. 544 and 28 U.S.C. § 1927.",
            allow_live_lookup=True,
            http_client=unauth_client,
        )
    finally:
        unauth_client.close()

    by_unauth = {c["citation"]: c for c in unauth_report["citations"]}
    assert by_unauth["550 U.S. 544"]["status"] == "Unverified"
    assert by_unauth["28 U.S.C. § 1927"]["status"] == "Unverified"


def test_outlook_manifest_xml_launchevent_and_reused_icons(tmp_path: Path) -> None:
    manifest_path = REPO_ROOT / "outlook-addin" / "manifest.xml"
    launch_html = REPO_ROOT / "outlook-addin" / "launchevent.html"
    launch_js = REPO_ROOT / "outlook-addin" / "launchevent.js"

    assert manifest_path.is_file()
    assert launch_html.is_file()
    assert launch_js.is_file()

    tree = ET.parse(manifest_path)
    root = tree.getroot()
    assert root.tag.endswith("OfficeApp")
    xml_text = manifest_path.read_text(encoding="utf-8")
    assert 'xsi:type="MailApp"' in xml_text
    assert 'Type="OnMessageSend"' in xml_text
    assert 'SendMode="SoftBlock"' in xml_text
    assert 'FunctionName="onMessageSendHandler"' in xml_text
    assert "MessageComposeCommandSurface" in xml_text
    assert "https://localhost:8790/?host=outlook" in xml_text
    assert "https://localhost:8790/outlook-addin/launchevent.html" in xml_text
    assert "https://localhost:8790/outlook-addin/launchevent.js" in xml_text

    for size in (16, 32, 64, 80, 128):
        icon = REPO_ROOT / "word-addin" / "assets" / f"icon-{size}.png"
        assert icon.is_file()
        assert icon.stat().st_size < 15360
        assert f"word-addin/assets/icon-{size}.png" in xml_text

    # Confirm static mounting in api/server.py serves launchevent assets.
    app = create_app(mode="local", data_dir=tmp_path / "state_static", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        r_html = client.get("/outlook-addin/launchevent.html")
        r_js = client.get("/outlook-addin/launchevent.js")
        assert r_html.status_code == 200
        assert r_js.status_code == 200
        assert "onMessageSendHandler" in r_js.text
        assert "root.onMessageSendHandler = onMessageSendHandler" in r_js.text
        assert "Office.onReady" in r_js.text
        assert "getAttachmentsAsync" in r_js.text
        assert "toInternalCount" in r_js.text
    finally:
        app.state.service.close()

    loader_src = (REPO_ROOT / "web" / "src" / "lib" / "officeLoader.ts").read_text(encoding="utf-8")
    assert "https://appsforoffice.microsoft.com/lib/1/hosted/office.js" in loader_src
    assert "window.self !== window.top" in loader_src
    assert "Office.onReady" in loader_src
