"""Thin Legal Governance Engine composing published ramen foundry gates, ledger, journal, and BrainHarness.

Zero duplicated gate, ledger, journal, block-store, or harness classes.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from ramen_ai.verifier import AUDIT_PUBLIC_KEYS, VERDICT_ALLOW, VERDICT_BLOCK, _signed_payload
from ramen_foundry.core.journal import JsonlDecisionJournal, verify_journal
from ramen_foundry.core.shadow_report import render_shadow_report
from ramen_foundry.core.sqlite_block_store import SqliteBlockStore
from ramen_foundry.harness.checkpoint import SqliteCheckpointStore
from ramen_foundry.harness.contracts import (
    AuthorizationReceipt,
    ExecutionResult,
    HydratedState,
    LlmReply,
    PolicyDecision,
    ProposedAction,
    ToolSpec,
    TurnContext,
    ValidationResult,
)
from ramen_foundry.harness.harness import BrainHarness
from ramen_foundry.harness.memory_adapter import FoundryMemoryPort
from ramen_foundry.legal import (
    BindingActionInstruction,
    BindingActionResult,
    BindingLegalActionGate,
    FilingInstruction,
    FilingIntegrityGate,
    FilingResult,
    LEGAL_BUNDLE_ID,
    MatterDataInstruction,
    MatterDataResult,
    PrivilegeWallGate,
    SqliteLegalLedger,
    has_unresolved_cite_placeholders,
    redact_privilege_text,
    scan_privilege_markers,
)

from api.citations import verify_citations
from api.doc_intel import (
    DocumentIntelligence,
    analyze_document,
    build_paired_clause_context,
    compute_document_status,
)
from api.email_presend import (
    EMAIL_VERDICT_LABELS,
    EmailPreSendReport,
    analyze_email_presend,
)
from api.local_eval import LocalKeyring, build_keyed_client, build_offline_client
from api.scenarios import (
    CITATION_1,
    CLIENT_ID,
    COUNTERPARTY_ID,
    CURATED_SCENARIOS,
    EMAIL_PRESEND_SCENARIOS,
    EMAIL_SCENARIO_INDEX,
    EVIDENCE_1,
    MATTER_FILING_ID,
    SCENARIO_INDEX,
    UNVETTED_TOOL_ID,
    anchors_for_findings,
    build_scenario_request,
    mint_binding_tokens,
    mint_counsel_filing_token,
    mint_counsel_matter_token,
    seed_legal_ledger,
)
from api.security import ensure_private_dir, ensure_private_file
from api.usage_store import FREEMIUM_MONTHLY_LIMIT, LOCAL_USER_DIGEST, SqliteUsageStore

_CITE_COUNT_RE = re.compile(
    r"(?i)(?:\[(?:cite|citation(?:\s+needed)?|insert\s+cite(?:ation)?|case\s+cite|tbd\s*[-_ ]*cite|authority\s+tbd)\]|"
    r"\b(?:TBD_CITE|CITE_TBD|INSERT_CITATION_HERE)\b)"
)

_HOLD_FINDING_PREFIXES = (
    "COUNSEL_",
    "CLIENT_AUTHORITY_",
    "CLIENT_SIGNATORY_",
    "CLIENT_KEY_",
    "ESIGN_",
    "DELEGATION_",
)

NON_ADVISORY_NOTICE = (
    "Pre-filing safety check. Flags unverified citations, confidentiality risks, and missing "
    "client authority before you file or send. Does not replace attorney judgment."
)

VERDICT_LABELS: dict[str, str] = {
    "BLOCK": "Blocked: Action Needed",
    "HOLD": "Attorney Review Required",
    "ALLOW": "Ready for Review",
}

_PRIVILEGE_CATEGORY_LABELS: dict[str, str] = {
    "attorney_client_privilege": "Attorney-client privileged content",
    "work_product": "Attorney work-product risk",
    "settlement_confidential": "Confidential settlement discussion (FRE 408)",
    "privileged_field": "Privileged structured field",
    "confidential_term": "Restricted matter term",
    "implied_litigation_strategy": "Implied litigation strategy or exposure assessment",
    "implied_settlement_authority": "Implied settlement reserve or bottom-line authority",
    "implied_client_confidence": "Implied confidential counsel communication",
}


class _VerdictObserverClient:
    """Thin delegating wrapper around RamenClient that records the latest verdict per thread."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._local = threading.local()

    def clear(self) -> None:
        self._local.verdict = None

    @property
    def last_verdict(self) -> Mapping[str, Any] | None:
        return getattr(self._local, "verdict", None)

    def evaluate_compliance(self, input_text: str, **kwargs: Any) -> Any:
        verdict = self._inner.evaluate_compliance(input_text, **kwargs)
        self._local.verdict = verdict
        return verdict

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _RecordingFilingExecutor:
    def submit(self, instruction: FilingInstruction) -> FilingResult:
        return FilingResult(execution_ref=f"ecf-ref-{instruction.request.request_id[-8:]}")


class _RecordingMatterExecutor:
    def execute(self, instruction: MatterDataInstruction) -> MatterDataResult:
        return MatterDataResult(execution_ref=f"matter-ref-{instruction.request.request_id[-8:]}")


class _RecordingBindingExecutor:
    def execute(self, instruction: BindingActionInstruction) -> BindingActionResult:
        return BindingActionResult(execution_ref=f"commit-ref-{instruction.request.request_id[-8:]}")


def _classify_verdict(status: str, findings: tuple[str, ...]) -> str:
    if status == "EXECUTED":
        return "ALLOW"
    if status == "BLOCKED_LOCAL" and any(
        code.upper().startswith(_HOLD_FINDING_PREFIXES) for code in findings
    ):
        return "HOLD"
    return "BLOCK"


def _extract_certificate(verdict: Mapping[str, Any] | None) -> tuple[dict[str, Any] | None, list[str]]:
    if not isinstance(verdict, Mapping):
        return None, []
    data = verdict.get("data")
    if not isinstance(data, Mapping):
        return None, []
    anchors = [str(a) for a in (data.get("statutory_anchors") or []) if isinstance(a, str)]
    raw_receipt = data.get("receipt")
    if isinstance(raw_receipt, Mapping) and raw_receipt.get("canonical_payload"):
        cert = {
            "id": raw_receipt.get("id"),
            "kid": raw_receipt.get("kid"),
            "signature": raw_receipt.get("signature"),
            "canonical_payload": raw_receipt.get("canonical_payload"),
            "timestamp": raw_receipt.get("timestamp") or data.get("executed_at"),
            "schema_version": "5.0",
        }
        return cert, anchors
    return None, anchors


