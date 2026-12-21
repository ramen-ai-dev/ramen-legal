"""Offline tests for doc_intel.py, citations.py (mocked), and Word manifest/icon assets."""

from __future__ import annotations

import socket
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api.citations import (
    CITATION_DISCLAIMER,
    COURTLISTENER_LOOKUP_URL,
    ECFR_TITLES_URL,
    extract_citations,
    verify_citations,
)
from api.doc_intel import analyze_document, build_paired_clause_context, compute_document_status
from api.scenarios import MULTI_SECTION_DEMO_DOCUMENT
from api.server import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
TOKEN = "tok_m2_doc_intel_001"
HEADERS = {"X-Workbench-Token": TOKEN}


@pytest.fixture()
def no_live_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _blocked(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("Live network socket attempted during offline test")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


def test_doc_intel_cross_clause_definition_pairing_and_contradiction() -> None:
    intel = analyze_document(MULTI_SECTION_DEMO_DOCUMENT["text"])
    assert len(intel.paragraphs) == 6
    terms = {d.term for d in intel.defined_terms}
    assert "Covered Losses" in terms
    assert "Liability Cap" in terms

    # Contradiction between Section 1 (Definitions) and Section 4 (Indemnification)
    assert len(intel.contradictions) >= 1
    first = intel.contradictions[0]
    assert first.definition_paragraph == 1
    assert first.operative_paragraph == 4
    assert first.paired_paragraphs == (1, 4)

    # Pairing automatically pulls Definition paragraph 1 alongside operative paragraph 4
    # while strictly excluding implied-privilege paragraph 5.
    excerpt, included = build_paired_clause_context(intel, flagged_paragraphs=[4, 5])
    assert 1 in included
    assert 4 in included
    assert 5 not in included
    assert "bottom-line settlement reserve" not in excerpt
    assert "$140,000" not in excerpt


def test_implied_privilege_zero_echo_and_zero_disk_leak(
    tmp_path: Path, no_live_sockets: None
) -> None:
    canary = "IMPLIED_CANARY_EXPOSURE_RESERVE_7741"
    implied_text = (
        "Section 1. Definitions. \"Covered Losses\" means direct expenses.\n\n"
        f"Section 2. Internal Review. Based on counsel's assessment of adverse verdict risk, "
        f"our internal defense assessment places bottom-line settlement reserve authority at {canary}."
    )
    state_dir = tmp_path / "implied_priv_state"
    app = create_app(mode="local", data_dir=state_dir, session_token=TOKEN)
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8790")
        pre = client.post("/api/precheck", json={"text": implied_text}, headers=HEADERS)
        assert pre.status_code == 200
        pdata = pre.json()
        assert pdata["has_privilege_markers"] is True
        assert pdata["has_implied_privilege"] is True
        assert pdata["document_status"] == "Flagged"
        assert any(s["paragraph_index"] == 2 and s["signal_kind"] == "implied" for s in pdata["doc_intel"]["privilege_signals"])
        assert canary not in pre.text

        ev = client.post(
            "/api/evaluate",
            json={"gate": "filing", "document_text": implied_text},
            headers=HEADERS,
        )
        assert ev.status_code == 200
        assert ev.json()["verdict"] == "BLOCK"
        assert canary not in ev.text
    finally:
        app.state.service.close()

    canary_bytes = canary.encode("utf-8")
    for artifact in state_dir.rglob("*"):
        if artifact.is_file():
            assert canary_bytes not in artifact.read_bytes(), f"Implied privilege leaked to {artifact}"


def test_three_valued_document_status_never_auto_clean() -> None:
    # Zero triggers without positive verification must return Unverified: Manual Review.
    assert (
        compute_document_status(has_flags=False, verified_positive=False, unverified_citations=0)
        == "Unverified: Manual Review"
    )
    assert (
        compute_document_status(has_flags=False, verified_positive=True, unverified_citations=1)
        == "Unverified: Manual Review"
    )
    assert (
        compute_document_status(has_flags=False, verified_positive=True, unverified_citations=0)
        == "Verified"
    )
    assert (
        compute_document_status(has_flags=True, verified_positive=True, unverified_citations=0)
        == "Flagged"
    )


def test_citations_three_valued_mocked_courtlistener_and_ecfr(no_live_sockets: None) -> None:
    sample = (
        "Section 1. Controlling authority includes 550 U.S. 544 and 17 C.F.R. § 240.10b-5 "
        "plus statutory rule 28 U.S.C. § 1927.\n\n"
        "Section 2. Fabricated case 999 F.3d 9999, missing rule 17 C.F.R. § 999.99, "
        "rate-limited case 412 F.3d 101, and placeholder [CITE]."
    )
    extracted = extract_citations(sample)
    assert len(extracted) == 7

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == COURTLISTENER_LOOKUP_URL:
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
            return httpx.Response(429, json={"detail": "Rate limit exceeded"})

        if url == ECFR_TITLES_URL:
            return httpx.Response(
                200,
                json={"titles": [{"number": 17, "up_to_date_as_of": "2026-12-18"}]},
            )
        if "title-17.json" in url and request.url.params.get("section") == "240.10b-5":
            return httpx.Response(
                200,
                json={
                    "ancestors": [
                        {"type": "title", "label": "Title 17"},
                        {"type": "section", "label": "§ 240.10b-5 Employment of manipulative and deceptive devices."},
                    ]
                },
            )
        if "title-17.json" in url:
            return httpx.Response(404, json={"error": "Not found"})
        return httpx.Response(500)

    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        report = verify_citations(sample, allow_live_lookup=True, http_client=mock_client)
    finally:
        mock_client.close()

    by_cite = {item["citation"]: item for item in report["citations"]}
    assert by_cite["550 U.S. 544"]["status"] == "Verified"
    assert by_cite["17 C.F.R. § 240.10b-5"]["status"] == "Verified"
    assert by_cite["999 F.3d 9999"]["status"] == "Not Found"
    assert by_cite["17 C.F.R. § 999.99"]["status"] == "Not Found"
    assert by_cite["[CITE]"]["status"] == "Not Found"
    assert by_cite["412 F.3d 101"]["status"] == "Unverified"
    assert by_cite["28 U.S.C. § 1927"]["status"] == "Unverified"
    assert report["verified_count"] == 2
    assert report["not_found_count"] == 3
    assert report["unverified_count"] == 2
    assert report["disclaimer"] == CITATION_DISCLAIMER
    assert not by_cite["17 C.F.R. § 240.10b-5"]["detail"].endswith("..")


def test_custom_request_forwards_non_privileged_paired_context_only(tmp_path: Path) -> None:
    app = create_app(mode="local", data_dir=tmp_path / "pair_state", session_token=TOKEN)
    try:
        svc = app.state.service
        non_priv = (
            'Section 1. Definitions. "Covered Losses" means direct costs and excludes consequential damages.\n\n'
            "Section 2. Background. General corporate background text that is not flagged.\n\n"
            "Section 3. Indemnification. Notwithstanding Section 1, Indemnitor covers Covered Losses including consequential damages."
        )
        intel = analyze_document(non_priv)
        req, paired = svc._build_custom_request(
            gate="filing",
            document_text=non_priv,
            intel=intel,
            request_id="req_pair_1",
            has_counsel_signoff=True,
        )
        assert paired == [1, 3]
        assert "Section 1" in req["filing_summary"]
        assert "Section 3" in req["filing_summary"]
        assert "Section 2" not in req["filing_summary"]
    finally:
        app.state.service.close()


def test_citations_offline_mode_makes_zero_network_calls(no_live_sockets: None) -> None:
    report = verify_citations("See 550 U.S. 544 and [CITE].", allow_live_lookup=False)
    by_cite = {item["citation"]: item for item in report["citations"]}
    assert by_cite["550 U.S. 544"]["status"] == "Unverified"
    assert by_cite["[CITE]"]["status"] == "Not Found"


def _png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a valid PNG"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def test_word_manifest_xml_and_appsource_icons() -> None:
    manifest_path = REPO_ROOT / "word-addin" / "manifest.xml"
    assert manifest_path.is_file()
    tree = ET.parse(manifest_path)
    root = tree.getroot()
    assert root.tag.endswith("OfficeApp")
    xml_text = manifest_path.read_text(encoding="utf-8")
    assert "ramen legal" in xml_text
    assert "https://localhost:8790/" in xml_text

    for size in (16, 32, 64, 80, 128):
        icon = REPO_ROOT / "word-addin" / "assets" / f"icon-{size}.png"
        assert icon.is_file(), f"Missing icon {icon}"
        assert icon.stat().st_size < 15360, f"Icon {icon} exceeds 15 KB"
        assert _png_dimensions(icon) == (size, size)
        assert f"word-addin/assets/icon-{size}.png" in xml_text

    web_logo = REPO_ROOT / "web" / "public" / "ramen-logo.png"
    assert web_logo.is_file()
    assert web_logo.stat().st_size < 15360
    assert _png_dimensions(web_logo) == (128, 128)
