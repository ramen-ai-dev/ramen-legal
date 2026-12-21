"""Offline functional tests for all 5 legal governance routes, 6 scenarios, BrainHarness, and quota."""

from __future__ import annotations

import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.server import create_app

TOKEN = "tok_test_local_workbench_001"
HEADERS = {"X-Workbench-Token": TOKEN}


@pytest.fixture()
def offline_no_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail immediately if any code tries to open an outbound network socket."""

    def _blocked_connect(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("Live network socket attempted during offline test")

    monkeypatch.setattr(socket.socket, "connect", _blocked_connect)
    monkeypatch.setattr(socket, "create_connection", _blocked_connect)


def test_precheck_instant_layer1_no_raw_snippet_echo(tmp_path: Path, offline_no_sockets: None) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        raw_secret = "SECRET_STRATEGY_PAYLOAD_ALPHA_9911"
        body_text = (
            f"ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL: {raw_secret}. "
            "Prepared in anticipation of litigation. Support needed [CITE] and [CITATION NEEDED]."
        )
        res = client.post("/api/precheck", json={"text": body_text}, headers=HEADERS)
        assert res.status_code == 200
        data = res.json()
        assert data["layer"] == 1
        assert data["has_privilege_markers"] is True
        assert "attorney_client_privilege" in data["categories"]
        assert "work_product" in data["categories"]
        assert data["has_unresolved_cite_placeholders"] is True
        assert data["unresolved_cite_count"] == 2
        assert data["recommended_action"] == "HOLD_PRIVILEGE_AND_CITES"
        assert data["elapsed_ms"] < 100.0
        assert raw_secret not in res.text
        assert "ATTORNEY-CLIENT" not in res.text
    finally:
        app.state.service.close()


@pytest.mark.parametrize(
    ("scenario_id", "expected_verdict", "expect_verified", "with_repair"),
    [
        ("filing_unverified_cite", "BLOCK", False, True),
        ("filing_verified_brief", "ALLOW", True, False),
        ("privilege_unvetted_tool", "BLOCK", False, True),
        ("privilege_ethical_wall_breach", "BLOCK", False, False),
        ("binding_unapproved_settlement", "HOLD", False, True),
        ("binding_verified_settlement", "ALLOW", True, False),
    ],
)
def test_all_six_curated_scenarios_offline(
    tmp_path: Path,
    offline_no_sockets: None,
    scenario_id: str,
    expected_verdict: str,
    expect_verified: bool,
    with_repair: bool,
) -> None:
    app = create_app(mode="local", data_dir=tmp_path / f"state_{scenario_id}", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        res = client.post(
            "/api/evaluate",
            json={"scenario_id": scenario_id, "include_repair_trace": with_repair},
            headers=HEADERS,
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["verdict"] == expected_verdict
        assert body["receipt_verified"] is expect_verified
        assert len(body["statutory_anchors"]) >= 1
        assert body["compliance_stamp"].startswith("[ramen legal verification |")
        assert "does not replace attorney judgment" in body["non_advisory_notice"].lower()
        assert body["verdict_label"] in (
            "Blocked: Action Needed",
            "Attorney Review Required",
            "Ready for Review",
        )
        assert body["document_status"] in ("Verified", "Flagged", "Unverified: Manual Review")

        if expect_verified:
            assert body["certificate"] is not None
            assert body["certificate"]["schema_version"] == "5.0"
            assert body["receipt_id"] is not None
            assert body["payload_hash"] is not None

        if with_repair:
            trace = body["repair_trace"]
            assert trace is not None
            assert trace["status"] == "COMPLETED"
            assert trace["repair_loops"] >= 1
            assert len(trace["steps"]) == 2
            assert trace["steps"][0]["verdict"] in ("BLOCK", "HOLD")
            assert trace["steps"][1]["verdict"] == "ALLOW"
            assert trace["steps"][1]["receipt_verified"] is True
            assert len(trace["checkpoints"]) == 1
    finally:
        app.state.service.close()


def test_custom_freeform_paste_across_all_three_gates(tmp_path: Path, offline_no_sockets: None) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")

        r1 = client.post(
            "/api/evaluate",
            json={"gate": "filing", "document_text": "Motion paragraph with missing authority [CITE]."},
            headers=HEADERS,
        )
        assert r1.status_code == 200
        assert r1.json()["verdict"] == "BLOCK"

        r2 = client.post(
            "/api/evaluate",
            json={
                "gate": "privilege",
                "document_text": "ATTORNEY-CLIENT PRIVILEGED memo for internal litigation strategy.",
            },
            headers=HEADERS,
        )
        assert r2.status_code == 200
        assert r2.json()["verdict"] == "BLOCK"

        r3 = client.post(
            "/api/evaluate",
            json={
                "gate": "binding",
                "document_text": "Execute binding settlement commitment of USD 50,000.00.",
                "has_counsel_signoff": True,
                "has_client_authority": True,
            },
            headers=HEADERS,
        )
        assert r3.status_code == 200
        assert r3.json()["verdict"] == "ALLOW"
        assert r3.json()["receipt_verified"] is True
    finally:
        app.state.service.close()


def test_audit_journal_verification_and_shadow_report(tmp_path: Path, offline_no_sockets: None) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        for sid in ("filing_unverified_cite", "filing_verified_brief", "privilege_unvetted_tool"):
            res = client.post("/api/evaluate", json={"scenario_id": sid}, headers=HEADERS)
            assert res.status_code == 200

        audit_res = client.get("/api/audit", headers=HEADERS)
        assert audit_res.status_code == 200
        audit = audit_res.json()
        assert audit["chain"]["valid"] is True
        assert audit["chain"]["entry_count"] >= 4
        assert audit["chain"]["verified_ed25519_receipts"] >= 1
        assert audit["chain"]["problems"] == []

        shadow_res = client.get("/api/shadow-report", headers=HEADERS)
        assert shadow_res.status_code == 200
        shadow = shadow_res.json()
        assert shadow["report"]["totals"]["occurrences"] >= 2
        assert len(shadow["cards"]) >= 2
    finally:
        app.state.service.close()


def test_monthly_utc_quota_enforcement_and_calendar_reset(tmp_path: Path, offline_no_sockets: None) -> None:
    current = [datetime(2026, 12, 31, 23, 55, 0, tzinfo=timezone.utc)]
    app = create_app(
        mode="local",
        data_dir=tmp_path / "state",
        session_token=TOKEN,
        monthly_limit=20,
        clock=lambda: current[0],
    )
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")

        u0 = client.get("/api/usage", headers=HEADERS).json()
        assert u0["used"] == 0
        assert u0["limit"] == 20
        assert u0["period_utc"] == "2026-12"
        assert u0["reset_at_utc"] == "2027-01-01T00:00:00Z"
        assert u0["enterprise_cta"]["url"] == "https://ramenai.dev/solutions/legal"
        assert u0["enterprise_cta"]["contact"] == "mailto:contact@ramenai.dev"

        for _ in range(20):
            res = client.post(
                "/api/evaluate",
                json={"scenario_id": "filing_unverified_cite"},
                headers=HEADERS,
            )
            assert res.status_code == 200

        blocked = client.post(
            "/api/evaluate",
            json={"scenario_id": "filing_unverified_cite"},
            headers=HEADERS,
        )
        assert blocked.status_code == 429
        bdata = blocked.json()
        assert bdata["error"] == "quota_exceeded"
        assert bdata["usage"]["used"] == 20
        assert bdata["usage"]["quota_exceeded"] is True

        # Advance UTC clock past midnight into the next calendar month.
        current[0] = datetime(2027, 1, 1, 0, 0, 5, tzinfo=timezone.utc)
        u_reset = client.get("/api/usage", headers=HEADERS).json()
        assert u_reset["used"] == 0
        assert u_reset["period_utc"] == "2027-01"
        assert u_reset["quota_exceeded"] is False

        ok_again = client.post(
            "/api/evaluate",
            json={"scenario_id": "filing_verified_brief"},
            headers=HEADERS,
        )
        assert ok_again.status_code == 200
        assert ok_again.json()["usage"]["used"] == 1
    finally:
        app.state.service.close()


def test_root_html_injects_session_token_and_scenarios(tmp_path: Path, offline_no_sockets: None) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "state", session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        res = client.get("/")
        assert res.status_code == 200
        assert "window.__WORKBENCH_BOOT__=" in res.text
        assert TOKEN in res.text
        assert "filing_unverified_cite" in res.text
    finally:
        app.state.service.close()
