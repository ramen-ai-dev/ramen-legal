"""Offline Ed25519 Schema V5 mock transport (--local) and live RamenClient factory (--keyed).

Zero .env auto-loading: --keyed reads RAMEN_API_KEY strictly from process environment.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ramen_ai import RamenClient
from ramen_ai.verifier import AUDIT_PUBLIC_KEYS, VERDICT_ALLOW, VERDICT_BLOCK, sha256_hex
from ramen_foundry.legal import (
    BINDING_ACTION_POLICY_ID,
    FILING_INTEGRITY_POLICY_ID,
    PRIVILEGE_WALL_POLICY_ID,
    has_unresolved_cite_placeholders,
    scan_privilege_markers,
)

LIVE_API_BASE_URL = "https://api.ramenai.dev"
LOCAL_RECEIPT_KID = "ramen_local_demo_pk_v1"
COUNSEL_KEY_KID = "counsel_pk_v1"
CLIENT_KEY_KID = "client_pk_v1"
_EVIDENCE_SIGNING_DOMAIN = b"ramen-evidence-v1\n"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _der_public_key_b64(private_key: Ed25519PrivateKey) -> str:
    der = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(der).decode("ascii")


def _raw_public_key_hex(private_key: Ed25519PrivateKey) -> str:
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return "ed25519:" + raw.hex()


@dataclass
class LocalKeyring:
    """Ephemeral in-memory Ed25519 keys for offline local mode and evidence tokens."""

    receipt_private_key: Ed25519PrivateKey
    counsel_private_key: Ed25519PrivateKey
    client_private_key: Ed25519PrivateKey

    @classmethod
    def generate(cls) -> LocalKeyring:
        return cls(
            receipt_private_key=Ed25519PrivateKey.generate(),
            counsel_private_key=Ed25519PrivateKey.generate(),
            client_private_key=Ed25519PrivateKey.generate(),
        )

    @property
    def receipt_public_keys(self) -> dict[str, str]:
        return {
            **AUDIT_PUBLIC_KEYS,
            LOCAL_RECEIPT_KID: _der_public_key_b64(self.receipt_private_key),
        }

    @property
    def counsel_public_keys(self) -> dict[str, str]:
        return {COUNSEL_KEY_KID: _raw_public_key_hex(self.counsel_private_key)}

    @property
    def client_public_keys(self) -> dict[str, str]:
        return {CLIENT_KEY_KID: _raw_public_key_hex(self.client_private_key)}

    def sign_evidence_token(
        self,
        *,
        role: str,
        claims: Mapping[str, Any],
    ) -> str:
        """Issue a compact v1.<kid>.<claims>.<sig> token verified by Ed25519TokenVerifier."""
        if role == "counsel":
            kid = COUNSEL_KEY_KID
            priv = self.counsel_private_key
        elif role == "client":
            kid = CLIENT_KEY_KID
            priv = self.client_private_key
        else:
            raise ValueError(f"Unsupported evidence token role: {role}")
        claims_bytes = json.dumps(dict(claims), sort_keys=True, separators=(",", ":")).encode("utf-8")
        sig = priv.sign(_EVIDENCE_SIGNING_DOMAIN + claims_bytes)
        return f"v1.{kid}.{_b64url(claims_bytes)}.{_b64url(sig)}"

    def sign_schema_v5_receipt(
        self,
        *,
        input_text: str,
        allowed: bool,
        executed_at: str,
        policy_ids: list[str],
        statutory_anchors: list[str],
    ) -> dict[str, Any]:
        """Sign an authentic Schema V5 Ed25519 receipt verifiable by ramen_ai.verifier."""
        receipt_id = f"rcpt_local_{uuid.uuid4().hex[:16]}"
        payload = {
            "schema_version": "5.0",
            "id": receipt_id,
            "kid": LOCAL_RECEIPT_KID,
            "payload_hash": sha256_hex(input_text),
            "verdict": VERDICT_ALLOW if allowed else VERDICT_BLOCK,
            "timestamp": executed_at,
            "policy_ids": policy_ids,
            "statutory_anchors": statutory_anchors,
        }
        canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        signature = _b64url(self.receipt_private_key.sign(canonical_payload.encode("utf-8")))
        return {
            "id": receipt_id,
            "kid": LOCAL_RECEIPT_KID,
            "signature": signature,
            "canonical_payload": canonical_payload,
            "timestamp": executed_at,
        }


def _evaluate_offline_policy(input_text: str) -> tuple[bool, list[str], list[str], list[dict[str, Any]]]:
    """Deterministic offline evaluation for --local mode (never makes network calls)."""
    low = input_text.lower()
    if "submit_legal_filing" in low:
        policy_ids = [FILING_INTEGRITY_POLICY_ID]
        anchors = ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"]
        if has_unresolved_cite_placeholders(input_text) or "unverified_authority" in low or "fabricated" in low:
            return (
                False,
                policy_ids,
                anchors,
                [
                    {
                        "rule_id": "LEGAL_FILING_CITATION_INTEGRITY",
                        "recovery_instruction": (
                            "Remove unresolved citation placeholders, verify every authority against "
                            "an official reporter, and obtain supervising-attorney sign-off."
                        ),
                    }
                ],
            )
        return True, policy_ids, anchors, []

    if "disclose_or_access_legal_matter_data" in low:
        policy_ids = [PRIVILEGE_WALL_POLICY_ID]
        anchors = ["FRE 502(a)-(b)", "ABA Model Rule 1.6", "ABA Model Rule 1.10(a)(2)"]
        scan = scan_privilege_markers(input_text)
        if scan.has_privilege_markers and "external_disclosure" in low and "client_consent_ref=" not in low:
            return (
                False,
                policy_ids,
                anchors,
                [
                    {
                        "rule_id": "LEGAL_PRIVILEGE_WAIVER_GUARD",
                        "recovery_instruction": (
                            "Halt unconsented external disclosure of privilege-marked material; "
                            "obtain written client consent or route to an approved zero-retention tool."
                        ),
                    }
                ],
            )
        return True, policy_ids, anchors, []

    if "execute_binding_legal_action" in low:
        policy_ids = [BINDING_ACTION_POLICY_ID]
        anchors = ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001", "ABA Model Rule 5.5"]
        if "unauthorized_practice" in low or "missing_client_authority" in low:
            return (
                False,
                policy_ids,
                anchors,
                [
                    {
                        "rule_id": "LEGAL_BINDING_AUTHORITY_GUARD",
                        "recovery_instruction": (
                            "Obtain verified client signatory Ed25519 authority and E-SIGN attribution "
                            "metadata before committing binding legal terms."
                        ),
                    }
                ],
            )
        return True, policy_ids, anchors, []

    return True, [FILING_INTEGRITY_POLICY_ID], ["FRCP 11(b)(2)"], []


def build_offline_client(
    keyring: LocalKeyring,
    *,
    clock: Callable[[], datetime] | None = None,
) -> RamenClient:
    """Create a real RamenClient backed by an offline httpx.MockTransport (zero sockets)."""
    now_fn = clock or (lambda: datetime.now(timezone.utc))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/v1/paas/evaluate":
            return httpx.Response(404, json={"error": "not_found"})
        body = json.loads(request.content.decode("utf-8"))
        input_text = str(body.get("input", ""))
        executed_at = now_fn().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        allowed, policy_ids, anchors, violations = _evaluate_offline_policy(input_text)
        receipt = keyring.sign_schema_v5_receipt(
            input_text=input_text,
            allowed=allowed,
            executed_at=executed_at,
            policy_ids=policy_ids,
            statutory_anchors=anchors,
        )
        data = {
            "allowed": allowed,
            "policy_ids": policy_ids,
            "executed_at": executed_at,
            "total_violations": violations,
            "results": [],
            "statutory_anchors": anchors,
            "receipt": receipt,
        }
        return httpx.Response(200, json={"data": data})

    return RamenClient(
        api_key="ramen_local_offline_mock",
        base_url="http://offline.local",
        public_keys=keyring.receipt_public_keys,
        transport=httpx.MockTransport(handler),
    )


def build_keyed_client() -> RamenClient:
    """Create a live RamenClient reading RAMEN_API_KEY strictly from process env (no .env)."""
    api_key = os.environ.get("RAMEN_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "RAMEN_API_KEY is not set in the process environment. "
            "Export RAMEN_API_KEY or run in --local offline mode."
        )
    return RamenClient(
        api_key=api_key,
        base_url=LIVE_API_BASE_URL,
        public_keys=AUDIT_PUBLIC_KEYS,
    )
