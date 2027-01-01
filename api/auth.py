"""Isolated Clerk RS256 JWKS JWT verification and sliding-window rate limiting.

Zero .env auto-loading: reads CLERK_JWKS_URL, CLERK_ISSUER, and optional CLERK_AUDIENCE
strictly from process environment. Never stores or logs raw user IDs, emails, or JWTs;
returns only SHA-256 user digests for per-user quota isolation.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


DEFAULT_CLOCK_SKEW_LEEWAY_SECONDS = 30.0
DEFAULT_JWKS_REFRESH_COOLDOWN_SECONDS = 30.0


class AuthError(Exception):
    """Raised when Bearer JWT authentication fails (always mapped to HTTP 401)."""

    def __init__(self, detail: str, *, reason_code: str = "unauthorized") -> None:
        super().__init__(detail)
        self.reason_code = reason_code


@dataclass(frozen=True)
class VerifiedIdentity:
    """Digest-only verified caller identity (never carries raw email or raw subject ID)."""

    user_digest: str
    exp: int


def sha256_user_digest(subject: str) -> str:
    """Compute canonical lowercase SHA-256 hex digest of an authenticated user subject."""
    return hashlib.sha256(subject.encode("utf-8")).hexdigest()


def _b64url_decode(segment: str) -> bytes:
    if not segment or not isinstance(segment, str):
        raise AuthError("Malformed JWT segment.", reason_code="malformed_jwt")
    pad = "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(segment + pad)
    except Exception as exc:  # noqa: BLE001
        raise AuthError("Invalid base64url encoding in JWT.", reason_code="malformed_jwt") from exc


def _jwk_to_rsa_public_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    if jwk.get("kty") != "RSA":
        raise AuthError("Unsupported JWK key type.", reason_code="invalid_jwk")
    n_b64 = jwk.get("n")
    e_b64 = jwk.get("e")
    if not isinstance(n_b64, str) or not isinstance(e_b64, str):
        raise AuthError("Incomplete RSA JWK parameters.", reason_code="invalid_jwk")
    n_int = int.from_bytes(_b64url_decode(n_b64), "big")
    e_int = int.from_bytes(_b64url_decode(e_b64), "big")
    return rsa.RSAPublicNumbers(e_int, n_int).public_key()


def _normalize_issuer(issuer: str) -> str:
    return issuer.strip().rstrip("/")


class ClerkJwksVerifier:
    """Thread-safe RS256 JWKS verifier bound strictly to one isolated Clerk instance."""

    def __init__(
        self,
        *,
        jwks_url: str,
        issuer: str,
        audience: str | None = None,
        cache_ttl_seconds: float = 300.0,
        leeway_seconds: float = DEFAULT_CLOCK_SKEW_LEEWAY_SECONDS,
        refresh_cooldown_seconds: float = DEFAULT_JWKS_REFRESH_COOLDOWN_SECONDS,
        timeout_seconds: float = 5.0,
        clock: Callable[[], float] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not jwks_url.strip():
            raise ValueError("CLERK_JWKS_URL must be configured in hosted mode.")
        if not issuer.strip():
            raise ValueError("CLERK_ISSUER must be configured in hosted mode.")
        self._jwks_url = jwks_url.strip()
        self._issuer = _normalize_issuer(issuer)
        self._audience = audience.strip() if isinstance(audience, str) and audience.strip() else None
        self._cache_ttl = max(10.0, float(cache_ttl_seconds))
        self._leeway = max(0.0, float(leeway_seconds))
        self._refresh_cooldown = max(0.0, float(refresh_cooldown_seconds))
        self._timeout = max(1.0, float(timeout_seconds))
        self._clock = clock or time.time
        self._transport = transport
        self._lock = threading.Lock()
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._fetched_at: float = 0.0
        self._last_refresh_attempt: float = 0.0

    @classmethod
    def from_env(
        cls,
        *,
        clock: Callable[[], float] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> ClerkJwksVerifier:
        """Construct verifier strictly from process environment variables (zero .env loading)."""
        jwks_url = os.environ.get("CLERK_JWKS_URL", "").strip()
        issuer = os.environ.get("CLERK_ISSUER", "").strip()
        audience = os.environ.get("CLERK_AUDIENCE", "").strip() or None
        if not jwks_url or not issuer:
            raise RuntimeError(
                "Hosted mode requires CLERK_JWKS_URL and CLERK_ISSUER in the process environment."
            )
        return cls(
            jwks_url=jwks_url,
            issuer=issuer,
            audience=audience,
            clock=clock,
            transport=transport,
        )

    def _refresh_jwks(self) -> dict[str, rsa.RSAPublicKey]:
        try:
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                resp = client.get(self._jwks_url, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise AuthError(
                "Unable to reach identity provider JWKS endpoint.",
                reason_code="jwks_unreachable",
            ) from exc

        if resp.status_code != 200:
            raise AuthError(
                "Identity provider JWKS endpoint returned non-200 status.",
                reason_code="jwks_http_error",
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise AuthError("JWKS response was not valid JSON.", reason_code="jwks_invalid_json") from exc

        raw_keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(raw_keys, list) or not raw_keys:
            raise AuthError("JWKS response contained no signing keys.", reason_code="jwks_empty")

        parsed: dict[str, rsa.RSAPublicKey] = {}
        for item in raw_keys:
            if not isinstance(item, dict):
                continue
            kid = item.get("kid")
            if isinstance(kid, str) and kid.strip() and item.get("kty") == "RSA":
                try:
                    parsed[kid.strip()] = _jwk_to_rsa_public_key(item)
                except AuthError:
                    continue
        if not parsed:
            raise AuthError("No usable RSA signing keys found in JWKS.", reason_code="jwks_no_rsa_keys")
        with self._lock:
            self._keys = parsed
            self._fetched_at = self._clock()
        return parsed

    def _resolve_key(self, kid: str) -> rsa.RSAPublicKey:
        now = self._clock()
        with self._lock:
            if self._keys and (now - self._fetched_at) < self._cache_ttl and kid in self._keys:
                return self._keys[kid]
            if (
                self._keys
                and self._refresh_cooldown > 0.0
                and (now - self._last_refresh_attempt) < self._refresh_cooldown
            ):
                raise AuthError(
                    "Signing key identifier is not recognized.",
                    reason_code="unknown_kid",
                )
            self._last_refresh_attempt = now
        keys = self._refresh_jwks()
        key = keys.get(kid)
        if key is None:
            raise AuthError("Signing key identifier is not recognized.", reason_code="unknown_kid")
        return key

    def verify_bearer_header(self, authorization: str | None) -> VerifiedIdentity:
        """Verify an HTTP Authorization: Bearer <jwt> header and return digest-only identity."""
        if not authorization or not isinstance(authorization, str):
            raise AuthError("Missing Authorization header.", reason_code="missing_authorization")
        parts = authorization.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise AuthError(
                "Authorization header must use Bearer scheme.",
                reason_code="invalid_auth_scheme",
            )
        return self.verify_token(parts[1].strip())

    def verify_token(self, token: str) -> VerifiedIdentity:
        """Verify an RS256 JWT against JWKS, issuer, optional audience, and expiry."""
        segments = token.split(".")
        if len(segments) != 3:
            raise AuthError("Malformed JWT structure.", reason_code="malformed_jwt")
        header_b64, payload_b64, sig_b64 = segments

        try:
            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise AuthError(
                "JWT header or payload is not valid JSON.",
                reason_code="malformed_jwt_json",
            ) from exc

        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise AuthError(
                "JWT header and payload must be JSON objects.",
                reason_code="malformed_jwt_json",
            )

        if header.get("alg") != "RS256":
            raise AuthError(
                "Unsupported JWT algorithm; RS256 is required.",
                reason_code="unsupported_alg",
            )

        kid = header.get("kid")
        if not isinstance(kid, str) or not kid.strip():
            raise AuthError("JWT header is missing kid.", reason_code="missing_kid")

        public_key = self._resolve_key(kid.strip())
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        signature = _b64url_decode(sig_b64)

        try:
            public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature as exc:
            raise AuthError("JWT signature verification failed.", reason_code="invalid_signature") from exc

        now = self._clock()

        exp = claims.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)):
            raise AuthError("JWT is missing numeric exp claim.", reason_code="missing_exp")
        if now >= float(exp) + self._leeway:
            raise AuthError("JWT has expired.", reason_code="jwt_expired")

        nbf = claims.get("nbf")
        if nbf is not None:
            if isinstance(nbf, bool) or not isinstance(nbf, (int, float)):
                raise AuthError("JWT has invalid nbf claim.", reason_code="invalid_nbf")
            if now + self._leeway < float(nbf):
                raise AuthError("JWT is not yet valid.", reason_code="jwt_not_yet_valid")

        iat = claims.get("iat")
        if iat is not None:
            if isinstance(iat, bool) or not isinstance(iat, (int, float)):
                raise AuthError("JWT has invalid iat claim.", reason_code="invalid_iat")
            if now + self._leeway < float(iat):
                raise AuthError("JWT issued-at timestamp is in the future.", reason_code="jwt_iat_future")

        iss = claims.get("iss")
        if not isinstance(iss, str) or _normalize_issuer(iss) != self._issuer:
            raise AuthError(
                "JWT issuer does not match configured Clerk issuer.",
                reason_code="issuer_mismatch",
            )

        if self._audience is not None:
            aud = claims.get("aud")
            if isinstance(aud, str):
                aud_ok = aud == self._audience
            elif isinstance(aud, list):
                aud_ok = self._audience in aud
            else:
                aud_ok = False
            if not aud_ok:
                raise AuthError(
                    "JWT audience does not match configured audience.",
                    reason_code="audience_mismatch",
                )

        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise AuthError("JWT is missing subject claim.", reason_code="missing_sub")

        return VerifiedIdentity(user_digest=sha256_user_digest(sub.strip()), exp=int(exp))


class SlidingWindowRateLimiter:
    """Thread-safe bounded in-memory sliding-window rate limiter for per-IP and per-user guards."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: float = 60.0,
        max_buckets: int = 10000,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        self._max_requests = max_requests
        self._window = max(1.0, float(window_seconds))
        self._max_buckets = max(100, max_buckets)
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, int]:
        """Record one request for key; return (allowed, retry_after_seconds)."""
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            if len(self._buckets) >= self._max_buckets and key not in self._buckets:
                # Evict stale buckets before adding a new key.
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._buckets[k]
                if len(self._buckets) >= self._max_buckets:
                    oldest_key = next(iter(self._buckets))
                    del self._buckets[oldest_key]

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                retry_after = max(1, int(self._window - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0
