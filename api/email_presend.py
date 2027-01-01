"""Privacy-strict local Outlook / email pre-send analysis (zero raw text persisted or echoed).

Screens To/CC external domains, subject, body, and attachment names locally for:
  - External recipients and mixed internal/external autocomplete risks
  - Explicit privilege markers (via imported ramen foundry scan_privilege_markers)
  - Implied litigation strategy and settlement-reserve language (via api.doc_intel)
  - Privileged attachment names
  - Unauthorized binding settlement or waiver language

Never echoes or stores raw email subjects, bodies, recipient addresses, or privileged filenames.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Any, Literal

from ramen_foundry.legal import scan_privilege_markers

from api.doc_intel import analyze_document

DEFAULT_INTERNAL_DOMAINS: tuple[str, ...] = ("firm.example",)

EmailVerdictCode = Literal["ALLOW", "REVIEW_RECIPIENT", "HOLD", "BLOCK"]

EMAIL_VERDICT_LABELS: dict[str, str] = {
    "ALLOW": "Ready to Send",
    "REVIEW_RECIPIENT": "Review Recipient",
    "HOLD": "Supervising Attorney Approval Required",
    "BLOCK": "Blocked: Action Needed",
}

_EMAIL_DOMAIN_RE = re.compile(r"@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_STRICT_DOMAIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,}$")

_PRIVILEGED_ATTACHMENT_RE = re.compile(
    r"(?i)(?:"
    r"privileg|confidential|work[-_ ]?product|attorney[-_ ]?client|"
    r"litigation[-_ ]?strategy|settlement[-_ ]?(?:authority|reserve|bottom)|"
    r"internal[-_ ]?(?:memo|assessment|review)|counsel[-_ ]?notes|fre[-_ ]?408"
    r")"
)


def get_configured_internal_domains(extra_domains: Sequence[str] = ()) -> tuple[str, ...]:
    """Resolve internal domains from default + process-env RAMEN_INTERNAL_DOMAINS + caller input."""
    domains: list[str] = list(DEFAULT_INTERNAL_DOMAINS)
    env_raw = os.environ.get("RAMEN_INTERNAL_DOMAINS", "").strip()
    if env_raw:
        for item in env_raw.split(","):
            cleaned = item.strip().lower().lstrip("@")
            if cleaned and cleaned not in domains:
                domains.append(cleaned)
    for item in extra_domains:
        if isinstance(item, str):
            cleaned = item.strip().lower().lstrip("@")
            if cleaned and cleaned not in domains:
                domains.append(cleaned)
    return tuple(domains)


def extract_email_domain(address: str) -> str | None:
    """Extract normalized lowercase domain from the real RFC 5322 addr-spec (immune to display-name spoofing)."""
    if not isinstance(address, str):
        return None
    raw = address.strip()
    if not raw:
        return None

    # Use stdlib RFC 5322 parser so '"colleague@firm.example" <attacker@external.invalid>'
    # yields 'attacker@external.invalid' rather than matching the display name.
    _, parsed_addr = parseaddr(raw)
    candidate = parsed_addr.strip()
    if candidate and "@" in candidate and not any(ch.isspace() for ch in candidate):
        _, domain_part = candidate.rsplit("@", 1)
        cleaned = domain_part.strip().lower().rstrip(".")
        if _STRICT_DOMAIN_RE.match(cleaned):
            return cleaned

    # Fallback for malformed / non-standard strings: inspect the final @domain occurrence.
    matches = _EMAIL_DOMAIN_RE.findall(raw)
    if not matches:
        return None
    cleaned = matches[-1].strip().lower().rstrip(".")
    return cleaned if _STRICT_DOMAIN_RE.match(cleaned) else None


@dataclass(frozen=True)
class EmailPreSendReport:
    """Strictly non-privileged summary of an email pre-send check."""

    verdict: EmailVerdictCode
    verdict_label: str
    recommended_gate: Literal["privilege", "binding"]
    has_external_recipients: bool
    external_recipient_count: int
    internal_recipient_count: int
    external_domain_count: int
    mixed_internal_external: bool
    subject_has_privilege: bool
    body_has_privilege: bool
    body_has_implied_privilege: bool
    privileged_attachment_count: int
    total_attachment_count: int
    has_binding_authority_risk: bool
    privilege_categories: tuple[str, ...]
    issues: tuple[dict[str, Any], ...]

    @property
    def has_any_privilege_risk(self) -> bool:
        return (
            self.subject_has_privilege
            or self.body_has_privilege
            or self.body_has_implied_privilege
            or self.privileged_attachment_count > 0
        )

    @property
    def safe_destination_id(self) -> str:
        return "EXTERNAL-EMAIL-RECIPIENT" if self.has_external_recipients else "INTERNAL-EMAIL-WORKSPACE"

    def to_public_dict(self) -> dict[str, Any]:
        """Return strictly sanitized counts, booleans, and categories (zero raw email data)."""
        return {
            "verdict": self.verdict,
            "verdict_label": self.verdict_label,
            "recommended_gate": self.recommended_gate,
            "has_external_recipients": self.has_external_recipients,
            "external_recipient_count": self.external_recipient_count,
            "internal_recipient_count": self.internal_recipient_count,
            "external_domain_count": self.external_domain_count,
            "mixed_internal_external": self.mixed_internal_external,
            "subject_has_privilege": self.subject_has_privilege,
            "body_has_privilege": self.body_has_privilege,
            "body_has_implied_privilege": self.body_has_implied_privilege,
            "privileged_attachment_count": self.privileged_attachment_count,
            "total_attachment_count": self.total_attachment_count,
            "has_binding_authority_risk": self.has_binding_authority_risk,
            "privilege_categories": list(self.privilege_categories),
        }


def analyze_email_presend(
    *,
    to: Sequence[str],
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    subject: str = "",
    body: str = "",
    attachment_names: Sequence[str] = (),
    internal_domains: Sequence[str] = (),
    known_confidential_terms: Sequence[str] = (),
    has_counsel_signoff: bool = False,
    has_client_authority: bool = False,
) -> EmailPreSendReport:
    """Analyze compose To/CC/BCC recipients, subject, body, and attachment names with 0 raw text echoed."""
    allowed_internal = set(get_configured_internal_domains(internal_domains))
    terms = tuple(t for t in known_confidential_terms if isinstance(t, str) and t.strip())

    to_recipients = [r.strip() for r in to if isinstance(r, str) and r.strip()]
    cc_recipients = [r.strip() for r in cc if isinstance(r, str) and r.strip()]
    bcc_recipients = [r.strip() for r in bcc if isinstance(r, str) and r.strip()]
    internal_count = 0
    external_count = 0
    to_internal_count = 0
    external_domains: set[str] = set()

    for addr in to_recipients:
        domain = extract_email_domain(addr)
        if not domain:
            continue
        if domain in allowed_internal:
            internal_count += 1
            to_internal_count += 1
        else:
            external_count += 1
            external_domains.add(domain)

    for addr in (*cc_recipients, *bcc_recipients):
        domain = extract_email_domain(addr)
        if not domain:
            continue
        if domain in allowed_internal:
            internal_count += 1
        else:
            external_count += 1
            external_domains.add(domain)

    has_external = external_count > 0
    # Flag mixed internal/external risk when To: includes an internal colleague alongside any external
    # recipient in To/CC/BCC (classic reply-all / autocomplete / external-BCC mistake).
    mixed = has_external and to_internal_count > 0

    subj_scan = scan_privilege_markers(subject, known_confidential_terms=terms)
    subj_intel = analyze_document(subject, known_confidential_terms=terms)
    body_scan = scan_privilege_markers(body, known_confidential_terms=terms)
    body_intel = analyze_document(body, known_confidential_terms=terms)

    subject_has_priv = subj_scan.has_privilege_markers or len(subj_intel.privilege_signals) > 0
    body_has_explicit = body_scan.has_privilege_markers or any(
        s.signal_kind == "explicit" for s in body_intel.privilege_signals
    )
    body_has_implied = any(s.signal_kind == "implied" for s in body_intel.privilege_signals)

    clean_attachments = [a.strip() for a in attachment_names if isinstance(a, str) and a.strip()]
    priv_attachments = [a for a in clean_attachments if _PRIVILEGED_ATTACHMENT_RE.search(a)]

    categories: list[str] = []
    for cat in (
        *subj_scan.categories,
        *(s.category for s in subj_intel.privilege_signals),
        *body_scan.categories,
        *(s.category for s in body_intel.privilege_signals),
    ):
        if cat not in categories:
            categories.append(cat)
    if priv_attachments and "privileged_attachment" not in categories:
        categories.append("privileged_attachment")

    has_binding_risk = (
        len(body_intel.authority_signals) > 0 or len(subj_intel.authority_signals) > 0
    )
    has_priv = subject_has_priv or body_has_explicit or body_has_implied or len(priv_attachments) > 0

    issues: list[dict[str, Any]] = []

    if has_external and has_priv:
        risk_parts: list[str] = []
        if subject_has_priv:
            risk_parts.append("subject line")
        if body_has_explicit:
            risk_parts.append("privilege-marked email body")
        if body_has_implied:
            risk_parts.append("litigation strategy or settlement-reserve discussion")
        if priv_attachments:
            risk_parts.append(f"{len(priv_attachments)} confidential attachment(s)")
        joined = ", ".join(risk_parts) or "confidential matter content"
        issues.append(
            {
                "id": "email-external-privilege-block",
                "priority": 1,
                "severity": "block",
                "category": "External Confidentiality Risk",
                "title": (
                    "Wrong-recipient privilege leak risk (mixed internal and external recipients)"
                    if mixed
                    else "Privileged or litigation-strategy content addressed externally"
                ),
                "what_is_wrong": (
                    f"This draft includes {external_count} external recipient(s) alongside {joined}. "
                    "Sending outside the firm risks waiving attorney-client or work-product protection."
                ),
                "what_to_do_next": (
                    "Remove external recipients from To/CC, detach confidential files, or obtain "
                    "documented client consent before sending."
                ),
                "paragraph_index": None,
                "section_ref": "Email Recipients & Body",
                "paired_paragraphs": [],
                "statutory_anchors": ["FRE 502(a)-(b)", "ABA Model Rule 1.6"],
            }
        )

    if has_binding_risk and not (has_counsel_signoff and has_client_authority):
        issues.append(
            {
                "id": "email-binding-authority-hold",
                "priority": 1 if has_external else 2,
                "severity": "review",
                "category": "Client Signatory Authority",
                "title": "Binding settlement or waiver language lacks client approval",
                "what_is_wrong": (
                    "This email proposes accepting a binding settlement or waiving legal rights "
                    "without documented client signatory authority and supervising attorney approval."
                ),
                "what_to_do_next": (
                    "Confirm written client authorization and supervising attorney sign-off before "
                    "transmitting binding terms."
                ),
                "paragraph_index": None,
                "section_ref": "Email Body",
                "paired_paragraphs": [],
                "statutory_anchors": ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
            }
        )

    if mixed and not (has_external and has_priv):
        issues.append(
            {
                "id": "email-mixed-recipient-warning",
                "priority": 2,
                "severity": "review",
                "category": "Recipient Check",
                "title": "Mixed internal and external recipients detected",
                "what_is_wrong": (
                    f"This draft mixes {internal_count} internal recipient(s) with {external_count} "
                    "external recipient(s). Autocomplete errors frequently leak internal threads."
                ),
                "what_to_do_next": "Double-check every external address in To and CC before sending.",
                "paragraph_index": None,
                "section_ref": "To / CC Recipients",
                "paired_paragraphs": [],
                "statutory_anchors": ["ABA Model Rule 1.6(c)"],
            }
        )
    elif has_external and clean_attachments and not has_priv:
        issues.append(
            {
                "id": "email-external-attachments-review",
                "priority": 3,
                "severity": "info",
                "category": "Recipient Check",
                "title": "External recipient with file attachment(s)",
                "what_is_wrong": (
                    f"Sending {len(clean_attachments)} attachment(s) to {external_count} external recipient(s). "
                    "Verify metadata scrubbing and recipient authorization."
                ),
                "what_to_do_next": "Confirm attachments are final external versions with hidden comments removed.",
                "paragraph_index": None,
                "section_ref": "Attachments",
                "paired_paragraphs": [],
                "statutory_anchors": ["ABA Model Rule 1.6(c)"],
            }
        )

    # Determine priority-ordered verdict & gate.
    if has_external and has_priv:
        verdict: EmailVerdictCode = "BLOCK"
        recommended_gate: Literal["privilege", "binding"] = "privilege"
    elif has_binding_risk and not (has_counsel_signoff and has_client_authority):
        verdict = "HOLD"
        recommended_gate = "binding"
    elif mixed:
        verdict = "REVIEW_RECIPIENT"
        recommended_gate = "privilege"
    else:
        verdict = "ALLOW"
        recommended_gate = "binding" if has_binding_risk else "privilege"

    return EmailPreSendReport(
        verdict=verdict,
        verdict_label=EMAIL_VERDICT_LABELS[verdict],
        recommended_gate=recommended_gate,
        has_external_recipients=has_external,
        external_recipient_count=external_count,
        internal_recipient_count=internal_count,
        external_domain_count=len(external_domains),
        mixed_internal_external=mixed,
        subject_has_privilege=subject_has_priv,
        body_has_privilege=body_has_explicit,
        body_has_implied_privilege=body_has_implied,
        privileged_attachment_count=len(priv_attachments),
        total_attachment_count=len(clean_attachments),
        has_binding_authority_risk=has_binding_risk,
        privilege_categories=tuple(categories),
        issues=tuple(issues),
    )
