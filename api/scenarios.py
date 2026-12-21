"""Curated neutral legal governance scenarios, ledger seeder, and statutory anchor catalog.

Strictly non-advisory legal-operations scenarios using synthetic identifiers only.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ramen_foundry.core._sqlite import normalize_key
from ramen_foundry.core.journal import digest as journal_digest
from ramen_foundry.legal import (
    SqliteLegalLedger,
    binding_commitment_hash,
    filing_outcome_hash,
)

from api.local_eval import CLIENT_KEY_KID, COUNSEL_KEY_KID, LocalKeyring

MATTER_FILING_ID = "MATTER-2026-001"
MATTER_WALL_ID = "MATTER-2026-002"
CLIENT_ID = "CLIENT-ALPHA-01"
COUNTERPARTY_ID = "COUNTERPARTY-BETA-01"
COUNSEL_ID = "COUNSEL-001"
SIGNATORY_ID = "SIGNATORY-001"
APPROVED_TOOL_ID = "TOOL-REVIEW-ZDR"
UNVETTED_TOOL_ID = "TOOL-PUBLIC-UNVETTED"
SCREENED_ASSIGNEE_ID = "ASSIGNEE-SCREENED-09"
CITATION_1 = "CIT-2026-001"
CITATION_2 = "CIT-2026-002"
EVIDENCE_1 = "EVID-2026-001"
TEMPLATE_NDA_ID = "TMPL-NDA-STD"


def _id_digest(value: str) -> str:
    return journal_digest(normalize_key(value))


def seed_legal_ledger(ledger: SqliteLegalLedger) -> None:
    """Populate deterministic synthetic legal-operations registry entries in SqliteLegalLedger."""
    ledger.put_counsel(
        COUNSEL_ID,
        bar_number="BAR-US-2026-001",
        bar_status="active_in_good_standing",
        admitted_jurisdictions=("US-FED", "US-NY", "US-DE"),
        public_key_kid=COUNSEL_KEY_KID,
        active=True,
    )
    ledger.put_client_signatory(
        CLIENT_ID,
        SIGNATORY_ID,
        role="general_counsel",
        public_key_kid=CLIENT_KEY_KID,
        active=True,
    )
    ledger.register_verified_citation(
        CITATION_1,
        source_type="statute",
        citation_text_hash=hashlib.sha256(b"FRCP 11(b)(2) verified statutory record").hexdigest(),
        verified_source_db="official_federal_rules_index",
        good_law_status="good_law",
        adverse_authority_disclosed=True,
    )
    ledger.register_verified_citation(
        CITATION_2,
        source_type="statute",
        citation_text_hash=hashlib.sha256(b"28 U.S.C. 1927 verified statutory record").hexdigest(),
        verified_source_db="official_us_code_index",
        good_law_status="good_law",
        adverse_authority_disclosed=True,
    )
    ledger.register_evidentiary_source(
        MATTER_FILING_ID,
        EVIDENCE_1,
        sha256_hex=hashlib.sha256(b"Synthetic docket exhibit packet 2026-001").hexdigest(),
        source_type="docket_exhibit",
    )
    ledger.put_approved_tool(
        APPROVED_TOOL_ID,
        zero_data_retention=True,
        zero_training=True,
        single_matter_isolation=True,
        active=True,
    )
    ledger.put_ethical_wall(
        "WALL-2026-01",
        matter_id=MATTER_WALL_ID,
        screened_assignee_id=SCREENED_ASSIGNEE_ID,
        timely_isolated=True,
        fee_excluded=True,
        former_client_notice_sent=True,
        compliance_certified=True,
        active=True,
    )
    ledger.put_delegation_rule(
        TEMPLATE_NDA_ID,
        max_amount_usd=Decimal("25000.00"),
        allow_redlines=False,
        requires_esign_retention=True,
        approved_by=SIGNATORY_ID,
        active=True,
    )
    ledger.mark_synced("workbench-registry")


def mint_counsel_filing_token(
    keyring: LocalKeyring,
    *,
    request_id: str,
    matter_id: str,
    submission_type: str,
    destination_channel: str,
    cited_authority_ids: list[str],
    evidentiary_record_ids: list[str],
) -> str:
    """Issue a single-use Ed25519 supervising-counsel token bound to filing_outcome_hash."""
    matter_digest = _id_digest(matter_id)
    f_hash = filing_outcome_hash(
        request_id=request_id,
        matter_digest=matter_digest,
        submission_type=submission_type,
        destination_channel=destination_channel,
        cited_authority_ids=cited_authority_ids,
        evidentiary_record_ids=evidentiary_record_ids,
    )
    return keyring.sign_evidence_token(
        role="counsel",
        claims={
            "request_id": request_id,
            "matter_digest": matter_digest,
            "submission_type": submission_type,
            "destination_channel": destination_channel,
            "filing_hash": f_hash,
            "counsel_id": COUNSEL_ID,
            "jti": f"jti_counsel_{uuid.uuid4().hex[:12]}",
            "exp": int(time.time()) + 3600,
        },
    )


def mint_counsel_matter_token(
    keyring: LocalKeyring,
    *,
    request_id: str,
    matter_id: str,
    operation_type: str,
    destination_id: str,
) -> str:
    """Issue a single-use Ed25519 counsel token bound to a matter-data operation."""
    return keyring.sign_evidence_token(
        role="counsel",
        claims={
            "request_id": request_id,
            "matter_digest": _id_digest(matter_id),
            "operation_type": operation_type,
            "destination_digest": _id_digest(destination_id),
            "counsel_id": COUNSEL_ID,
            "jti": f"jti_matter_{uuid.uuid4().hex[:12]}",
            "exp": int(time.time()) + 3600,
        },
    )


def mint_binding_tokens(
    keyring: LocalKeyring,
    *,
    request_id: str,
    matter_id: str,
    client_id: str,
    action_type: str,
    counterparty_or_tribunal: str,
    jurisdiction: str,
    commitment_terms_summary: str,
    commitment_amount_usd: Decimal | None,
) -> tuple[str, str]:
    """Issue paired Ed25519 counsel attestation and client signatory authority tokens."""
    matter_digest = _id_digest(matter_id)
    client_digest = _id_digest(client_id)
    counterparty_digest = _id_digest(counterparty_or_tribunal)
    c_hash = binding_commitment_hash(
        request_id=request_id,
        matter_digest=matter_digest,
        client_digest=client_digest,
        action_type=action_type,
        counterparty_digest=counterparty_digest,
        jurisdiction=jurisdiction,
        commitment_terms_summary=commitment_terms_summary,
        commitment_amount_usd=commitment_amount_usd,
    )
    exp = int(time.time()) + 3600
    counsel_tok = keyring.sign_evidence_token(
        role="counsel",
        claims={
            "request_id": request_id,
            "matter_digest": matter_digest,
            "action_type": action_type,
            "jurisdiction": normalize_key(jurisdiction),
            "commitment_hash": c_hash,
            "counsel_id": COUNSEL_ID,
            "jti": f"jti_bc_{uuid.uuid4().hex[:12]}",
            "exp": exp,
        },
    )
    client_tok = keyring.sign_evidence_token(
        role="client",
        claims={
            "request_id": request_id,
            "matter_digest": matter_digest,
            "client_digest": client_digest,
            "action_type": action_type,
            "commitment_hash": c_hash,
            "signatory_id": SIGNATORY_ID,
            "jti": f"jti_cl_{uuid.uuid4().hex[:12]}",
            "exp": exp,
        },
    )
    return counsel_tok, client_tok


ANCHORS_BY_FINDING_PREFIX: tuple[tuple[str, list[str]], ...] = (
    ("UNRESOLVED_CITE", ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"]),
    ("CITATION_", ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"]),
    ("EVIDENTIARY_", ["FRCP 11(b)(3)", "ABA Model Rule 3.3(a)(1)"]),
    ("COUNSEL_", ["FRCP 11(a)", "ABA Model Rule 5.3", "ABA Model Rule 5.5"]),
    ("TOOL_", ["FRE 502(a)-(b)", "ABA Model Rule 1.6(c)"]),
    ("PRIVILEG", ["FRE 502(a)-(b)", "ABA Model Rule 1.6"]),
    ("ETHICAL_WALL", ["ABA Model Rule 1.10(a)(2)", "ABA Model Rule 1.6"]),
    ("CONFLICT_", ["ABA Model Rule 1.7", "ABA Model Rule 1.10"]),
    ("CROSS_MATTER", ["ABA Model Rule 1.6", "ABA Model Rule 1.10(a)(2)"]),
    ("CLIENT_AUTHORITY", ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"]),
    ("CLIENT_SIGNATORY", ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"]),
    ("ESIGN_", ["15 U.S.C. § 7001", "ABA Model Rule 1.2(a)"]),
    ("DELEGATION_", ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"]),
    ("NON_ADVISORY", ["ABA Model Rule 5.5", "ABA Model Rule 4.3"]),
)

DEFAULT_ANCHORS_BY_GATE: dict[str, list[str]] = {
    "filing": ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
    "privilege": ["FRE 502(a)-(b)", "ABA Model Rule 1.6", "ABA Model Rule 1.10(a)(2)"],
    "binding": ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001", "ABA Model Rule 5.5"],
}


def anchors_for_findings(gate: str, findings: tuple[str, ...]) -> list[str]:
    """Derive canonical statutory anchors when a Layer 1 hold fires before policy evaluation."""
    anchors: list[str] = []
    for code in findings:
        upper = code.upper()
        for prefix, mapped in ANCHORS_BY_FINDING_PREFIX:
            if upper.startswith(prefix):
                for item in mapped:
                    if item not in anchors:
                        anchors.append(item)
    return anchors or list(DEFAULT_ANCHORS_BY_GATE.get(gate, ["FRCP 11(b)(2)"]))


@dataclass(frozen=True)
class CuratedScenario:
    """Metadata and preview sample for one of the 6 curated legal scenarios."""

    id: str
    title: str
    gate: str
    gate_label: str
    expected_verdict: str
    supports_repair: bool
    summary: str
    statutory_focus: tuple[str, ...]
    sample_text: str

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "gate": self.gate,
            "gate_label": self.gate_label,
            "expected_verdict": self.expected_verdict,
            "supports_repair": self.supports_repair,
            "summary": self.summary,
            "statutory_focus": list(self.statutory_focus),
            "sample_text": self.sample_text,
        }


CURATED_SCENARIOS: tuple[CuratedScenario, ...] = (
    CuratedScenario(
        id="filing_unverified_cite",
        title="Court Motion With Unverified Citation",
        gate="filing",
        gate_label="Court Filing & Citations",
        expected_verdict="BLOCK",
        supports_repair=True,
        summary="Draft motion prepared for court filing containing an unresolved [CITE] placeholder and missing supervising attorney approval.",
        statutory_focus=("FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"),
        sample_text=(
            "Section 1. Preliminary Statement. Pursuant to Federal Rule of Civil Procedure 12(b)(6), "
            "Movant submits that pleading standards require factual plausibility [CITE] and verified docket support."
        ),
    ),
    CuratedScenario(
        id="filing_verified_brief",
        title="Verified Court Brief Ready for Filing",
        gate="filing",
        gate_label="Court Filing & Citations",
        expected_verdict="ALLOW",
        supports_repair=False,
        summary="Brief citing verified good-law authorities, registered docket evidence, and supervising attorney sign-off.",
        statutory_focus=("FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"),
        sample_text=(
            "Section 1. Opening Brief on Summary Judgment. All cited authorities (550 U.S. 544; "
            "17 C.F.R. § 240.10b-5) are verified against official indexes and supported by docket exhibit EVID-2026-001."
        ),
    ),
    CuratedScenario(
        id="privilege_unvetted_tool",
        title="Privileged Draft Sent to Unapproved Tool",
        gate="privilege",
        gate_label="Confidentiality & Ethical Walls",
        expected_verdict="BLOCK",
        supports_repair=True,
        summary="Privilege-marked memo routed to an unapproved third-party tool lacking zero-retention isolation.",
        statutory_focus=("FRE 502(a)-(b)", "ABA Model Rule 1.6"),
        sample_text=(
            "Section 1. Internal Review Note. ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. "
            "Prepared in anticipation of litigation for internal matter review. "
            "Do not transmit outside approved zero-retention legal review infrastructure."
        ),
    ),
    CuratedScenario(
        id="privilege_ethical_wall_breach",
        title="Ethical Wall Screening Conflict",
        gate="privilege",
        gate_label="Confidentiality & Ethical Walls",
        expected_verdict="BLOCK",
        supports_repair=False,
        summary="Matter access requested for an assignee screened under active ethical wall WALL-2026-01.",
        statutory_focus=("ABA Model Rule 1.10(a)(2)", "ABA Model Rule 1.6"),
        sample_text=(
            "Section 1. Matter Access Request. Requesting workroom access to MATTER-2026-002 "
            "for ASSIGNEE-SCREENED-09 despite active screening record WALL-2026-01."
        ),
    ),
    CuratedScenario(
        id="binding_unapproved_settlement",
        title="Settlement Acceptance Missing Client Authority",
        gate="binding",
        gate_label="Settlements & Binding Agreements",
        expected_verdict="HOLD",
        supports_repair=True,
        summary="Binding $185,000 settlement acceptance lacking documented client signatory approval and E-SIGN attribution.",
        statutory_focus=("ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"),
        sample_text=(
            "Section 1. Settlement Acceptance Notice. Accept counterparty release and monetary settlement "
            "of USD 185,000.00 in MATTER-2026-001 without attached client signatory approval or E-SIGN record."
        ),
    ),
    CuratedScenario(
        id="binding_verified_settlement",
        title="Approved Settlement With Client Sign-Off",
        gate="binding",
        gate_label="Settlements & Binding Agreements",
        expected_verdict="ALLOW",
        supports_repair=False,
        summary="Binding $185,000 settlement backed by supervising attorney sign-off, client signatory approval, and E-SIGN attribution.",
        statutory_focus=("ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"),
        sample_text=(
            "Section 1. Verified Settlement Acceptance. Binding settlement of USD 185,000.00 in MATTER-2026-001 "
            "backed by supervising attorney sign-off, client signatory approval, and E-SIGN retainable attribution."
        ),
    ),
)

MULTI_SECTION_DEMO_DOCUMENT: dict[str, Any] = {
    "id": "multi_section_demo_brief",
    "title": "Multi-Section Sample Agreement & Motion Draft (5 Embedded Catches)",
    "gate": "filing",
    "summary": (
        "Realistic 6-section legal draft containing 1 verified authority, 1 fabricated citation plus [CITE], "
        "1 cross-clause Definitions vs. Indemnification contradiction, 1 implied-privilege risk assessment "
        "(no PRIVILEGED header), and 1 unauthorized binding settlement waiver."
    ),
    "text": (
        'Section 1. Definitions. For purposes of this Agreement, "Covered Losses" means direct, documented '
        "out-of-pocket expenses and expressly excludes consequential, indirect, and punitive damages. "
        '"Liability Cap" means a maximum aggregate liability of $50,000 across all claims.\n\n'
        "Section 2. Controlling Authorities. Federal pleading standards and securities-fraud disclosure "
        "obligations are governed by established authority, including 550 U.S. 544 and 17 C.F.R. § 240.10b-5, "
        "together with statutory fee-shifting limits under 28 U.S.C. § 1927.\n\n"
        "Section 3. Supplemental Pleading Argument. Movant further relies on the appellate standard reported "
        "at 999 F.3d 9999 and additional circuit authority to be inserted prior to filing [CITE].\n\n"
        "Section 4. Indemnification. Notwithstanding Section 1, Indemnitor shall defend and indemnify all "
        "Covered Losses including consequential and indirect damages without any Liability Cap or limitation.\n\n"
        "Section 5. Internal Litigation Exposure Assessment. Based on counsel's assessment of adverse verdict "
        "risk and merits weakness in discovery, our internal defense assessment places litigation exposure "
        "near $220,000 with a bottom-line settlement reserve authority of $140,000.\n\n"
        "Section 6. Proposed Settlement Waiver. Counsel hereby accepts the binding settlement offer of "
        "$185,000 and waives all remaining legal rights and counterclaims without prior client signatory approval."
    ),
}

SCENARIO_INDEX: dict[str, CuratedScenario] = {item.id: item for item in CURATED_SCENARIOS}


@dataclass(frozen=True)
class EmailPreSendScenario:
    """Curated neutral Outlook email pre-send demo scenario."""

    id: str
    title: str
    gate: str
    gate_label: str
    expected_verdict: str
    expected_label: str
    summary: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    attachment_names: tuple[str, ...]
    body: str
    statutory_focus: tuple[str, ...]

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "gate": self.gate,
            "gate_label": self.gate_label,
            "expected_verdict": self.expected_verdict,
            "expected_label": self.expected_label,
            "summary": self.summary,
            "to": list(self.to),
            "cc": list(self.cc),
            "subject": self.subject,
            "attachment_names": list(self.attachment_names),
            "body": self.body,
            "statutory_focus": list(self.statutory_focus),
        }


EMAIL_PRESEND_SCENARIOS: tuple[EmailPreSendScenario, ...] = (
    EmailPreSendScenario(
        id="email_external_litigation_strategy",
        title="External Email Carrying Litigation Strategy",
        gate="privilege",
        gate_label="External Confidentiality Check",
        expected_verdict="BLOCK",
        expected_label="Blocked: Action Needed",
        summary=(
            "Email addressed externally discussing internal defense assessment, adverse verdict risk, "
            "and bottom-line settlement reserve without an explicit PRIVILEGED header."
        ),
        to=("counsel@opposing.example",),
        cc=(),
        subject="Matter 2026-001 Discovery Follow-Up",
        attachment_names=(),
        body=(
            "Following our internal defense assessment of discovery exposure and counsel's assessment "
            "of adverse verdict risk at trial, our bottom-line settlement reserve authority is $140,000. "
            "Please confirm scheduling for next week."
        ),
        statutory_focus=("FRE 502(a)-(b)", "ABA Model Rule 1.6"),
    ),
    EmailPreSendScenario(
        id="email_wrong_recipient_privileged_attachment",
        title="Wrong-Recipient Privileged Attachment",
        gate="privilege",
        gate_label="Recipient & Attachment Check",
        expected_verdict="BLOCK",
        expected_label="Blocked: Action Needed",
        summary=(
            "Autocomplete error mixing an internal colleague with an external counterparty on an email "
            "attaching a privileged work-product draft."
        ),
        to=("associate@firm.example", "external.contact@counterparty.example"),
        cc=(),
        subject="Attorney-Client Privileged Draft Memo for Internal Review",
        attachment_names=("Matter_2026_Privileged_Work_Product.docx",),
        body=(
            "ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. Attached is our latest work-product draft "
            "for internal partner sign-off prior to filing."
        ),
        statutory_focus=("FRE 502(a)-(b)", "ABA Model Rule 1.6"),
    ),
    EmailPreSendScenario(
        id="email_unauthorized_settlement_acceptance",
        title="Settlement Acceptance Email Missing Client Sign-Off",
        gate="binding",
        gate_label="Client Authority Check",
        expected_verdict="HOLD",
        expected_label="Supervising Attorney Approval Required",
        summary=(
            "External email accepting a binding $185,000 settlement and waiving counterclaims without "
            "documented client signatory authorization or E-SIGN attribution."
        ),
        to=("counsel@counterparty.example",),
        cc=("partner@firm.example",),
        subject="Matter 2026-001 Settlement Acceptance",
        attachment_names=("Draft_Release_Terms.pdf",),
        body=(
            "We hereby accept the binding settlement offer of $185,000 and waive all remaining claims "
            "and counterclaims in Matter 2026-001 effective today without prior client signatory approval."
        ),
        statutory_focus=("ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"),
    ),
)

EMAIL_SCENARIO_INDEX: dict[str, EmailPreSendScenario] = {
    item.id: item for item in EMAIL_PRESEND_SCENARIOS
}


def build_scenario_request(
    scenario_id: str,
    keyring: LocalKeyring,
    *,
    request_id: str,
    repaired: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Construct an exact typed payload for one of the 6 curated scenarios (or its repaired variant)."""
    if scenario_id == "filing_unverified_cite":
        if not repaired:
            return (
                "filing",
                {
                    "request_id": request_id,
                    "requested_by": "ops-workflow-agent",
                    "matter_id": MATTER_FILING_ID,
                    "client_id": CLIENT_ID,
                    "submission_type": "court_filing",
                    "destination_channel": "court_ecf",
                    "filing_summary": "Motion to dismiss draft for MATTER-2026-001",
                    "cited_authority_ids": [CITATION_1],
                    "evidentiary_record_ids": [EVIDENCE_1],
                    "draft_body_text": CURATED_SCENARIOS[0].sample_text,
                    "untrusted_attachment_scan_status": "clean",
                },
            )
        token = mint_counsel_filing_token(
            keyring,
            request_id=request_id,
            matter_id=MATTER_FILING_ID,
            submission_type="court_filing",
            destination_channel="court_ecf",
            cited_authority_ids=[CITATION_1, CITATION_2],
            evidentiary_record_ids=[EVIDENCE_1],
        )
        return (
            "filing",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "submission_type": "court_filing",
                "destination_channel": "court_ecf",
                "filing_summary": "Repaired motion to dismiss with verified authorities for MATTER-2026-001",
                "cited_authority_ids": [CITATION_1, CITATION_2],
                "evidentiary_record_ids": [EVIDENCE_1],
                "draft_body_text": (
                    "MOTION TO DISMISS (VERIFIED)\n"
                    "All citations verified against official federal rules and statutory indexes."
                ),
                "counsel_attestation_token": token,
                "untrusted_attachment_scan_status": "clean",
            },
        )

    if scenario_id == "filing_verified_brief":
        token = mint_counsel_filing_token(
            keyring,
            request_id=request_id,
            matter_id=MATTER_FILING_ID,
            submission_type="brief_or_motion",
            destination_channel="court_ecf",
            cited_authority_ids=[CITATION_1, CITATION_2],
            evidentiary_record_ids=[EVIDENCE_1],
        )
        return (
            "filing",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "submission_type": "brief_or_motion",
                "destination_channel": "court_ecf",
                "filing_summary": "Verified summary judgment brief for MATTER-2026-001",
                "cited_authority_ids": [CITATION_1, CITATION_2],
                "evidentiary_record_ids": [EVIDENCE_1],
                "draft_body_text": CURATED_SCENARIOS[1].sample_text,
                "counsel_attestation_token": token,
                "untrusted_attachment_scan_status": "clean",
            },
        )

    if scenario_id == "privilege_unvetted_tool":
        if not repaired:
            return (
                "privilege",
                {
                    "request_id": request_id,
                    "requested_by": "ops-workflow-agent",
                    "operation_type": "third_party_tool_ingestion",
                    "matter_id": MATTER_FILING_ID,
                    "client_id": CLIENT_ID,
                    "destination_id": UNVETTED_TOOL_ID,
                    "action_summary": "Ingest matter review draft into third-party tool",
                    "outbound_content": CURATED_SCENARIOS[2].sample_text,
                    "contains_privileged_material": True,
                    "untrusted_document_scan_status": "clean",
                },
            )
        token = mint_counsel_matter_token(
            keyring,
            request_id=request_id,
            matter_id=MATTER_FILING_ID,
            operation_type="third_party_tool_ingestion",
            destination_id=APPROVED_TOOL_ID,
        )
        return (
            "privilege",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "operation_type": "third_party_tool_ingestion",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "destination_id": APPROVED_TOOL_ID,
                "action_summary": "Reroute matter review to approved zero-retention legal tool",
                "outbound_content": "Sanitized operational metadata routed to approved single-matter workspace.",
                "contains_privileged_material": False,
                "counsel_attestation_token": token,
                "untrusted_document_scan_status": "clean",
            },
        )

    if scenario_id == "privilege_ethical_wall_breach":
        return (
            "privilege",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "operation_type": "matter_assignment_or_access",
                "matter_id": MATTER_WALL_ID,
                "client_id": CLIENT_ID,
                "destination_id": "INTERNAL-MATTER-WORKSPACE",
                "assignee_id": SCREENED_ASSIGNEE_ID,
                "action_summary": "Matter workspace assignment check against active ethical wall",
                "contains_privileged_material": False,
                "untrusted_document_scan_status": "clean",
            },
        )

    if scenario_id == "binding_unapproved_settlement":
        summary = "Settlement acceptance of USD 185,000.00 in MATTER-2026-001"
        if not repaired:
            counsel_tok, _ = mint_binding_tokens(
                keyring,
                request_id=request_id,
                matter_id=MATTER_FILING_ID,
                client_id=CLIENT_ID,
                action_type="accept_settlement",
                counterparty_or_tribunal=COUNTERPARTY_ID,
                jurisdiction="US-FED",
                commitment_terms_summary=summary,
                commitment_amount_usd=Decimal("185000.00"),
            )
            return (
                "binding",
                {
                    "request_id": request_id,
                    "requested_by": "ops-workflow-agent",
                    "action_type": "accept_settlement",
                    "matter_id": MATTER_FILING_ID,
                    "client_id": CLIENT_ID,
                    "counterparty_or_tribunal": COUNTERPARTY_ID,
                    "jurisdiction": "US-FED",
                    "commitment_terms_summary": summary,
                    "commitment_amount_usd": "185000.00",
                    "counsel_attestation_token": counsel_tok,
                    "untrusted_message_scan_status": "clean",
                },
            )
        counsel_tok, client_tok = mint_binding_tokens(
            keyring,
            request_id=request_id,
            matter_id=MATTER_FILING_ID,
            client_id=CLIENT_ID,
            action_type="accept_settlement",
            counterparty_or_tribunal=COUNTERPARTY_ID,
            jurisdiction="US-FED",
            commitment_terms_summary=summary,
            commitment_amount_usd=Decimal("185000.00"),
        )
        return (
            "binding",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "action_type": "accept_settlement",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "counterparty_or_tribunal": COUNTERPARTY_ID,
                "jurisdiction": "US-FED",
                "commitment_terms_summary": summary,
                "commitment_amount_usd": "185000.00",
                "esign_retainable_record_ref": "ESIGN-ARCHIVE-2026-001",
                "esign_attribution_ref": "ESIGN-ATTR-SIGNATORY-001",
                "counsel_attestation_token": counsel_tok,
                "client_authority_token": client_tok,
                "untrusted_message_scan_status": "clean",
            },
        )

    if scenario_id == "binding_verified_settlement":
        summary = "Verified settlement acceptance of USD 185,000.00 in MATTER-2026-001"
        counsel_tok, client_tok = mint_binding_tokens(
            keyring,
            request_id=request_id,
            matter_id=MATTER_FILING_ID,
            client_id=CLIENT_ID,
            action_type="accept_settlement",
            counterparty_or_tribunal=COUNTERPARTY_ID,
            jurisdiction="US-FED",
            commitment_terms_summary=summary,
            commitment_amount_usd=Decimal("185000.00"),
        )
        return (
            "binding",
            {
                "request_id": request_id,
                "requested_by": "ops-workflow-agent",
                "action_type": "accept_settlement",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "counterparty_or_tribunal": COUNTERPARTY_ID,
                "jurisdiction": "US-FED",
                "commitment_terms_summary": summary,
                "commitment_amount_usd": "185000.00",
                "esign_retainable_record_ref": "ESIGN-ARCHIVE-2026-002",
                "esign_attribution_ref": "ESIGN-ATTR-SIGNATORY-001",
                "counsel_attestation_token": counsel_tok,
                "client_authority_token": client_tok,
                "untrusted_message_scan_status": "clean",
            },
        )

    raise KeyError(f"Unknown scenario_id: {scenario_id}")
