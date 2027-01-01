"""Context-aware local legal document intelligence (zero extra cloud calls, stdlib only).

Parses numbered paragraphs, headings, defined terms, and internal cross-references locally,
pairs linked definition paragraphs with flagged operative clauses, detects contextual
implied-privilege language (categories and paragraph indices only; never echoes or persists
raw privileged text), and computes explicit three-valued document status.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ramen_foundry.legal import has_unresolved_cite_placeholders, scan_privilege_markers

DocumentStatus = Literal["Verified", "Flagged", "Unverified: Manual Review"]

MAX_PARAGRAPHS = 500
MAX_DEFINED_TERMS = 100

_SECTION_HEADING_RE = re.compile(
    r"^\s*(?:(?P<sec>(?:Section|Article|Paragraph)\s+[0-9IVX]+(?:\.[0-9]+)*)|(?P<num>\d+(?:\.\d+)*))\s*[.):-]?\s*(?P<heading>[A-Z][A-Za-z0-9 &/'-]{2,70}?)(?:\s*[.:]\s+|\s*\n|$)"
)

_DEFINED_TERM_RE = re.compile(
    r'["\u201c]([A-Z][A-Za-z0-9 /-]{1,40})["\u201d]\s+(?:means|shall\s+mean|refers\s+to|is\s+defined\s+as)\b'
)

_PAREN_DEFINED_TERM_RE = re.compile(
    r'\(\s*(?:collectively\s*,?\s*)?(?:the\s+)?["\u201c]([A-Z][A-Za-z0-9 /-]{1,40})["\u201d]\s*\)'
)

_CROSS_REF_RE = re.compile(
    r"\b((?:Section|Article|Paragraph)\s+[0-9IVX]+(?:\.[0-9]+)*)\b",
    re.IGNORECASE,
)

_IMPLIED_PRIVILEGE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "implied_litigation_strategy",
        re.compile(
            r"(?i)\b(?:"
            r"litigation\s+exposure|"
            r"adverse\s+verdict\s+risk|"
            r"likelihood\s+of\s+prevailing|"
            r"internal\s+defense\s+assessment|"
            r"counsel(?:'s)?\s+(?:assessment|evaluation|view)\s+of|"
            r"merits\s+weakness|"
            r"defense\s+posture|"
            r"anticipated\s+dispute"
            r")\b"
        ),
    ),
    (
        "implied_settlement_authority",
        re.compile(
            r"(?i)\b(?:"
            r"bottom[-\s]line\s+settlement|"
            r"settlement\s+reserve(?:\s+authority)?|"
            r"reserve\s+authority|"
            r"settlement\s+range|"
            r"maximum\s+(?:we|client)\s+(?:will|would)\s+authorize|"
            r"walk[-\s]away\s+(?:figure|number)"
            r")\b"
        ),
    ),
    (
        "implied_client_confidence",
        re.compile(
            r"(?i)\b(?:"
            r"do\s+not\s+share\s+with\s+opposing|"
            r"internal\s+counsel\s+analysis|"
            r"off[-\s]the[-\s]record\s+counsel"
            r")\b"
        ),
    ),
)

_AUTHORITY_RISK_RE = re.compile(
    r"(?i)\b(?:"
    r"accept(?:s|ing)?\s+(?:the\s+)?(?:binding\s+)?settlement|"
    r"waive(?:s|r|ing)?\s+(?:all\s+)?(?:legal\s+)?(?:rights|claims)|"
    r"without\s+(?:prior\s+)?(?:client|signatory)\s+(?:approval|authority|consent|authorization)|"
    r"binding\s+release\s+of\s+all\s+claims"
    r")\b"
)

_EXCLUSION_DEF_RE = re.compile(
    r"(?i)\b(?:exclud(?:es|ing)|shall\s+not\s+include)\b[^.]{0,120}\b(?:consequential|indirect|punitive|incidental)\b"
)
_CAP_DEF_RE = re.compile(
    r"(?i)\b(?:cap|capped\s+at|maximum\s+aggregate\s+liability|shall\s+not\s+exceed)\b[^.]{0,80}\$[\d,]+|\$[\d,]+\s*(?:cap|maximum)"
)
_OVERRIDE_INC_RE = re.compile(
    r"(?i)\b(?:includ(?:es|ing)\s+(?:all\s+)?(?:consequential|indirect|punitive)|without\s+(?:any\s+)?(?:liability\s+)?cap|uncapped|unlimited\s+liability|notwithstanding\s+section\s+\d+)\b"
)


@dataclass(frozen=True)
class ParsedParagraph:
    """One parsed paragraph in a legal document (text stays strictly in local memory)."""

    index: int
    section_ref: str | None
    heading: str | None
    text: str
    char_count: int


@dataclass(frozen=True)
class DefinedTerm:
    """A defined term anchored to its source definition paragraph."""

    term: str
    paragraph_index: int
    section_ref: str | None
    has_exclusion: bool
    has_cap: bool


@dataclass(frozen=True)
class DependencyLink:
    """Cross-clause link from an operative paragraph to a definition or referenced section."""

    source_paragraph: int
    source_section: str | None
    target_paragraph: int
    target_section: str | None
    link_type: Literal["defined_term", "cross_reference"]
    label: str


@dataclass(frozen=True)
class CrossClauseContradiction:
    """Detected inconsistency between a definition paragraph and an operative clause."""

    code: str
    definition_paragraph: int
    operative_paragraph: int
    term: str
    summary: str
    recommended_action: str
    paired_paragraphs: tuple[int, int]


@dataclass(frozen=True)
class PrivilegeSignal:
    """Category and paragraph locator only; never stores raw privileged text."""

    category: str
    signal_kind: Literal["explicit", "implied"]
    paragraph_index: int
    section_ref: str | None


@dataclass(frozen=True)
class AuthoritySignal:
    """Paragraph locator for binding settlement or waiver language needing client authority."""

    paragraph_index: int
    section_ref: str | None
    summary: str


@dataclass(frozen=True)
class DocumentIntelligence:
    """Complete local structural and risk analysis of a document."""

    paragraphs: tuple[ParsedParagraph, ...]
    defined_terms: tuple[DefinedTerm, ...]
    dependency_links: tuple[DependencyLink, ...]
    contradictions: tuple[CrossClauseContradiction, ...]
    privilege_signals: tuple[PrivilegeSignal, ...]
    authority_signals: tuple[AuthoritySignal, ...]
    cite_placeholder_paragraphs: tuple[int, ...]

    def privileged_paragraph_indices(self) -> frozenset[int]:
        return frozenset(sig.paragraph_index for sig in self.privilege_signals)

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize strictly non-privileged structural metadata (never raw text)."""
        return {
            "paragraph_count": len(self.paragraphs),
            "sections": [
                {
                    "paragraph_index": p.index,
                    "section_ref": p.section_ref or f"Paragraph {p.index}",
                    "heading": p.heading,
                    "char_count": p.char_count,
                }
                for p in self.paragraphs
            ],
            "defined_terms": [
                {
                    "term": d.term,
                    "paragraph_index": d.paragraph_index,
                    "section_ref": d.section_ref or f"Paragraph {d.paragraph_index}",
                    "has_exclusion": d.has_exclusion,
                    "has_cap": d.has_cap,
                }
                for d in self.defined_terms
            ],
            "dependency_links": [
                {
                    "source_paragraph": link.source_paragraph,
                    "source_section": link.source_section or f"Paragraph {link.source_paragraph}",
                    "target_paragraph": link.target_paragraph,
                    "target_section": link.target_section or f"Paragraph {link.target_paragraph}",
                    "link_type": link.link_type,
                    "label": link.label,
                }
                for link in self.dependency_links
            ],
            "contradictions": [
                {
                    "code": c.code,
                    "definition_paragraph": c.definition_paragraph,
                    "operative_paragraph": c.operative_paragraph,
                    "term": c.term,
                    "summary": c.summary,
                    "recommended_action": c.recommended_action,
                    "paired_paragraphs": list(c.paired_paragraphs),
                }
                for c in self.contradictions
            ],
            "privilege_signals": [
                {
                    "category": s.category,
                    "signal_kind": s.signal_kind,
                    "paragraph_index": s.paragraph_index,
                    "section_ref": s.section_ref or f"Paragraph {s.paragraph_index}",
                }
                for s in self.privilege_signals
            ],
            "authority_signals": [
                {
                    "paragraph_index": a.paragraph_index,
                    "section_ref": a.section_ref or f"Paragraph {a.paragraph_index}",
                    "summary": a.summary,
                }
                for a in self.authority_signals
            ],
            "cite_placeholder_paragraphs": list(self.cite_placeholder_paragraphs),
        }


