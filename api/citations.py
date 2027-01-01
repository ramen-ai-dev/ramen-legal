"""Automatic citation extraction and opt-in three-valued verification.

Extracts case citations (volume reporter page), U.S.C., C.F.R., and unresolved placeholders
locally, with optional live verification against:
  - CourtListener REST v4 citation-lookup (optional process-env COURTLISTENER_API_TOKEN)
  - GovInfo API U.S. Code search (optional process-env GOVINFO_API_KEY)
  - eCFR API v1 (keyless)

Zero .env auto-loading, zero token logging, and zero token echoing in API responses.
Always emits strict three-valued verdicts: Verified, Not Found, or Unverified.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from api.doc_intel import ParsedParagraph, parse_paragraphs

CitationVerdict = Literal["Verified", "Not Found", "Unverified"]
CitationKind = Literal["case", "usc", "cfr", "placeholder"]

COURTLISTENER_LOOKUP_URL = "https://www.courtlistener.com/api/rest/v4/citation-lookup/"
GOVINFO_SEARCH_URL = "https://api.govinfo.gov/search"
ECFR_TITLES_URL = "https://www.ecfr.gov/api/versioner/v1/titles.json"
ECFR_ANCESTRY_TEMPLATE = "https://www.ecfr.gov/api/versioner/v1/ancestry/{date}/title-{title}.json"
MAX_LIVE_CITATIONS_PER_REQUEST = 15
CITATION_DISCLAIMER = (
    "Existence lookup confirms whether a citation resolves in public records and does not "
    "replace full subsequent-treatment or citator review."
)

_CASE_CITE_RE = re.compile(
    r"\b(\d{1,4})\s+(U\.S\.|S\.\s*Ct\.|L\.\s*Ed\.(?:\s*2d)?|F\.(?:2d|3d|4th)|F\.\s*Supp\.(?:\s*2d|\s*3d)?|F\.\s*App['\u2019]?x)\s+(\d{1,5})\b"
)
_USC_CITE_RE = re.compile(
    r"\b(\d{1,2})\s+U\.S\.C\.\s*(?:§§?|Sec\.)?\s*([0-9]+[a-zA-Z0-9-]*(?:\([a-zA-Z0-9]+\))*)"
)
_CFR_CITE_RE = re.compile(
    r"\b(\d{1,2})\s+C\.F\.R\.\s*(?:§§?|Sec\.)?\s*([0-9]+(?:\.[0-9A-Za-z-]+)?)"
)
_PLACEHOLDER_RE = re.compile(
    r"(?i)(?:\[(?:cite|citation(?:\s+needed)?|insert\s+cite(?:ation)?|case\s+cite|tbd\s*[-_ ]*cite|authority\s+tbd)\]|"
    r"\b(?:TBD_CITE|CITE_TBD|INSERT_CITATION_HERE)\b)"
)

_USER_AGENT = "ramen-legal-workbench/0.3 (non-advisory citation existence check)"


def _process_env_token(name: str) -> str | None:
    """Read an optional API token strictly from process environment (never .env files)."""
    raw = os.environ.get(name, "").strip()
    return raw or None


@dataclass(frozen=True)
class ExtractedCitation:
    """One locally extracted legal citation anchored to its source paragraph."""

    citation: str
    kind: CitationKind
    paragraph_index: int
    section_ref: str | None
    title: str | None = None
    section: str | None = None


@dataclass(frozen=True)
class CitationCheckResult:
    """Three-valued verification outcome for one citation."""

    citation: str
    kind: CitationKind
    status: CitationVerdict
    paragraph_index: int
    section_ref: str | None
    source: str
    detail: str
    url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "citation": self.citation,
            "kind": self.kind,
            "status": self.status,
            "paragraph_index": self.paragraph_index,
            "section_ref": self.section_ref or f"Paragraph {self.paragraph_index}",
            "source": self.source,
            "detail": self.detail,
            "url": self.url,
        }


def extract_citations(
    text: str,
    paragraphs: Sequence[ParsedParagraph] | None = None,
) -> list[ExtractedCitation]:
    """Extract case, U.S.C., C.F.R., and unresolved placeholder citations locally."""
    parsed = list(paragraphs) if paragraphs is not None else parse_paragraphs(text)
    if not parsed and text.strip():
        parsed = [ParsedParagraph(1, None, None, text.strip(), len(text.strip()))]

    extracted: list[ExtractedCitation] = []
    seen: set[tuple[str, str, int]] = set()

    for para in parsed:
        for m in _CASE_CITE_RE.finditer(para.text):
            norm = f"{m.group(1)} {re.sub(r'\\s+', ' ', m.group(2).strip())} {m.group(3)}"
            key = ("case", norm.lower(), para.index)
            if key not in seen:
                seen.add(key)
                extracted.append(
                    ExtractedCitation(
                        citation=norm,
                        kind="case",
                        paragraph_index=para.index,
                        section_ref=para.section_ref,
                    )
                )

        for m in _USC_CITE_RE.finditer(para.text):
            title, sec = m.group(1), m.group(2)
            norm = f"{title} U.S.C. § {sec}"
            key = ("usc", norm.lower(), para.index)
            if key not in seen:
                seen.add(key)
                extracted.append(
                    ExtractedCitation(
                        citation=norm,
                        kind="usc",
                        paragraph_index=para.index,
                        section_ref=para.section_ref,
                        title=title,
                        section=sec,
                    )
                )

        for m in _CFR_CITE_RE.finditer(para.text):
            title, sec = m.group(1), m.group(2)
            norm = f"{title} C.F.R. § {sec}"
            key = ("cfr", norm.lower(), para.index)
            if key not in seen:
                seen.add(key)
                extracted.append(
                    ExtractedCitation(
                        citation=norm,
                        kind="cfr",
                        paragraph_index=para.index,
                        section_ref=para.section_ref,
                        title=title,
                        section=sec,
                    )
                )

        for m in _PLACEHOLDER_RE.finditer(para.text):
            raw = m.group(0)
            key = ("placeholder", raw.lower(), para.index)
            if key not in seen:
                seen.add(key)
                extracted.append(
                    ExtractedCitation(
                        citation=raw,
                        kind="placeholder",
                        paragraph_index=para.index,
                        section_ref=para.section_ref,
                    )
                )

    return extracted


def _lookup_courtlistener(
    citation: ExtractedCitation,
    client: httpx.Client,
    *,
    api_token: str | None = None,
) -> CitationCheckResult:
    """Query CourtListener REST v4 citation-lookup with optional Authorization Token header."""
    headers: dict[str, str] = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    if api_token:
        headers["Authorization"] = f"Token {api_token}"

    try:
        resp = client.post(
            COURTLISTENER_LOOKUP_URL,
            data={"text": citation.citation},
            headers=headers,
        )
    except httpx.HTTPError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail="Citation service unreachable; verify manually against an official reporter.",
        )

    if resp.status_code in (401, 403):
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail=(
                "CourtListener rejected credentials or requires an API token; "
                "verify manually against an official reporter."
            ),
        )

    if resp.status_code == 429 or resp.status_code >= 500:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail=f"Public lookup temporarily unavailable (HTTP {resp.status_code}); verify manually.",
        )

    if resp.status_code == 404:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail="No matching opinion found in CourtListener public index.",
        )

    try:
        payload = resp.json()
    except ValueError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail="Unexpected response format from CourtListener; verify manually.",
        )

    items = payload if isinstance(payload, list) else []
    if not items:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail="Citation did not match a published case in CourtListener.",
        )

    first = items[0] if isinstance(items[0], dict) else {}
    item_status = first.get("status")
    clusters = first.get("clusters") or []
    if item_status == 200 and isinstance(clusters, list) and len(clusters) > 0:
        cluster = clusters[0] if isinstance(clusters[0], dict) else {}
        case_name = str(cluster.get("caseName") or cluster.get("case_name") or "Published opinion").strip()
        abs_url = cluster.get("absolute_url")
        full_url = (
            f"https://www.courtlistener.com{abs_url}"
            if isinstance(abs_url, str) and abs_url.startswith("/") and not abs_url.startswith("//")
            else None
        )
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Verified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail=f"Resolved in CourtListener: {case_name}.",
            url=full_url,
        )

    if item_status == 404 or (isinstance(clusters, list) and len(clusters) == 0):
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="CourtListener REST v4",
            detail="No matching case record found in CourtListener; check for fabrication or typo.",
        )

    return CitationCheckResult(
        citation=citation.citation,
        kind=citation.kind,
        status="Unverified",
        paragraph_index=citation.paragraph_index,
        section_ref=citation.section_ref,
        source="CourtListener REST v4",
        detail="Lookup returned an ambiguous status; verify manually.",
    )


def _lookup_govinfo_usc(
    citation: ExtractedCitation,
    client: httpx.Client | None,
    *,
    api_key: str | None = None,
) -> CitationCheckResult:
    """Verify a U.S.C. section via GovInfo API using optional process-env GOVINFO_API_KEY."""
    if not api_key or client is None:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="Manual Statutory Review",
            detail=(
                "Federal statute extracted; confirm current statutory text in the official U.S. Code "
                "(or configure GOVINFO_API_KEY for live lookup)."
            ),
        )

    if not citation.title or not citation.section:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="GovInfo U.S. Code API",
            detail="Could not parse U.S.C. title and section cleanly; verify manually.",
        )

    base_section = citation.section.split("(", 1)[0].strip()
    query = f'collection:USCODE title:{citation.title} "{citation.title} U.S.C. {base_section}"'

    try:
        resp = client.post(
            GOVINFO_SEARCH_URL,
            json={"query": query, "pageSize": 5, "offsetMark": "*"},
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "application/json",
                "X-Api-Key": api_key,
            },
        )
    except httpx.HTTPError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="GovInfo U.S. Code API",
            detail="GovInfo lookup unreachable; confirm statutory text manually.",
        )

    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="GovInfo U.S. Code API",
            detail=f"GovInfo lookup unavailable (HTTP {resp.status_code}); verify manually.",
        )

    if resp.status_code == 404:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="GovInfo U.S. Code API",
            detail=f"Section {base_section} not found in Title {citation.title} U.S.C.",
        )

    try:
        payload = resp.json()
    except ValueError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="GovInfo U.S. Code API",
            detail="Unexpected response format from GovInfo; verify manually.",
        )

    results = payload.get("results") if isinstance(payload, dict) else None
    if isinstance(results, list):
        sec_token = f"-sec{base_section.lower()}"
        title_token = f"-title{citation.title.lower()}"
        for item in results:
            if not isinstance(item, dict):
                continue
            granule_id = str(item.get("granuleId") or "")
            package_id = str(item.get("packageId") or "")
            title_text = str(item.get("title") or "").strip().rstrip(".")
            gid_low = granule_id.lower()
            pid_low = package_id.lower()
            if (
                gid_low.startswith("uscode-")
                and title_token in gid_low
                and (gid_low.endswith(sec_token) or f"{sec_token}-" in gid_low)
            ) or (
                pid_low.startswith("uscode-")
                and title_token in pid_low
                and f"§ {base_section}" in title_text
            ):
                public_url = (
                    f"https://www.govinfo.gov/app/details/{package_id}/{granule_id}"
                    if package_id and granule_id
                    else (f"https://www.govinfo.gov/app/details/{package_id}" if package_id else None)
                )
                label = title_text or f"{citation.title} U.S.C. § {base_section}"
                return CitationCheckResult(
                    citation=citation.citation,
                    kind=citation.kind,
                    status="Verified",
                    paragraph_index=citation.paragraph_index,
                    section_ref=citation.section_ref,
                    source="GovInfo U.S. Code API",
                    detail=f"Resolved in GovInfo U.S. Code: {label}.",
                    url=public_url,
                )

    return CitationCheckResult(
        citation=citation.citation,
        kind=citation.kind,
        status="Not Found",
        paragraph_index=citation.paragraph_index,
        section_ref=citation.section_ref,
        source="GovInfo U.S. Code API",
        detail=f"Section {base_section} not found in Title {citation.title} U.S.C.",
    )


def _fetch_ecfr_title_dates(client: httpx.Client) -> dict[str, str] | None:
    """Fetch current up_to_date_as_of dates per CFR title from keyless eCFR API v1."""
    try:
        resp = client.get(
            ECFR_TITLES_URL,
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
        )
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    titles = data.get("titles") if isinstance(data, dict) else None
    if not isinstance(titles, list):
        return None
    dates: dict[str, str] = {}
    for entry in titles:
        if isinstance(entry, dict) and entry.get("number") is not None:
            as_of = entry.get("up_to_date_as_of") or entry.get("latest_issue_date")
            if isinstance(as_of, str) and as_of:
                dates[str(entry["number"])] = as_of
    return dates


def _lookup_ecfr(
    citation: ExtractedCitation,
    client: httpx.Client,
    title_dates: dict[str, str] | None,
) -> CitationCheckResult:
    """Verify a C.F.R. section against keyless eCFR API v1."""
    if not citation.title or not citation.section:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail="Could not parse C.F.R. title and section cleanly; verify manually.",
        )

    if title_dates is None:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail="eCFR service unreachable or rate-limited; verify manually.",
        )

    as_of = title_dates.get(citation.title)
    if not as_of:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail=f"Title {citation.title} does not exist in the current eCFR index.",
        )

    url = ECFR_ANCESTRY_TEMPLATE.format(date=as_of, title=citation.title)
    try:
        resp = client.get(
            url,
            params={"section": citation.section},
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
        )
    except httpx.HTTPError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail="eCFR lookup timed out or failed; verify manually.",
        )

    if resp.status_code == 429 or resp.status_code >= 500:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail=f"eCFR rate-limited or unavailable (HTTP {resp.status_code}); verify manually.",
        )

    if resp.status_code == 404:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Not Found",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail=f"Section {citation.section} not found in Title {citation.title} C.F.R.",
        )

    try:
        payload = resp.json()
    except ValueError:
        return CitationCheckResult(
            citation=citation.citation,
            kind=citation.kind,
            status="Unverified",
            paragraph_index=citation.paragraph_index,
            section_ref=citation.section_ref,
            source="eCFR API v1",
            detail="Unexpected eCFR response format; verify manually.",
        )

    ancestors = payload.get("ancestors") if isinstance(payload, dict) else None
    if isinstance(ancestors, list):
        for node in ancestors:
            if isinstance(node, dict) and node.get("type") == "section":
                label = str(node.get("label") or f"{citation.title} C.F.R. § {citation.section}").rstrip(".")
                return CitationCheckResult(
                    citation=citation.citation,
                    kind=citation.kind,
                    status="Verified",
                    paragraph_index=citation.paragraph_index,
                    section_ref=citation.section_ref,
                    source="eCFR API v1",
                    detail=f"Resolved in eCFR ({as_of}): {label}.",
                    url=f"https://www.ecfr.gov/current/title-{citation.title}/section-{citation.section}",
                )

    return CitationCheckResult(
        citation=citation.citation,
        kind=citation.kind,
        status="Not Found",
        paragraph_index=citation.paragraph_index,
        section_ref=citation.section_ref,
        source="eCFR API v1",
        detail=f"Section {citation.section} was not resolved in Title {citation.title} C.F.R.",
    )


def verify_citations(
    text: str,
    *,
    paragraphs: Sequence[ParsedParagraph] | None = None,
    allow_live_lookup: bool = False,
    http_client: httpx.Client | None = None,
    timeout_seconds: float = 6.0,
    max_live_lookups: int = MAX_LIVE_CITATIONS_PER_REQUEST,
) -> dict[str, Any]:
    """Extract and optionally verify citations with strict three-valued outcomes and lookup cap."""
    extracted = extract_citations(text, paragraphs=paragraphs)
    results: list[CitationCheckResult] = []
    live_cap = max(0, int(max_live_lookups))

    if not extracted:
        return {
            "total": 0,
            "verified_count": 0,
            "not_found_count": 0,
            "unverified_count": 0,
            "live_lookup_used": allow_live_lookup,
            "disclaimer": CITATION_DISCLAIMER,
            "citations": [],
        }

    cl_token = _process_env_token("COURTLISTENER_API_TOKEN") if allow_live_lookup else None
    govinfo_key = _process_env_token("GOVINFO_API_KEY") if allow_live_lookup else None

    needs_client = allow_live_lookup and live_cap > 0 and any(
        c.kind in ("case", "cfr") or (c.kind == "usc" and govinfo_key is not None)
        for c in extracted
    )
    owns_client = needs_client and http_client is None
    client = (
        http_client
        if http_client is not None
        else (httpx.Client(timeout=timeout_seconds, follow_redirects=False) if owns_client else None)
    )

    try:
        ecfr_dates: dict[str, str] | None = None
        ecfr_fetched = False
        live_lookups_used = 0

        for cit in extracted:
            if cit.kind == "placeholder":
                results.append(
                    CitationCheckResult(
                        citation=cit.citation,
                        kind=cit.kind,
                        status="Not Found",
                        paragraph_index=cit.paragraph_index,
                        section_ref=cit.section_ref,
                        source="Local Placeholder Check",
                        detail="Unresolved citation placeholder must be replaced with a verified authority.",
                    )
                )
            elif not allow_live_lookup:
                results.append(
                    CitationCheckResult(
                        citation=cit.citation,
                        kind=cit.kind,
                        status="Unverified",
                        paragraph_index=cit.paragraph_index,
                        section_ref=cit.section_ref,
                        source="Manual Statutory Review" if cit.kind == "usc" else "Offline Check",
                        detail=(
                            "Federal statute extracted; confirm current statutory text in the official U.S. Code."
                            if cit.kind == "usc"
                            else "Enable online citation lookup or confirm manually against an official source."
                        ),
                    )
                )
            elif cit.kind == "usc":
                if govinfo_key and client is not None:
                    if live_lookups_used >= live_cap:
                        results.append(
                            CitationCheckResult(
                                citation=cit.citation,
                                kind=cit.kind,
                                status="Unverified",
                                paragraph_index=cit.paragraph_index,
                                section_ref=cit.section_ref,
                                source="Lookup Cap",
                                detail=(
                                    f"Live citation lookup cap reached ({live_cap} per request); "
                                    "verify remaining authorities manually."
                                ),
                            )
                        )
                    else:
                        live_lookups_used += 1
                        results.append(_lookup_govinfo_usc(cit, client, api_key=govinfo_key))
                else:
                    results.append(_lookup_govinfo_usc(cit, None, api_key=None))
            elif client is None:
                results.append(
                    CitationCheckResult(
                        citation=cit.citation,
                        kind=cit.kind,
                        status="Unverified",
                        paragraph_index=cit.paragraph_index,
                        section_ref=cit.section_ref,
                        source="Offline Check",
                        detail="Citation verification client unavailable; confirm manually.",
                    )
                )
            elif live_lookups_used >= live_cap:
                results.append(
                    CitationCheckResult(
                        citation=cit.citation,
                        kind=cit.kind,
                        status="Unverified",
                        paragraph_index=cit.paragraph_index,
                        section_ref=cit.section_ref,
                        source="Lookup Cap",
                        detail=(
                            f"Live citation lookup cap reached ({live_cap} per request); "
                            "verify remaining authorities manually."
                        ),
                    )
                )
            elif cit.kind == "case":
                live_lookups_used += 1
                results.append(_lookup_courtlistener(cit, client, api_token=cl_token))
            elif cit.kind == "cfr":
                live_lookups_used += 1
                if not ecfr_fetched:
                    ecfr_dates = _fetch_ecfr_title_dates(client)
                    ecfr_fetched = True
                results.append(_lookup_ecfr(cit, client, ecfr_dates))
    finally:
        if owns_client and client is not None:
            client.close()

    verified_count = sum(1 for r in results if r.status == "Verified")
    not_found_count = sum(1 for r in results if r.status == "Not Found")
    unverified_count = sum(1 for r in results if r.status == "Unverified")

    return {
        "total": len(results),
        "verified_count": verified_count,
        "not_found_count": not_found_count,
        "unverified_count": unverified_count,
        "live_lookup_used": allow_live_lookup,
        "disclaimer": CITATION_DISCLAIMER,
        "citations": [r.to_dict() for r in results],
    }