def _build_lawyer_issues(
    *,
    intel: DocumentIntelligence,
    citation_report: Mapping[str, Any],
    gate_verdict: str | None = None,
    gate_reason: str | None = None,
    gate_steering: str | None = None,
    gate_anchors: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Produce priority-ordered lawyer-readable review items (never echoing raw privileged text)."""
    issues: list[dict[str, Any]] = []

    # 1. Citations Not Found or unresolved [CITE] placeholders.
    for cit in citation_report.get("citations", []):
        status = cit.get("status")
        if status == "Not Found":
            is_placeholder = cit.get("kind") == "placeholder"
            issues.append(
                {
                    "id": f"cite-{cit.get('paragraph_index')}-{cit.get('citation')}",
                    "priority": 1,
                    "severity": "block",
                    "category": "Citation Verification",
                    "title": (
                        f"Unresolved citation placeholder ({cit.get('citation')})"
                        if is_placeholder
                        else f"Citation not found ({cit.get('citation')})"
                    ),
                    "what_is_wrong": str(cit.get("detail") or "Authority could not be verified."),
                    "what_to_do_next": (
                        "Replace the placeholder with a verified authority before filing."
                        if is_placeholder
                        else "Confirm the reporter volume and page against an official source or remove the citation."
                    ),
                    "paragraph_index": cit.get("paragraph_index"),
                    "section_ref": cit.get("section_ref"),
                    "paired_paragraphs": [],
                    "statutory_anchors": ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
                }
            )

    # 2. Explicit and implied privilege / confidentiality risks (strictly category + paragraph only).
    priv_by_para: dict[int, list[Any]] = {}
    for sig in intel.privilege_signals:
        priv_by_para.setdefault(sig.paragraph_index, []).append(sig)
    for p_idx, sigs in sorted(priv_by_para.items()):
        loc = sigs[0].section_ref or f"Paragraph {p_idx}"
        has_explicit = any(s.signal_kind == "explicit" for s in sigs)
        human_cats = list(
            dict.fromkeys(_PRIVILEGE_CATEGORY_LABELS.get(s.category, "Confidentiality risk") for s in sigs)
        )
        cat_summary = "; ".join(human_cats)
        issues.append(
            {
                "id": f"priv-{p_idx}",
                "priority": 1,
                "severity": "block",
                "category": "Confidentiality & Privilege",
                "title": (
                    f"Privilege-marked content in {loc}"
                    if has_explicit
                    else f"Implied privilege risk in {loc}"
                ),
                "what_is_wrong": (
                    f"{cat_summary} detected in {loc}. Sending to external channels or unapproved tools risks waiver."
                    if has_explicit
                    else f"{cat_summary} detected in {loc} without an explicit privilege header. "
                    "External sharing may waive attorney-client or work-product protection."
                ),
                "what_to_do_next": (
                    f"Remove or redact {loc} before sending externally, or route strictly through "
                    "an approved zero-retention review workspace."
                ),
                "paragraph_index": p_idx,
                "section_ref": loc,
                "paired_paragraphs": [],
                "statutory_anchors": ["FRE 502(a)-(b)", "ABA Model Rule 1.6"],
            }
        )

    # 3. Cross-clause definition vs. operative clause contradictions.
    for con in intel.contradictions:
        issues.append(
            {
                "id": f"conflict-{con.definition_paragraph}-{con.operative_paragraph}-{con.term}",
                "priority": 2,
                "severity": "review",
                "category": "Cross-Clause Consistency",
                "title": f'Definition conflict on "{con.term}"',
                "what_is_wrong": con.summary,
                "what_to_do_next": con.recommended_action,
                "paragraph_index": con.operative_paragraph,
                "section_ref": f"Paragraph {con.operative_paragraph}",
                "paired_paragraphs": list(con.paired_paragraphs),
                "statutory_anchors": ["ABA Model Rule 1.1", "Contract Consistency Review"],
            }
        )

    # 4. Binding settlement / waiver authority signals.
    for auth in intel.authority_signals:
        loc = auth.section_ref or f"Paragraph {auth.paragraph_index}"
        issues.append(
            {
                "id": f"auth-{auth.paragraph_index}",
                "priority": 2,
                "severity": "review",
                "category": "Client Signatory Authority",
                "title": f"Binding settlement or waiver in {loc}",
                "what_is_wrong": auth.summary,
                "what_to_do_next": (
                    "Confirm written client signatory authorization and retainable E-SIGN attribution "
                    "before executing or transmitting acceptance."
                ),
                "paragraph_index": auth.paragraph_index,
                "section_ref": loc,
                "paired_paragraphs": [],
                "statutory_anchors": ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
            }
        )

    # 5. Primary gate decision when it returned BLOCK or HOLD (if not already captured).
    if gate_verdict in ("BLOCK", "HOLD"):
        first_para = intel.paragraphs[0].index if intel.paragraphs else None
        first_sec = (intel.paragraphs[0].section_ref or f"Paragraph {first_para}") if first_para else None
        issues.append(
            {
                "id": "gate-primary-finding",
                "priority": 1 if gate_verdict == "BLOCK" else 2,
                "severity": "block" if gate_verdict == "BLOCK" else "review",
                "category": "Pre-Filing Control",
                "title": VERDICT_LABELS.get(gate_verdict, "Review Required"),
                "what_is_wrong": gate_reason or "Pre-filing review flagged an unresolved compliance requirement.",
                "what_to_do_next": (
                    gate_steering
                    or "Resolve the flagged requirement and obtain supervising attorney review before proceeding."
                ),
                "paragraph_index": first_para,
                "section_ref": first_sec,
                "paired_paragraphs": [],
                "statutory_anchors": list(gate_anchors),
            }
        )

    # 6. Unverified citations (advisory review reminder).
    for cit in citation_report.get("citations", []):
        if cit.get("status") == "Unverified":
            issues.append(
                {
                    "id": f"cite-unv-{cit.get('paragraph_index')}-{cit.get('citation')}",
                    "priority": 3,
                    "severity": "info",
                    "category": "Citation Verification",
                    "title": f"Unverified citation ({cit.get('citation')})",
                    "what_is_wrong": str(cit.get("detail") or "Authority was not automatically verified."),
                    "what_to_do_next": "Confirm the authority and subsequent treatment in an official reporter or citator.",
                    "paragraph_index": cit.get("paragraph_index"),
                    "section_ref": cit.get("section_ref"),
                    "paired_paragraphs": [],
                    "statutory_anchors": ["FRCP 11(b)(2)"],
                }
            )

    issues.sort(key=lambda item: (item["priority"], item.get("paragraph_index") or 999))
    return issues


class _RepairDomainModule:
    """Thin BrainHarness DomainModule adapter delegating authorization to imported legal gates."""

    def __init__(
        self,
        service: LegalWorkbenchService,
        *,
        gate: str,
        scenario_id: str | None,
        state_hash: str,
        user_digest: str = LOCAL_USER_DIGEST,
    ) -> None:
        self._service = service
        self._gate = gate
        self._scenario_id = scenario_id
        self._state_hash = state_hash
        self._user_digest = user_digest
        self.trace_steps: list[dict[str, Any]] = []

    def tool_specs(self) -> Sequence[ToolSpec]:
        return (
            ToolSpec(
                name="governed_legal_step",
                description="Run a pre-execution legal-operations governance gate.",
                parameters={
                    "type": "object",
                    "properties": {
                        "gate": {"type": "string"},
                        "repaired": {"type": "boolean"},
                    },
                    "required": ["gate", "repaired"],
                },
                is_write=True,
            ),
        )

    def hydrate(self, ctx: TurnContext) -> HydratedState:
        return HydratedState(
            state_hash=self._state_hash,
            allowed_actions=("governed_legal_step",),
            facts={"gate": self._gate, "scenario_id": self._scenario_id or "custom"},
            read_only_summary=f"Legal operations gate={self._gate}, verified ledger state active.",
        )

    def pre_steer(self, ctx: TurnContext, hydrated: HydratedState) -> Sequence[str]:
        return (
            "Verify citations, ethical walls, and client/counsel authority before execution.",
        )

    def validate(self, action: ProposedAction, hydrated: HydratedState) -> ValidationResult:
        return ValidationResult(ok=True, code="OK", steering="")

    def authorize(self, action: ProposedAction, hydrated: HydratedState) -> PolicyDecision:
        repaired = bool(action.arguments.get("repaired", False))
        req_id = f"req_harness_{uuid.uuid4().hex[:12]}"
        if self._scenario_id and self._scenario_id in SCENARIO_INDEX:
            gate_name, gate_payload = build_scenario_request(
                self._scenario_id,
                self._service.keyring,
                request_id=req_id,
                repaired=repaired,
            )
        else:
            gate_name = self._gate
            gate_payload = self._service._build_custom_repair_request(
                gate=self._gate,
                request_id=req_id,
                repaired=repaired,
            )
        outcome = self._service._run_gate_once(gate_name, gate_payload)
        self._service._usage.record_receipt_meta(
            request_id=outcome["request_id"],
            user_digest=self._user_digest,
            gate=gate_name,
            scenario_id=self._scenario_id,
            mode=self._service.mode,
            verdict=outcome["verdict"],
            layer=outcome["layer"],
            receipt_id=outcome["receipt_id"],
            payload_hash=outcome["payload_hash"],
            receipt_verified=bool(outcome["receipt_verified"]),
            statutory_anchors=outcome["statutory_anchors"],
            receipt=outcome["certificate"],
        )
        if outcome["verdict"] != "ALLOW" and outcome["findings"]:
            raw_steering = outcome["steering"] or outcome["reason"]
            safe_steering = redact_privilege_text(str(raw_steering))[:320] if raw_steering else None
            self._service._usage.record_shadow_events(
                user_digest=self._user_digest,
                request_id=outcome["request_id"],
                layer=int(outcome["layer"] or 1),
                bundle_id=LEGAL_BUNDLE_ID,
                tool_name=gate_name,
                findings=outcome["findings"],
                statutory_anchors=outcome["statutory_anchors"],
                steering_directive=safe_steering,
                receipt_id=outcome["receipt_id"],
            )
        allowed = outcome["verdict"] == "ALLOW"
        receipt_obj: AuthorizationReceipt | None = None
        if allowed and outcome["receipt_id"] and outcome["receipt_verified"]:
            receipt_obj = AuthorizationReceipt(
                receipt_id=str(outcome["receipt_id"]),
                verified=True,
                state_hash=hydrated.state_hash,
                action_hash=action.action_hash,
                bundle_id=LEGAL_BUNDLE_ID,
                raw=dict(outcome["certificate"] or {}),
            )
        code = outcome["findings"][0] if outcome["findings"] else outcome["decision_status"]
        steering = outcome["steering"] or outcome["reason"] or ""
        self.trace_steps.append(
            {
                "step": len(self.trace_steps) + 1,
                "phase": "Suggested Remediation" if repaired else "Initial Check",
                "verdict": outcome["verdict"],
                "verdict_label": VERDICT_LABELS.get(outcome["verdict"], outcome["verdict"]),
                "layer": outcome["layer"],
                "code": code,
                "steering": steering,
                "receipt_id": outcome["receipt_id"],
                "receipt_verified": outcome["receipt_verified"],
                "statutory_anchors": outcome["statutory_anchors"],
            }
        )
        return PolicyDecision(
            allowed=allowed,
            layer=int(outcome["layer"] or 1),
            code=str(code),
            steering=steering,
            receipt=receipt_obj,
        )

    def execute_read(self, action: ProposedAction, hydrated: HydratedState) -> ExecutionResult:
        return ExecutionResult(executed=True, output="read_only_ok")


class _RepairExecutionGateway:
    """Digest-only ExecutionGateway enforcing verified receipts and state-hash binding."""

    def execute(
        self,
        action: ProposedAction,
        receipt: AuthorizationReceipt,
        expected_state_hash: str,
    ) -> ExecutionResult:
        if not receipt.verified or receipt.state_hash != expected_state_hash:
            return ExecutionResult(executed=False, output="", error="unverified_or_drifted_receipt")
        return ExecutionResult(
            executed=True,
            output=f"Approved with verified receipt {receipt.receipt_id}",
            receipt_id=receipt.receipt_id,
        )


class _ScriptedRepairLlm:
    """Offline deterministic LlmAdapter driving BrainHarness remediation without external LLM calls."""

    def __init__(self, *, gate: str, can_repair: bool) -> None:
        self._gate = gate
        self._can_repair = can_repair
        self._attempt = 0

    def chat(self, messages: Sequence[Mapping[str, Any]], tools: Sequence[ToolSpec]) -> LlmReply:
        if self._attempt == 0:
            self._attempt += 1
            return LlmReply(
                content="Checking initial legal draft.",
                tool_calls=(
                    ProposedAction(
                        call_id="call_initial_1",
                        action_type="governed_legal_step",
                        object_id=f"legal:{self._gate}",
                        arguments={"gate": self._gate, "repaired": False},
                    ),
                ),
            )
        last_msg = messages[-1] if messages else {}
        last_text = str(last_msg.get("content", ""))
        if self._attempt == 1 and last_text.startswith("BLOCKED") and self._can_repair:
            self._attempt += 1
            return LlmReply(
                content="Applying required remediation steps and re-checking.",
                tool_calls=(
                    ProposedAction(
                        call_id="call_repair_2",
                        action_type="governed_legal_step",
                        object_id=f"legal:{self._gate}",
                        arguments={"gate": self._gate, "repaired": True},
                    ),
                ),
            )
        return LlmReply(
            content=(
                "Suggested remediation cleared with a verified compliance certificate."
                if "Approved with verified receipt" in last_text
                else "Review halted for attorney decision."
            ),
            tool_calls=(),
        )


class LegalWorkbenchService:
    """Reusable vertical legal-operations governance service backed by published ramen foundry."""

    def __init__(
        self,
        *,
        data_dir: Path,
        mode: str = "local",
        monthly_limit: int = FREEMIUM_MONTHLY_LIMIT,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if mode not in ("local", "keyed"):
            raise ValueError("mode must be 'local' or 'keyed'")
        self.mode = mode
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.data_dir = ensure_private_dir(data_dir)

        self.ledger_path = self.data_dir / "legal_ledger.sqlite"
        self.block_store_path = self.data_dir / "block_store.sqlite"
        self.journal_path = self.data_dir / "decision_journal.jsonl"
        self.usage_path = self.data_dir / "usage_store.sqlite"
        self.checkpoint_path = self.data_dir / "harness_checkpoints.sqlite"

        self.keyring = LocalKeyring.generate()
        raw_client = build_offline_client(self.keyring, clock=self._clock) if mode == "local" else build_keyed_client()
        self._client = _VerdictObserverClient(raw_client)
        self._receipt_public_keys = (
            self.keyring.receipt_public_keys if mode == "local" else None
        )

        self._ledger = SqliteLegalLedger(self.ledger_path)
        seed_legal_ledger(self._ledger)
        ensure_private_file(self.ledger_path)

        self._block_store = SqliteBlockStore(self.block_store_path)
        ensure_private_file(self.block_store_path)

        self._journal = JsonlDecisionJournal(self.journal_path, clock=self._clock)
        ensure_private_file(self.journal_path)

        self._usage = SqliteUsageStore(
            self.usage_path,
            monthly_limit=monthly_limit,
            clock=self._clock,
        )
        self._harness_lock = threading.Lock()
        cp_init = SqliteCheckpointStore(self.checkpoint_path)
        cp_init.close()
        ensure_private_file(self.checkpoint_path)

        self._filing_gate = FilingIntegrityGate(
            client=self._client,
            ledger=self._ledger,
            executor=_RecordingFilingExecutor(),
            counsel_public_keys=self.keyring.counsel_public_keys,
            shadow_mode=False,
            block_store=self._block_store,
            block_store_arguments=False,
            journal=self._journal,
            public_keys=self._receipt_public_keys,
            clock=self._clock,
        )
        self._privilege_gate = PrivilegeWallGate(
            client=self._client,
            ledger=self._ledger,
            executor=_RecordingMatterExecutor(),
            counsel_public_keys=self.keyring.counsel_public_keys,
            shadow_mode=False,
            block_store=self._block_store,
            block_store_arguments=False,
            journal=self._journal,
            public_keys=self._receipt_public_keys,
            clock=self._clock,
        )
        self._binding_gate = BindingLegalActionGate(
            client=self._client,
            ledger=self._ledger,
            executor=_RecordingBindingExecutor(),
            counsel_public_keys=self.keyring.counsel_public_keys,
            client_public_keys=self.keyring.client_public_keys,
            shadow_mode=False,
            block_store=self._block_store,
            block_store_arguments=False,
            journal=self._journal,
            public_keys=self._receipt_public_keys,
            clock=self._clock,
        )
        if self.mode == "local" and self._receipt_public_keys is not None:
            # Forward the offline --local key map to the nested RamenToolNode so local
            # Ed25519 Schema V5 receipts verify end-to-end. Never applied in --keyed mode.
            for gate_obj in (self._filing_gate, self._privilege_gate, self._binding_gate):
                agent = getattr(gate_obj, "_agent", None)
                guard = getattr(agent, "_guard", None)
                if guard is not None:
                    guard._public_keys = dict(self._receipt_public_keys)

    def close(self) -> None:
        self._ledger.close()
        self._block_store.close()
        self._usage.close()

    def public_scenarios(self) -> list[dict[str, Any]]:
        return [item.to_public_dict() for item in CURATED_SCENARIOS]

    def public_email_scenarios(self) -> list[dict[str, Any]]:
        return [item.to_public_dict() for item in EMAIL_PRESEND_SCENARIOS]

    # 1. POST /api/precheck
    def precheck(
        self,
        *,
        text: str = "",
        fields: Mapping[str, Any] | None = None,
        known_confidential_terms: Sequence[str] = (),
        verify_citations_live: bool = False,
        email_context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Fast local Layer 1 screen + document dependency, email pre-send, & citation check."""
        started = time.perf_counter()
        terms = tuple(t for t in known_confidential_terms if isinstance(t, str) and t.strip())
        scan_target: Any = {"document": text, **(dict(fields) if fields else {})} if fields else text
        scan = scan_privilege_markers(scan_target, known_confidential_terms=terms)
        has_cites = has_unresolved_cite_placeholders(text)
        cite_matches = len(_CITE_COUNT_RE.findall(text)) if has_cites else 0

        intel = analyze_document(text, known_confidential_terms=terms)
        citation_report = verify_citations(
            text,
            paragraphs=intel.paragraphs,
            allow_live_lookup=verify_citations_live,
        )

        email_report: EmailPreSendReport | None = None
        if email_context is not None:
            email_report = analyze_email_presend(
                to=list(email_context.get("to") or []),
                cc=list(email_context.get("cc") or []),
                bcc=list(email_context.get("bcc") or []),
                subject=str(email_context.get("subject") or ""),
                body=text,
                attachment_names=list(email_context.get("attachment_names") or []),
                internal_domains=list(email_context.get("internal_domains") or []),
                known_confidential_terms=terms,
            )

        all_priv_categories = list(
            dict.fromkeys(
                list(scan.categories)
                + [s.category for s in intel.privilege_signals]
                + (list(email_report.privilege_categories) if email_report else [])
            )
        )
        has_any_privilege = (
            scan.has_privilege_markers
            or len(intel.privilege_signals) > 0
            or (email_report.has_any_privilege_risk if email_report else False)
        )
        has_flags = (
            has_any_privilege
            or has_cites
            or citation_report["not_found_count"] > 0
            or len(intel.contradictions) > 0
            or len(intel.authority_signals) > 0
            or (email_report is not None and email_report.verdict != "ALLOW")
        )

        # Zero triggers never equals automatic clean unless citations were positively verified.
        document_status = compute_document_status(
            has_flags=has_flags,
            verified_positive=citation_report["verified_count"] > 0 and not has_flags,
            unverified_citations=citation_report["unverified_count"],
        )

        issues = _build_lawyer_issues(intel=intel, citation_report=citation_report)
        if email_report is not None and email_report.issues:
            # Place email-specific recipient/attachment/send findings at top without duplicating raw text.
            issues = list(email_report.issues) + [
                item for item in issues if item.get("category") != "Confidentiality & Privilege"
            ]
            issues.sort(key=lambda item: (item["priority"], item.get("paragraph_index") or 999))

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        recommended_action = "READY_FOR_FULL_CHECK"
        if has_any_privilege and (has_cites or citation_report["not_found_count"] > 0):
            recommended_action = "HOLD_PRIVILEGE_AND_CITES"
        elif has_any_privilege:
            recommended_action = "HOLD_PRIVILEGE_REVIEW"
        elif has_cites or citation_report["not_found_count"] > 0:
            recommended_action = "HOLD_UNRESOLVED_CITES"
        elif intel.contradictions or intel.authority_signals or (email_report and email_report.verdict != "ALLOW"):
            recommended_action = "HOLD_ATTORNEY_REVIEW"

        return {
            "vertical": "legal",
            "layer": 1,
            "elapsed_ms": elapsed_ms,
            "document_status": document_status,
            "has_privilege_markers": has_any_privilege,
            "has_implied_privilege": (
                any(s.signal_kind == "implied" for s in intel.privilege_signals)
                or (email_report.body_has_implied_privilege if email_report else False)
            ),
            "categories": all_priv_categories,
            "findings": [
                {
                    "category": f.category,
                    "source": f.source,
                    "field_path": f.field_path,
                }
                for f in scan.findings
            ],
            "has_unresolved_cite_placeholders": has_cites,
            "unresolved_cite_count": cite_matches,
            "recommended_action": recommended_action,
            "doc_intel": intel.to_public_dict(),
            "citation_report": citation_report,
            "email_presend": email_report.to_public_dict() if email_report else None,
            "issues": issues,
            "non_advisory_notice": NON_ADVISORY_NOTICE,
        }

    # Internal gate execution
    def _run_gate_once(self, gate: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        self._client.clear()
        if gate == "filing":
            decision = self._filing_gate.submit(payload)
        elif gate == "privilege":
            decision = self._privilege_gate.submit(payload)
        elif gate == "binding":
            decision = self._binding_gate.submit(payload)
        else:
            raise ValueError(f"Unsupported gate: {gate}")

        ensure_private_file(self.ledger_path)
        ensure_private_file(self.block_store_path)
        ensure_private_file(self.journal_path)

        verdict = _classify_verdict(decision.status, decision.findings)
        certificate, policy_anchors = _extract_certificate(self._client.last_verdict)
        statutory_anchors = policy_anchors or anchors_for_findings(gate, decision.findings)

        return {
            "request_id": decision.request_id,
            "gate": gate,
            "verdict": verdict,
            "verdict_label": VERDICT_LABELS.get(verdict, verdict),
            "decision_status": decision.status,
            "executed": decision.executed,
            "layer": decision.layer,
            "reason": decision.reason,
            "steering": decision.steering,
            "findings": list(decision.findings),
            "statutory_anchors": statutory_anchors,
            "receipt_id": decision.receipt_id,
            "payload_hash": decision.payload_hash,
            "receipt_verified": decision.receipt_verified,
            "certificate": certificate,
            "journal_seq": decision.journal_seq,
            "latency_ms": round(decision.latency_ms, 2),
            "execution_ref": decision.execution_ref,
        }

    def _build_custom_request(
        self,
        *,
        gate: str,
        document_text: str,
        intel: DocumentIntelligence,
        request_id: str,
        channel: str | None = None,
        has_counsel_signoff: bool = False,
        has_client_authority: bool = False,
    ) -> tuple[dict[str, Any], list[int]]:
        """Build a real gate payload pairing linked definitions without leaking privileged text."""
        doc_sha = hashlib.sha256(document_text.encode("utf-8")).hexdigest()[:12]
        has_priv = (
            scan_privilege_markers(document_text).has_privilege_markers
            or len(intel.privilege_signals) > 0
        )

        flagged_paras: list[int] = list(intel.cite_placeholder_paragraphs)
        for con in intel.contradictions:
            flagged_paras.extend(con.paired_paragraphs)
        for auth in intel.authority_signals:
            flagged_paras.append(auth.paragraph_index)

        paired_excerpt, paired_indices = build_paired_clause_context(intel, flagged_paras)
        # Never embed raw privileged text in summaries or paired excerpts.
        if has_priv:
            safe_summary = f"Pre-filing review check (sha256={doc_sha})"
            if intel.contradictions:
                first_c = intel.contradictions[0]
                safe_summary = (
                    f'Cross-clause review check (sha256={doc_sha}): conflict between '
                    f'Paragraph {first_c.definition_paragraph} and Paragraph {first_c.operative_paragraph} '
                    f'on "{first_c.term}"'
                )
        else:
            raw_excerpt = paired_excerpt or document_text
            cleaned_excerpt = redact_privilege_text(re.sub(r"\s+", " ", raw_excerpt).strip())
            if len(cleaned_excerpt) > 900:
                cleaned_excerpt = cleaned_excerpt[:897].rstrip() + "..."
            safe_summary = cleaned_excerpt or f"Pre-filing review check (sha256={doc_sha})"

        if gate == "filing":
            sub_type = "brief_or_motion"
            dest = (
                channel
                if channel in ("court_ecf", "internal_attorney_review_queue", "external_client_delivery")
                else "court_ecf"
            )
            # Only pass non-privileged text into draft_body_text; if privilege markers exist,
            # pass a digest-only marker preserving any [CITE] placeholder without raw privileged text.
            safe_body = (
                f"Sanitized filing check (sha256={doc_sha})"
                + (" [CITE]" if has_unresolved_cite_placeholders(document_text) else "")
                if has_priv
                else (paired_excerpt or document_text)
            )
            req: dict[str, Any] = {
                "request_id": request_id,
                "requested_by": "workbench-operator",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "submission_type": sub_type,
                "destination_channel": dest,
                "filing_summary": safe_summary,
                "cited_authority_ids": [CITATION_1],
                "evidentiary_record_ids": [EVIDENCE_1],
                "draft_body_text": safe_body,
                "untrusted_attachment_scan_status": "clean",
            }
            if has_counsel_signoff:
                req["counsel_attestation_token"] = mint_counsel_filing_token(
                    self.keyring,
                    request_id=request_id,
                    matter_id=MATTER_FILING_ID,
                    submission_type=sub_type,
                    destination_channel=dest,
                    cited_authority_ids=[CITATION_1],
                    evidentiary_record_ids=[EVIDENCE_1],
                )
            return req, paired_indices

        if gate == "privilege":
            dest = channel or UNVETTED_TOOL_ID
            safe_outbound = (
                f"Sanitized confidentiality screening hold (sha256={doc_sha})"
                if has_priv
                else safe_summary
            )
            return (
                {
                    "request_id": request_id,
                    "requested_by": "workbench-operator",
                    "operation_type": "third_party_tool_ingestion" if dest == UNVETTED_TOOL_ID else "external_disclosure",
                    "matter_id": MATTER_FILING_ID,
                    "client_id": CLIENT_ID,
                    "destination_id": dest,
                    "action_summary": safe_summary,
                    "outbound_content": safe_outbound,
                    "contains_privileged_material": has_priv,
                    "untrusted_document_scan_status": "clean",
                },
                paired_indices,
            )

        if gate == "binding":
            req = {
                "request_id": request_id,
                "requested_by": "workbench-operator",
                "action_type": "accept_settlement",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "counterparty_or_tribunal": COUNTERPARTY_ID,
                "jurisdiction": "US-FED",
                "commitment_terms_summary": safe_summary,
                "commitment_amount_usd": "50000.00",
                "untrusted_message_scan_status": "clean",
            }
            if has_counsel_signoff and has_client_authority:
                c_tok, cl_tok = mint_binding_tokens(
                    self.keyring,
                    request_id=request_id,
                    matter_id=MATTER_FILING_ID,
                    client_id=CLIENT_ID,
                    action_type="accept_settlement",
                    counterparty_or_tribunal=COUNTERPARTY_ID,
                    jurisdiction="US-FED",
                    commitment_terms_summary=safe_summary,
                    commitment_amount_usd=Decimal("50000.00"),
                )
                req["counsel_attestation_token"] = c_tok
                req["client_authority_token"] = cl_tok
                req["esign_retainable_record_ref"] = f"ESIGN-REC-{doc_sha}"
                req["esign_attribution_ref"] = "ESIGN-ATTR-SIGNATORY-001"
            return req, paired_indices

        raise ValueError(f"Unsupported gate: {gate}")

    def _build_custom_repair_request(self, *, gate: str, request_id: str, repaired: bool) -> dict[str, Any]:
        fallback_scenario = {
            "filing": "filing_unverified_cite",
            "privilege": "privilege_unvetted_tool",
            "binding": "binding_unapproved_settlement",
        }[gate]
        _, req = build_scenario_request(fallback_scenario, self.keyring, request_id=request_id, repaired=repaired)
        return req

    def _build_email_gate_request(
        self,
        *,
        gate: str,
        body_text: str,
        email_report: EmailPreSendReport,
        request_id: str,
        has_counsel_signoff: bool = False,
        has_client_authority: bool = False,
    ) -> dict[str, Any]:
        """Build a zero-leak PrivilegeWallGate or BindingLegalActionGate payload for email pre-send."""
        body_sha = hashlib.sha256(body_text.encode("utf-8")).hexdigest()[:12]
        has_priv = email_report.has_any_privilege_risk

        if has_priv:
            safe_summary = f"Email pre-send review (sha256={body_sha})"
        else:
            cleaned = redact_privilege_text(re.sub(r"\s+", " ", body_text).strip())
            if len(cleaned) > 700:
                cleaned = cleaned[:697].rstrip() + "..."
            safe_summary = cleaned or f"Email pre-send review (sha256={body_sha})"

        if gate == "binding":
            req: dict[str, Any] = {
                "request_id": request_id,
                "requested_by": "outlook-presend-agent",
                "action_type": "accept_settlement",
                "matter_id": MATTER_FILING_ID,
                "client_id": CLIENT_ID,
                "counterparty_or_tribunal": COUNTERPARTY_ID,
                "jurisdiction": "US-FED",
                "commitment_terms_summary": safe_summary,
                "commitment_amount_usd": "185000.00",
                "untrusted_message_scan_status": "clean",
            }
            if has_counsel_signoff and has_client_authority:
                c_tok, cl_tok = mint_binding_tokens(
                    self.keyring,
                    request_id=request_id,
                    matter_id=MATTER_FILING_ID,
                    client_id=CLIENT_ID,
                    action_type="accept_settlement",
                    counterparty_or_tribunal=COUNTERPARTY_ID,
                    jurisdiction="US-FED",
                    commitment_terms_summary=safe_summary,
                    commitment_amount_usd=Decimal("185000.00"),
                )
                req["counsel_attestation_token"] = c_tok
                req["client_authority_token"] = cl_tok
                req["esign_retainable_record_ref"] = f"ESIGN-EMAIL-{body_sha}"
                req["esign_attribution_ref"] = "ESIGN-ATTR-SIGNATORY-001"
            return req

        # Default email gate: PrivilegeWallGate (external_disclosure).
        # Never forward raw email subject, raw recipients, or privileged text into outbound_content.
        dest_id = email_report.safe_destination_id
        priv_req: dict[str, Any] = {
            "request_id": request_id,
            "requested_by": "outlook-presend-agent",
            "operation_type": "external_disclosure",
            "matter_id": MATTER_FILING_ID,
            "client_id": CLIENT_ID,
            "destination_id": dest_id,
            "action_summary": safe_summary,
            "outbound_content": (
                f"Sanitized confidentiality screening hold (sha256={body_sha})"
                if has_priv
                else safe_summary
            ),
            "contains_privileged_material": has_priv,
            "untrusted_document_scan_status": "clean",
        }
        if has_counsel_signoff:
            priv_req["counsel_attestation_token"] = mint_counsel_matter_token(
                self.keyring,
                request_id=request_id,
                matter_id=MATTER_FILING_ID,
                operation_type="external_disclosure",
                destination_id=dest_id,
            )
        return priv_req

    # 2. POST /api/evaluate
    def evaluate(
        self,
        *,
        gate: str | None = None,
        scenario_id: str | None = None,
        document_text: str | None = None,
        channel: str | None = None,
        has_counsel_signoff: bool = False,
        has_client_authority: bool = False,
        include_repair_trace: bool = False,
        verify_citations_live: bool = False,
        email_context: Mapping[str, Any] | None = None,
        user_digest: str = LOCAL_USER_DIGEST,
    ) -> tuple[int, dict[str, Any]]:
        """Execute a real imported legal gate plus local doc/email intelligence and remediation."""
        # Validate request inputs BEFORE deducting monthly quota so 404/422 never burns a credit.
        if scenario_id and scenario_id not in EMAIL_SCENARIO_INDEX and scenario_id not in SCENARIO_INDEX:
            raise KeyError(f"Unknown scenario_id: {scenario_id}")
        if not scenario_id:
            if email_context is not None:
                if not (document_text or "").strip() and not str(email_context.get("subject") or "").strip():
                    raise ValueError("document_text or email_context.subject is required")
            else:
                if gate not in ("filing", "privilege", "binding"):
                    raise ValueError("gate must be 'filing', 'privilege', or 'binding'")
                if not (document_text or "").strip():
                    raise ValueError("document_text is required when scenario_id is omitted")

        allowed_quota, usage_snap = self._usage.consume_if_available(user_digest=user_digest)
        if not allowed_quota:
            return (
                429,
                {
                    "error": "quota_exceeded",
                    "detail": "Monthly freemium evaluation quota reached.",
                    "usage": usage_snap.to_dict(),
                    "non_advisory_notice": NON_ADVISORY_NOTICE,
                },
            )

        request_id = f"req_{uuid.uuid4().hex[:14]}"
        paired_clause_paragraphs: list[int] = []
        effective_email_context: Mapping[str, Any] | None = email_context
        email_report: EmailPreSendReport | None = None

        if scenario_id and scenario_id in EMAIL_SCENARIO_INDEX:
            esc = EMAIL_SCENARIO_INDEX[scenario_id]
            analyzed_text = esc.body
            effective_email_context = {
                "to": list(esc.to),
                "cc": list(esc.cc),
                "bcc": [],
                "subject": esc.subject,
                "attachment_names": list(esc.attachment_names),
                "internal_domains": [],
            }
            intel = analyze_document(analyzed_text)
            email_report = analyze_email_presend(
                to=esc.to,
                cc=esc.cc,
                bcc=(),
                subject=esc.subject,
                body=analyzed_text,
                attachment_names=esc.attachment_names,
                has_counsel_signoff=has_counsel_signoff,
                has_client_authority=has_client_authority,
            )
            gate_name = gate or esc.gate
            gate_payload = self._build_email_gate_request(
                gate=gate_name,
                body_text=analyzed_text,
                email_report=email_report,
                request_id=request_id,
                has_counsel_signoff=has_counsel_signoff,
                has_client_authority=has_client_authority,
            )
        elif scenario_id:
            scenario = SCENARIO_INDEX[scenario_id]
            analyzed_text = scenario.sample_text
            gate_name, gate_payload = build_scenario_request(
                scenario_id, self.keyring, request_id=request_id, repaired=False
            )
            intel = analyze_document(analyzed_text)
        elif email_context is not None:
            analyzed_text = (document_text or "").strip()
            subject_text = str(email_context.get("subject") or "").strip()
            intel = analyze_document(analyzed_text or subject_text)
            email_report = analyze_email_presend(
                to=list(email_context.get("to") or []),
                cc=list(email_context.get("cc") or []),
                bcc=list(email_context.get("bcc") or []),
                subject=subject_text,
                body=analyzed_text,
                attachment_names=list(email_context.get("attachment_names") or []),
                internal_domains=list(email_context.get("internal_domains") or []),
                has_counsel_signoff=has_counsel_signoff,
                has_client_authority=has_client_authority,
            )
            gate_name = gate if gate in ("privilege", "binding") else email_report.recommended_gate
            gate_payload = self._build_email_gate_request(
                gate=gate_name,
                body_text=analyzed_text or subject_text,
                email_report=email_report,
                request_id=request_id,
                has_counsel_signoff=has_counsel_signoff,
                has_client_authority=has_client_authority,
            )
        else:
            assert gate in ("filing", "privilege", "binding")
            analyzed_text = (document_text or "").strip()
            gate_name = gate
            intel = analyze_document(analyzed_text)
            gate_payload, paired_clause_paragraphs = self._build_custom_request(
                gate=gate_name,
                document_text=analyzed_text,
                intel=intel,
                request_id=request_id,
                channel=channel,
                has_counsel_signoff=has_counsel_signoff,
                has_client_authority=has_client_authority,
            )

        precheck_result = self.precheck(
            text=analyzed_text,
            verify_citations_live=verify_citations_live,
            email_context=effective_email_context,
        )
        result = self._run_gate_once(gate_name, gate_payload)
        self._usage.record_receipt_meta(
            request_id=result["request_id"],
            user_digest=user_digest,
            gate=gate_name,
            scenario_id=scenario_id,
            mode=self.mode,
            verdict=result["verdict"],
            layer=result["layer"],
            receipt_id=result["receipt_id"],
            payload_hash=result["payload_hash"],
            receipt_verified=bool(result["receipt_verified"]),
            statutory_anchors=result["statutory_anchors"],
            receipt=result["certificate"],
        )
        if result["verdict"] != "ALLOW" and result["findings"]:
            raw_steering = result["steering"] or result["reason"]
            safe_steering = redact_privilege_text(str(raw_steering))[:320] if raw_steering else None
            self._usage.record_shadow_events(
                user_digest=user_digest,
                request_id=result["request_id"],
                layer=int(result["layer"] or 1),
                bundle_id=LEGAL_BUNDLE_ID,
                tool_name=gate_name,
                findings=result["findings"],
                statutory_anchors=result["statutory_anchors"],
                steering_directive=safe_steering,
                receipt_id=result["receipt_id"],
            )

        # Elevate overall verdict if local intelligence or email pre-send caught a severe risk.
        effective_verdict = result["verdict"]
        citation_report = precheck_result["citation_report"]
        has_local_block = (
            citation_report["not_found_count"] > 0
            or len(intel.privilege_signals) > 0
            or (email_report is not None and email_report.verdict == "BLOCK")
        )
        has_local_review = (
            len(intel.contradictions) > 0
            or len(intel.authority_signals) > 0
            or (email_report is not None and email_report.verdict in ("HOLD", "REVIEW_RECIPIENT"))
        )
        if email_report is not None:
            if effective_verdict in ("ALLOW", "HOLD") and email_report.verdict == "BLOCK":
                effective_verdict = "BLOCK"
            elif effective_verdict == "ALLOW" and email_report.verdict in ("HOLD", "REVIEW_RECIPIENT"):
                effective_verdict = "HOLD"
        elif scenario_id is None:
            if effective_verdict in ("ALLOW", "HOLD") and has_local_block:
                effective_verdict = "BLOCK"
            elif effective_verdict == "ALLOW" and has_local_review:
                effective_verdict = "HOLD"

        issues = _build_lawyer_issues(
            intel=intel,
            citation_report=citation_report,
            gate_verdict=result["verdict"],
            gate_reason=result["reason"],
            gate_steering=result["steering"],
            gate_anchors=result["statutory_anchors"],
        )
        if email_report is not None and email_report.issues:
            issues = list(email_report.issues) + [
                item for item in issues if item.get("id") != "gate-primary-finding" or result["verdict"] != "ALLOW"
            ]
            issues.sort(key=lambda item: (item["priority"], item.get("paragraph_index") or 999))

        has_any_flag = effective_verdict in ("BLOCK", "HOLD") or has_local_block or has_local_review
        document_status = compute_document_status(
            has_flags=has_any_flag,
            verified_positive=(effective_verdict == "ALLOW" and bool(result["receipt_verified"])),
            unverified_citations=citation_report["unverified_count"],
        )

        if email_report is not None:
            if effective_verdict == "BLOCK":
                verdict_label = EMAIL_VERDICT_LABELS["BLOCK"]
            elif effective_verdict == "HOLD" and email_report.verdict == "REVIEW_RECIPIENT":
                verdict_label = EMAIL_VERDICT_LABELS["REVIEW_RECIPIENT"]
            elif effective_verdict == "HOLD":
                verdict_label = EMAIL_VERDICT_LABELS["HOLD"]
            else:
                verdict_label = EMAIL_VERDICT_LABELS["ALLOW"]
        else:
            verdict_label = VERDICT_LABELS.get(effective_verdict, effective_verdict)

        repair_trace: dict[str, Any] | None = None
        if include_repair_trace:
            can_repair = (
                scenario_id in ("filing_unverified_cite", "privilege_unvetted_tool", "binding_unapproved_settlement")
                or scenario_id in EMAIL_SCENARIO_INDEX
                or scenario_id is None
            )
            harness_scenario = scenario_id if (scenario_id and scenario_id in SCENARIO_INDEX) else None
            state_hash = hashlib.sha256(f"{gate_name}:{request_id}".encode("utf-8")).hexdigest()
            module = _RepairDomainModule(
                self,
                gate=gate_name,
                scenario_id=harness_scenario,
                state_hash=state_hash,
                user_digest=user_digest,
            )
            with self._harness_lock:
                checkpoints = SqliteCheckpointStore(self.checkpoint_path)
                try:
                    harness = BrainHarness(
                        llm=_ScriptedRepairLlm(gate=gate_name, can_repair=can_repair),
                        module=module,
                        gateway=_RepairExecutionGateway(),
                        memory=FoundryMemoryPort(self._block_store),
                        checkpoints=checkpoints,
                        max_turns=4,
                        max_repair_loops=2,
                    )
                    outcome = harness.run(
                        TurnContext(
                            run_id=f"run_{uuid.uuid4().hex[:10]}",
                            user_request=f"Evaluate and remediate legal workflow gate={gate_name}",
                        )
                    )
                finally:
                    checkpoints.close()
                    ensure_private_file(self.checkpoint_path)
            repair_trace = {
                "run_id": outcome.run_id,
                "status": outcome.status,
                "turns": outcome.turns,
                "repair_loops": outcome.repair_loops,
                "final_message": outcome.final_message,
                "steps": module.trace_steps,
                "checkpoints": [
                    {
                        "seq": cp.seq,
                        "state_hash": cp.state_hash[:16],
                        "action_hash": cp.action_hash[:16],
                        "receipt_id": cp.receipt_id,
                        "created_at": cp.created_at,
                    }
                    for cp in outcome.checkpoints
                ],
            }

        compliance_stamp = (
            f"[ramen legal verification | status={verdict_label} | "
            f"receipt={result['receipt_id'] or 'local-review-hold'} | "
            f"verified={str(bool(result['receipt_verified'])).lower()} | non-advisory]"
        )

        return (
            200,
            {
                **result,
                "verdict": effective_verdict,
                "verdict_label": verdict_label,
                "document_status": document_status,
                "scenario_id": scenario_id,
                "mode": self.mode,
                "bundle_id": LEGAL_BUNDLE_ID,
                "paired_clause_paragraphs": paired_clause_paragraphs,
                "doc_intel": precheck_result["doc_intel"],
                "citation_report": citation_report,
                "email_presend": email_report.to_public_dict() if email_report else None,
                "issues": issues,
                "precheck": precheck_result,
                "repair_trace": repair_trace,
                "compliance_stamp": compliance_stamp,
                "usage": usage_snap.to_dict(),
                "non_advisory_notice": NON_ADVISORY_NOTICE,
            },
        )

    # 3. GET /api/audit
    def audit(self, *, user_digest: str = LOCAL_USER_DIGEST) -> dict[str, Any]:
        """Return verified SHA-256 DecisionJournal entries and offline Ed25519 receipt verification status."""
        count, head_hash = self._journal.head()
        verification = verify_journal(self.journal_path) if self.journal_path.exists() else None
        chain_valid = bool(verification.ok) if verification is not None else True
        chain_problems = [verification.problem] if (verification is not None and verification.problem) else []

        scoped = user_digest != LOCAL_USER_DIGEST
        receipt_records = self._usage.list_receipt_records(
            user_digest=user_digest if scoped else None
        )
        public_keys = self._receipt_public_keys

        entries_out: list[dict[str, Any]] = []
        verified_receipts = 0
        for entry in self._journal.entries():
            req_id = entry.get("request_id")
            meta = receipt_records.get(str(req_id)) if req_id else None
            if scoped and meta is None:
                continue
            offline_ed25519_status = "not_applicable"
            offline_ed25519_reason: str | None = None
            receipt_envelope = meta["receipt"] if meta else None

            if isinstance(receipt_envelope, Mapping) and receipt_envelope.get("canonical_payload"):
                expected = VERDICT_ALLOW if meta and meta["verdict"] == "ALLOW" else VERDICT_BLOCK
                try:
                    keys = public_keys if public_keys is not None else AUDIT_PUBLIC_KEYS
                    signed_payload, problem = _signed_payload(receipt_envelope, keys)
                    if problem is not None or signed_payload is None:
                        offline_ed25519_status = "failed"
                        offline_ed25519_reason = problem
                    elif signed_payload.get("verdict") != expected:
                        offline_ed25519_status = "failed"
                        offline_ed25519_reason = "Signed verdict mismatch"
                    elif entry.get("payload_hash") and signed_payload.get("payload_hash") != entry.get("payload_hash"):
                        offline_ed25519_status = "failed"
                        offline_ed25519_reason = "Signed payload_hash mismatch with journal entry"
                    else:
                        offline_ed25519_status = "verified"
                        verified_receipts += 1
                except Exception as exc:  # noqa: BLE001
                    offline_ed25519_status = "failed"
                    offline_ed25519_reason = str(exc)

            entries_out.append(
                {
                    "seq": entry.get("seq"),
                    "ts": entry.get("ts"),
                    "event": entry.get("event"),
                    "component": entry.get("component"),
                    "outcome": entry.get("outcome"),
                    "layer": entry.get("layer"),
                    "request_id": req_id,
                    "findings": list(entry.get("findings") or []),
                    "receipt_id": entry.get("receipt_id"),
                    "payload_hash": entry.get("payload_hash"),
                    "entry_hash": entry.get("entry_hash"),
                    "prev_hash": entry.get("prev_hash"),
                    "statutory_anchors": meta["statutory_anchors"] if meta else [],
                    "offline_ed25519_status": offline_ed25519_status,
                    "offline_ed25519_reason": offline_ed25519_reason,
                }
            )

        entries_out.reverse()
        scoped_entry_count = len(entries_out) if scoped else count
        scoped_head_hash = (
            (str(entries_out[0]["entry_hash"]) if entries_out and entries_out[0].get("entry_hash") else "0" * 64)
            if scoped
            else head_hash
        )
        return {
            "vertical": "legal",
            "mode": self.mode,
            "chain": {
                "valid": chain_valid,
                "entry_count": scoped_entry_count,
                "head_hash": scoped_head_hash,
                "problems": chain_problems,
                "verified_ed25519_receipts": verified_receipts,
            },
            "entries": entries_out,
            "non_advisory_notice": NON_ADVISORY_NOTICE,
        }

    # 4. GET /api/shadow-report
    def shadow_report(self, *, user_digest: str = LOCAL_USER_DIGEST) -> dict[str, Any]:
        """Return render_shadow_report() JSON cards scoped strictly per user in hosted mode."""
        if user_digest != LOCAL_USER_DIGEST:
            scoped_data = self._usage.build_scoped_shadow_report(
                user_digest=user_digest,
                title="ramen legal review summary",
            )
            return {
                "vertical": "legal",
                "mode": self.mode,
                "report": scoped_data,
                "cards": scoped_data.get("top_findings", []),
                "non_advisory_notice": NON_ADVISORY_NOTICE,
            }

        report = render_shadow_report(
            self._block_store,
            journal=self._journal,
            title="ramen legal review summary",
            now=self._clock(),
        )
        return {
            "vertical": "legal",
            "mode": self.mode,
            "report": report.data,
            "cards": report.data.get("top_findings", []),
            "non_advisory_notice": NON_ADVISORY_NOTICE,
        }

    # 5. GET /api/usage
    def usage(self, *, user_digest: str = LOCAL_USER_DIGEST) -> dict[str, Any]:
        """Return monthly UTC freemium evaluation quota and Enterprise upgrade CTA."""
        return {
            "vertical": "legal",
            "mode": self.mode,
            **self._usage.get_usage(user_digest=user_digest).to_dict(),
            "non_advisory_notice": NON_ADVISORY_NOTICE,
        }