def parse_paragraphs(text: str) -> list[ParsedParagraph]:
    """Split a legal draft into numbered paragraphs with section and heading metadata."""
    cleaned = text.replace("\r\n", "\n").strip()
    if not cleaned:
        return []

    raw_blocks = [blk.strip() for blk in re.split(r"\n\s*\n+", cleaned) if blk.strip()]
    if len(raw_blocks) == 1 and "\n" in raw_blocks[0]:
        # Handle single-newline separated numbered sections cleanly.
        lines = raw_blocks[0].splitlines()
        split_blocks: list[str] = []
        current: list[str] = []
        for line in lines:
            if current and re.match(r"^\s*(?:Section|Article|Paragraph|\d+\.)\s+", line, re.IGNORECASE):
                split_blocks.append("\n".join(current).strip())
                current = [line]
            else:
                current.append(line)
        if current:
            split_blocks.append("\n".join(current).strip())
        if len(split_blocks) > 1:
            raw_blocks = split_blocks

    paragraphs: list[ParsedParagraph] = []
    for idx, block in enumerate(raw_blocks, start=1):
        match = _SECTION_HEADING_RE.match(block)
        section_ref: str | None = None
        heading: str | None = None
        if match:
            if match.group("sec"):
                section_ref = re.sub(r"\s+", " ", match.group("sec").strip())
            elif match.group("num"):
                section_ref = f"Section {match.group('num').strip()}"
            raw_heading = (match.group("heading") or "").strip(" .:-")
            if raw_heading:
                heading = raw_heading
        paragraphs.append(
            ParsedParagraph(
                index=idx,
                section_ref=section_ref,
                heading=heading,
                text=block,
                char_count=len(block),
            )
        )
    return paragraphs


