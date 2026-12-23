"""Monthly UTC freemium usage quota and digest-only receipt metadata store (0o600 SQLite).

In --mode local, quotas use user_digest="local". In --mode hosted, quotas are isolated per
authenticated user using SHA-256(sub) digests only (zero raw emails or PII persisted).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from api.security import ensure_private_dir, ensure_private_file

FREEMIUM_MONTHLY_LIMIT = 20
ENTERPRISE_UPGRADE_URL = "https://ramenai.dev/solutions/legal"
ENTERPRISE_CONTACT_MAILTO = "mailto:contact@ramenai.dev"
LOCAL_USER_DIGEST = "local"


def utc_month_key(now: datetime) -> str:
    """Return YYYY-MM key in UTC."""
    utc_now = now.astimezone(timezone.utc)
    return f"{utc_now.year:04d}-{utc_now.month:02d}"


def next_utc_month_iso(now: datetime) -> str:
    """Return ISO-8601 UTC timestamp for the first instant of next calendar month."""
    utc_now = now.astimezone(timezone.utc)
    if utc_now.month == 12:
        reset = datetime(utc_now.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    else:
        reset = datetime(utc_now.year, utc_now.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    return reset.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class UsageSnapshot:
    """Current monthly UTC quota status and Enterprise upgrade CTA."""

    used: int
    limit: int
    remaining: int
    period_utc: str
    reset_at_utc: str
    quota_exceeded: bool
    tier: str
    upgrade_url: str
    contact_mailto: str
    cta_message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "used": self.used,
            "limit": self.limit,
            "remaining": self.remaining,
            "period_utc": self.period_utc,
            "reset_at_utc": self.reset_at_utc,
            "quota_exceeded": self.quota_exceeded,
            "tier": self.tier,
            "enterprise_cta": {
                "label": "Upgrade to Enterprise Legal Governance",
                "url": self.upgrade_url,
                "contact": self.contact_mailto,
                "message": self.cta_message,
            },
        }


class SqliteUsageStore:
    """Thread-safe 0o600 SQLite store for per-user monthly UTC quotas and digest-only receipts.

    Stores zero raw document text, zero raw emails, and zero raw privileged text.
    Only SHA-256 user digests, counts, timestamps, SHA-256 payload digests, statutory anchor
    labels, and Schema V5 receipt envelopes (which contain payload_hash only).
    """

    def __init__(
        self,
        path: Path,
        *,
        monthly_limit: int = FREEMIUM_MONTHLY_LIMIT,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if monthly_limit < 1:
            raise ValueError("monthly_limit must be >= 1")
        ensure_private_dir(path.parent)
        self._path = path
        self._monthly_limit = monthly_limit
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        ensure_private_file(self._path)

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode = WAL;
                PRAGMA synchronous = FULL;

                CREATE TABLE IF NOT EXISTS user_monthly_usage (
                    user_digest TEXT NOT NULL,
                    period_utc TEXT NOT NULL,
                    eval_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_digest, period_utc)
                );

                CREATE TABLE IF NOT EXISTS receipt_records (
                    request_id TEXT PRIMARY KEY,
                    user_digest TEXT NOT NULL DEFAULT 'local',
                    created_at TEXT NOT NULL,
                    gate TEXT NOT NULL,
                    scenario_id TEXT,
                    mode TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    layer INTEGER,
                    receipt_id TEXT,
                    payload_hash TEXT,
                    receipt_verified INTEGER NOT NULL DEFAULT 0,
                    statutory_anchors_json TEXT NOT NULL,
                    receipt_json TEXT,
                    public_key_kid TEXT
                );
                """
            )

            # Seamless migration for existing M1-M3 local SQLite databases.
            tables = {
                row["name"]
                for row in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "monthly_usage" in tables:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO user_monthly_usage (user_digest, period_utc, eval_count, updated_at)
                    SELECT 'local', period_utc, eval_count, updated_at FROM monthly_usage
                    """
                )

            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(receipt_records)").fetchall()
            }
            if "user_digest" not in cols:
                self._conn.execute(
                    "ALTER TABLE receipt_records ADD COLUMN user_digest TEXT NOT NULL DEFAULT 'local'"
                )

            self._conn.commit()
            ensure_private_file(self._path)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _now(self) -> datetime:
        return self._clock().astimezone(timezone.utc)

    def _build_snapshot(self, used: int, now: datetime) -> UsageSnapshot:
        remaining = max(0, self._monthly_limit - used)
        exceeded = used >= self._monthly_limit
        cta_message = (
            "Monthly freemium check limit reached. Upgrade for unlimited evaluations, "
            "team ethical-wall sync, and managed Schema V5 audit retention."
            if exceeded
            else f"{used} / {self._monthly_limit} monthly evaluations used (resets 1st of month UTC)."
        )
        return UsageSnapshot(
            used=used,
            limit=self._monthly_limit,
            remaining=remaining,
            period_utc=utc_month_key(now),
            reset_at_utc=next_utc_month_iso(now),
            quota_exceeded=exceeded,
            tier="freemium",
            upgrade_url=ENTERPRISE_UPGRADE_URL,
            contact_mailto=ENTERPRISE_CONTACT_MAILTO,
            cta_message=cta_message,
        )

    def get_usage(self, user_digest: str = LOCAL_USER_DIGEST) -> UsageSnapshot:
        now = self._now()
        period = utc_month_key(now)
        key = user_digest or LOCAL_USER_DIGEST
        with self._lock:
            row = self._conn.execute(
                "SELECT eval_count FROM user_monthly_usage WHERE user_digest = ? AND period_utc = ?",
                (key, period),
            ).fetchone()
            used = int(row["eval_count"]) if row is not None else 0
        return self._build_snapshot(used, now)

    def consume_if_available(self, user_digest: str = LOCAL_USER_DIGEST) -> tuple[bool, UsageSnapshot]:
        """Atomically increment monthly evaluation count for user_digest when below limit."""
        now = self._now()
        period = utc_month_key(now)
        ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        key = user_digest or LOCAL_USER_DIGEST
        with self._lock:
            row = self._conn.execute(
                "SELECT eval_count FROM user_monthly_usage WHERE user_digest = ? AND period_utc = ?",
                (key, period),
            ).fetchone()
            used = int(row["eval_count"]) if row is not None else 0
            if used >= self._monthly_limit:
                return False, self._build_snapshot(used, now)
            new_used = used + 1
            self._conn.execute(
                """
                INSERT INTO user_monthly_usage (user_digest, period_utc, eval_count, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_digest, period_utc) DO UPDATE SET
                    eval_count = excluded.eval_count,
                    updated_at = excluded.updated_at
                """,
                (key, period, new_used, ts),
            )
            self._conn.commit()
            ensure_private_file(self._path)
            return True, self._build_snapshot(new_used, now)

    def record_receipt_meta(
        self,
        *,
        request_id: str,
        user_digest: str = LOCAL_USER_DIGEST,
        gate: str,
        scenario_id: str | None,
        mode: str,
        verdict: str,
        layer: int | None,
        receipt_id: str | None,
        payload_hash: str | None,
        receipt_verified: bool,
        statutory_anchors: Sequence[str],
        receipt: Mapping[str, Any] | None,
    ) -> None:
        """Persist digest-only Schema V5 receipt metadata (never raw text or raw email)."""
        ts = self._now().strftime("%Y-%m-%dT%H:%M:%SZ")
        key = user_digest or LOCAL_USER_DIGEST
        receipt_json: str | None = None
        kid: str | None = None
        if isinstance(receipt, Mapping) and receipt.get("canonical_payload"):
            safe_envelope = {
                "id": receipt.get("id"),
                "kid": receipt.get("kid"),
                "signature": receipt.get("signature"),
                "canonical_payload": receipt.get("canonical_payload"),
                "timestamp": receipt.get("timestamp"),
            }
            receipt_json = json.dumps(safe_envelope, sort_keys=True, separators=(",", ":"))
            raw_kid = receipt.get("kid")
            kid = str(raw_kid) if isinstance(raw_kid, str) else None

        anchors_json = json.dumps(list(statutory_anchors), ensure_ascii=True)
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO receipt_records (
                    request_id, user_digest, created_at, gate, scenario_id, mode, verdict, layer,
                    receipt_id, payload_hash, receipt_verified, statutory_anchors_json,
                    receipt_json, public_key_kid
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    key,
                    ts,
                    gate,
                    scenario_id,
                    mode,
                    verdict,
                    layer,
                    receipt_id,
                    payload_hash,
                    1 if receipt_verified else 0,
                    anchors_json,
                    receipt_json,
                    kid,
                ),
            )
            self._conn.commit()
            ensure_private_file(self._path)

    def list_receipt_records(self, *, user_digest: str | None = None) -> dict[str, dict[str, Any]]:
        """Return receipt records keyed by request_id, optionally scoped to one user_digest."""
        with self._lock:
            if user_digest is not None:
                rows = self._conn.execute(
                    "SELECT * FROM receipt_records WHERE user_digest = ? ORDER BY created_at DESC",
                    (user_digest,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM receipt_records ORDER BY created_at DESC"
                ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            receipt = json.loads(row["receipt_json"]) if row["receipt_json"] else None
            anchors = json.loads(row["statutory_anchors_json"]) if row["statutory_anchors_json"] else []
            out[str(row["request_id"])] = {
                "request_id": str(row["request_id"]),
                "user_digest": str(row["user_digest"]),
                "created_at": str(row["created_at"]),
                "gate": str(row["gate"]),
                "scenario_id": row["scenario_id"],
                "mode": str(row["mode"]),
                "verdict": str(row["verdict"]),
                "layer": row["layer"],
                "receipt_id": row["receipt_id"],
                "payload_hash": row["payload_hash"],
                "receipt_verified": bool(row["receipt_verified"]),
                "statutory_anchors": anchors,
                "receipt": receipt,
                "public_key_kid": row["public_key_kid"],
            }
        return out
