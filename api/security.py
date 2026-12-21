"""Reusable local-first security middleware and file-permission guards for vertical workbenches."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TOKEN_HEADER = "x-workbench-token"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8790
MIN_BODY_BYTES = 4096
MAX_BODY_BYTES = 65536


class BodyTooLargeError(Exception):
    """Raised when an incoming request stream exceeds the configured byte cap."""


def generate_session_token() -> str:
    """Return a high-entropy URL-safe session token for browser-to-API authentication."""
    return secrets.token_urlsafe(32)


def is_loopback_host(host: str) -> bool:
    """Return True only for loopback bind addresses."""
    normalized = host.strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def ensure_private_dir(path: Path) -> Path:
    """Create directory with 0o700 permissions and tighten existing mode."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def ensure_private_file(path: Path) -> Path:
    """Tighten permissions on a sensitive SQLite or JSONL file to 0o600."""
    if path.exists():
        os.chmod(path, 0o600)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{path}{suffix}")
        if sidecar.exists():
            os.chmod(sidecar, 0o600)
    return path


def allowed_hosts_for(host: str, port: int, extra_hosts: Iterable[str] = ()) -> frozenset[str]:
    """Build exact Host header allowlist for loopback local serving."""
    hosts = {
        "127.0.0.1",
        f"127.0.0.1:{port}",
        "localhost",
        f"localhost:{port}",
        host.strip().lower(),
        f"{host.strip().lower()}:{port}",
    }
    for item in extra_hosts:
        cleaned = item.strip().lower()
        if cleaned:
            hosts.add(cleaned)
    return frozenset(hosts)


def allowed_origins_for(host: str, port: int, extra_origins: Iterable[str] = ()) -> frozenset[str]:
    """Build exact Origin allowlist for loopback local serving (HTTP and HTTPS)."""
    base_hosts = {"127.0.0.1", "localhost", host.strip().lower()}
    origins: set[str] = set()
    for base in base_hosts:
        origins.add(f"http://{base}:{port}")
        origins.add(f"https://{base}:{port}")
        origins.add(f"http://{base}")
        origins.add(f"https://{base}")
    for item in extra_origins:
        cleaned = item.strip().rstrip("/").lower()
        if cleaned:
            origins.add(cleaned)
    return frozenset(origins)


def _normalize_origin(origin: str) -> str:
    parsed = urlparse(origin.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def inject_boot_payload(html: str, boot_data: Mapping[str, Any]) -> str:
    """Inject session token and boot metadata safely into served index.html."""
    serialized = json.dumps(boot_data, separators=(",", ":"), ensure_ascii=True)
    # Escape closing script sequences inside JSON string values.
    safe_json = serialized.replace("</", "<\\/")
    script_tag = f'<script>window.__WORKBENCH_BOOT__={safe_json};</script>'
    marker = "</head>"
    if marker in html:
        return html.replace(marker, f"  {script_tag}\n{marker}", 1)
    return f"{script_tag}\n{html}"


class WorkbenchSecurityMiddleware:
    """ASGI guard enforcing Host, Origin, X-Workbench-Token, and streaming body byte caps."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        session_token: str,
        allowed_hosts: frozenset[str],
        allowed_origins: frozenset[str],
        max_body_bytes: int = MAX_BODY_BYTES,
        route_body_caps: Mapping[str, int] | None = None,
    ) -> None:
        if not session_token:
            raise ValueError("session_token must be non-empty")
        if max_body_bytes < MIN_BODY_BYTES or max_body_bytes > MAX_BODY_BYTES:
            raise ValueError(f"max_body_bytes must be between {MIN_BODY_BYTES} and {MAX_BODY_BYTES}")
        self.app = app
        self.session_token = session_token
        self.allowed_hosts = allowed_hosts
        self.allowed_origins = allowed_origins
        self.max_body_bytes = max_body_bytes
        self.route_body_caps = dict(route_body_caps or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET").upper()

        host_header = headers.get("host", "").strip().lower()
        if host_header not in self.allowed_hosts:
            await self._reject(send, 403, "invalid_host", "Request Host header is not allowed.")
            return

        origin_header = headers.get("origin", "").strip()
        if origin_header:
            if _normalize_origin(origin_header) not in self.allowed_origins:
                await self._reject(send, 403, "invalid_origin", "Request Origin header is not allowed.")
                return

        sec_fetch_site = headers.get("sec-fetch-site", "").strip().lower()
        if sec_fetch_site == "cross-site" and path.startswith("/api/"):
            await self._reject(send, 403, "cross_site_blocked", "Cross-site API access is blocked.")
            return

        is_api = path.startswith("/api/")
        if is_api:
            provided = headers.get(TOKEN_HEADER, "")
            if not provided or not hmac.compare_digest(provided, self.session_token):
                await self._reject(send, 401, "invalid_token", "Missing or invalid X-Workbench-Token header.")
                return

        body_cap = self.route_body_caps.get(path, self.max_body_bytes)
        if body_cap > self.max_body_bytes:
            body_cap = self.max_body_bytes

        content_length = headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                await self._reject(send, 400, "invalid_content_length", "Invalid Content-Length header.")
                return
            if declared < 0 or declared > body_cap:
                await self._reject(
                    send,
                    413,
                    "payload_too_large",
                    f"Request body exceeds the {body_cap}-byte limit.",
                )
                return

        if method in {"POST", "PUT", "PATCH"}:
            chunks: list[bytes] = []
            total = 0
            more_body = True
            while more_body:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body = message.get("body", b"")
                total += len(body)
                if total > body_cap:
                    await self._reject(
                        send,
                        413,
                        "payload_too_large",
                        f"Request body exceeds the {body_cap}-byte limit.",
                    )
                    return
                if body:
                    chunks.append(body)
                more_body = bool(message.get("more_body", False))

            buffered = b"".join(chunks)
            consumed = False

            async def replay_receive() -> Message:
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return {"type": "http.request", "body": buffered, "more_body": False}
                return {"type": "http.disconnect"}

            await self._call_with_security_headers(scope, replay_receive, send, is_api=is_api)
            return

        await self._call_with_security_headers(scope, receive, send, is_api=is_api)

    async def _call_with_security_headers(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        is_api: bool,
    ) -> None:
        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers", []))
                raw_headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store" if is_api else b"no-cache"),
                    ]
                )
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)

    async def _reject(self, send: Send, status_code: int, code: str, detail: str) -> None:
        response = JSONResponse(
            status_code=status_code,
            content={"error": code, "detail": detail},
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )
        await response(scope={"type": "http"}, receive=self._empty_receive, send=send)

    @staticmethod
    async def _empty_receive() -> Message:
        return {"type": "http.disconnect"}