def _normalize_ref(ref: str) -> str:
    return re.sub(r"\s+", " ", ref.strip().lower())


def analyze_document(
    text: str,
    *,
    known_confidential_terms: Sequence[str] = (),
) -> DocumentIntelligence:
    """Run local structural, cross-clause, and implied-privilege analysis (zero cloud calls)."""
    paragraphs = parse_paragraphs(text)[:MAX_PARAGRAPHS]
    if not paragraphs:
        return DocumentIntelligence((), (), (), (), (), (), ())

    # 1. Index sections and extract defined terms (bounded to prevent quadratic CPU spikes).
    section_to_para: dict[str, ParsedParagraph] = {}
    defined_map: dict[str, DefinedTerm] = {}
    for para in paragraphs:
        if para.section_ref:
            section_to_para[_normalize_ref(para.section_ref)] = para
        if len(defined_map) >= MAX_DEFINED_TERMS:
            continue
        found_terms: list[str] = []
        for m in _DEFINED_TERM_RE.finditer(para.text):
            found_terms.append(m.group(1).strip())
        for m in _PAREN_DEFINED_TERM_RE.finditer(para.text):
            found_terms.append(m.group(1).strip())
        for term in found_terms:
            key = term.lower()
            if key not in defined_map:
                defined_map[key] = DefinedTerm(
                    term=term,
                    paragraph_index=para.index,
                    section_ref=para.section_ref,
                    has_exclusion=bool(_EXCLUSION_DEF_RE.search(para.text)),
                    has_cap=bool(_CAP_DEF_RE.search(para.text)),
                )
                if len(defined_map) >= MAX_DEFINED_TERMS:
                    break

    # Precompile a single combined regex once across all extracted defined terms.
    combined_term_re: re.Pattern[str] | None = None
    if defined_map:
        ordered_terms = sorted(defined_map.values(), key=lambda d: len(d.term), reverse=True)
        combined_term_re = re.compile(
            r"(?i)(?<!\w)(" + "|".join(re.escape(d.term) for d in ordered_terms) + r")(?!\w)"
        )

    # 2. Build cross-clause dependency graph and detect contradictions.
    links: list[DependencyLink] = []
    seen_links: set[tuple[int, int, str, str]] = set()
    contradictions: list[CrossClauseContradiction] = []
    seen_contradictions: set[tuple[int, int, str]] = set()

    for para in paragraphs:
        # Cross-references (e.g., "Section 1")
        for ref_match in _CROSS_REF_RE.finditer(para.text):
            raw_ref = re.sub(r"\s+", " ", ref_match.group(1).strip())
            target = section_to_para.get(_normalize_ref(raw_ref))
            if target is not None and target.index != para.index:
                key = (para.index, target.index, "cross_reference", raw_ref)
                if key not in seen_links:
                    seen_links.add(key)
                    links.append(
                        DependencyLink(
                            source_paragraph=para.index,
                            source_section=para.section_ref,
                            target_paragraph=target.index,
                            target_section=target.section_ref,
                            link_type="cross_reference",
                            label=raw_ref,
                        )
                    )

        # Defined-term usage links & cross-clause contradiction checks (single linear pass).
        if combined_term_re is not None:
            has_override_inc: bool | None = None
            matched_keys: set[str] = set()
            for term_match in combined_term_re.finditer(para.text):
                tkey = term_match.group(1).lower()
                if tkey in matched_keys:
                    continue
                matched_keys.add(tkey)
                defn = defined_map.get(tkey)
                if defn is None or defn.paragraph_index == para.index:
                    continue
                key = (para.index, defn.paragraph_index, "defined_term", defn.term)
                if key not in seen_links:
                    seen_links.add(key)
                    links.append(
                        DependencyLink(
                            source_paragraph=para.index,
                            source_section=para.section_ref,
                            target_paragraph=defn.paragraph_index,
                            target_section=defn.section_ref,
                            link_type="defined_term",
                            label=defn.term,
                        )
                    )

                if defn.has_exclusion or defn.has_cap:
                    if has_override_inc is None:
                        has_override_inc = bool(_OVERRIDE_INC_RE.search(para.text))
                    if has_override_inc:
                        ckey = (defn.paragraph_index, para.index, defn.term)
                        if ckey not in seen_contradictions:
                            seen_contradictions.add(ckey)
                            def_loc = defn.section_ref or f"Paragraph {defn.paragraph_index}"
                            op_loc = para.section_ref or f"Paragraph {para.index}"
                            contradictions.append(
                                CrossClauseContradiction(
                                    code="CROSS_CLAUSE_CONTRADICTION",
                                    definition_paragraph=defn.paragraph_index,
                                    operative_paragraph=para.index,
                                    term=defn.term,
                                    summary=(
                                        f"{op_loc} conflicts with {def_loc} on the defined term "
                                        f'"{defn.term}" (overrides defined exclusions or liability cap).'
                                    ),
                                    recommended_action=(
                                        f"Reconcile {op_loc} with the definition in {def_loc} before "
                                        "circulating or signing."
                                    ),
                                    paired_paragraphs=(defn.paragraph_index, para.index),
                                )
                            )

    # 3. Explicit + implied privilege detection (strictly categories & paragraph indices only).
    privilege_signals: list[PrivilegeSignal] = []
    seen_priv: set[tuple[str, str, int]] = set()
    for para in paragraphs:
        explicit_scan = scan_privilege_markers(
            para.text, known_confidential_terms=tuple(known_confidential_terms)
        )
        for cat in explicit_scan.categories:
            pk = (cat, "explicit", para.index)
            if pk not in seen_priv:
                seen_priv.add(pk)
                privilege_signals.append(
                    PrivilegeSignal(
                        category=cat,
                        signal_kind="explicit",
                        paragraph_index=para.index,
                        section_ref=para.section_ref,
                    )
                )
        for cat, pat in _IMPLIED_PRIVILEGE_PATTERNS:
            if pat.search(para.text):
                pk = (cat, "implied", para.index)
                if pk not in seen_priv:
                    seen_priv.add(pk)
                    privilege_signals.append(
                        PrivilegeSignal(
                            category=cat,
                            signal_kind="implied",
                            paragraph_index=para.index,
                            section_ref=para.section_ref,
                        )
                    )

    # 4. Binding settlement / waiver authority risk locators & unresolved citation placeholders.
    authority_signals: list[AuthoritySignal] = []
    cite_placeholder_paragraphs: list[int] = []
    for para in paragraphs:
        if has_unresolved_cite_placeholders(para.text):
            cite_placeholder_paragraphs.append(para.index)
        if _AUTHORITY_RISK_RE.search(para.text):
            loc = para.section_ref or f"Paragraph {para.index}"
            authority_signals.append(
                AuthoritySignal(
                    paragraph_index=para.index,
                    section_ref=para.section_ref,
                    summary=f"{loc} proposes a binding settlement or waiver requiring documented client authority.",
                )
            )

    return DocumentIntelligence(
        paragraphs=tuple(paragraphs),
        defined_terms=tuple(defined_map.values()),
        dependency_links=tuple(links),
        contradictions=tuple(contradictions),
        privilege_signals=tuple(privilege_signals),
        authority_signals=tuple(authority_signals),
        cite_placeholder_paragraphs=tuple(cite_placeholder_paragraphs),
    )


def build_paired_clause_context(
    intel: DocumentIntelligence,
    flagged_paragraphs: Sequence[int] = (),
    *,
    max_chars: int = 1600,
) -> tuple[str, list[int]]:
    """Pair linked definition paragraphs with flagged operative clauses without leaking privileged text.

    Returns (compact_safe_context, included_paragraph_indices). Any paragraph with explicit or
    implied privilege signals is strictly excluded from the paired excerpt.
    """
    privileged = intel.privileged_paragraph_indices()
    selected: set[int] = set()

    for idx in flagged_paragraphs:
        if idx not in privileged:
            selected.add(idx)

    for contradiction in intel.contradictions:
        for idx in contradiction.paired_paragraphs:
            if idx not in privileged:
                selected.add(idx)

    # Pull linked definition paragraphs for any selected operative clause.
    for link in intel.dependency_links:
        if link.source_paragraph in selected and link.target_paragraph not in privileged:
            selected.add(link.target_paragraph)

    ordered = sorted(selected)
    para_map = {p.index: p for p in intel.paragraphs}
    chunks: list[str] = []
    included: list[int] = []
    total = 0

    for idx in ordered:
        para = para_map.get(idx)
        if para is None:
            continue
        label = para.section_ref or f"Paragraph {para.index}"
        piece = f"[{label}] {para.text}"
        if total + len(piece) > max_chars and chunks:
            break
        chunks.append(piece)
        included.append(idx)
        total += len(piece) + 2

    return "\n\n".join(chunks), included


def compute_document_status(
    *,
    has_flags: bool,
    verified_positive: bool,
    unverified_citations: int = 0,
) -> DocumentStatus:
    """Strict three-valued document status; never equates zero triggers with automatic clean."""
    if has_flags:
        return "Flagged"
    if verified_positive and unverified_citations == 0:
        return "Verified"
    return "Unverified: Manual Review"
