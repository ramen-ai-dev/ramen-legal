"""Local-first FastAPI server serving the 5-route legal API, unified web/dist, and Office add-in assets.

Binds strictly to loopback (127.0.0.1 / localhost) on port 8790 by default. Supports optional
--https mode for Microsoft Word and Outlook on the Web sideloading. Zero .env auto-loading.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from api import __version__
from api.email_presend import get_configured_internal_domains
from api.engine import LegalWorkbenchService, NON_ADVISORY_NOTICE
from api.routes import build_workbench_router
from api.scenarios import MULTI_SECTION_DEMO_DOCUMENT
from api.security import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_BODY_BYTES,
    WorkbenchSecurityMiddleware,
    allowed_hosts_for,
    allowed_origins_for,
    generate_session_token,
    inject_boot_payload,
    is_loopback_host,
)
from api.usage_store import FREEMIUM_MONTHLY_LIMIT

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WEB_DIST = REPO_ROOT / "web" / "dist"
DEFAULT_WEB_PUBLIC = REPO_ROOT / "web" / "public"
DEFAULT_WORD_ASSETS = REPO_ROOT / "word-addin" / "assets"
DEFAULT_OUTLOOK_DIR = REPO_ROOT / "outlook-addin"
DEFAULT_DATA_DIR = REPO_ROOT / "out" / "workbench_state"
DEFAULT_DEV_CERT_DIR = Path.home() / ".office-addin-dev-certs"
DEFAULT_SSL_CERT = DEFAULT_DEV_CERT_DIR / "localhost.crt"
DEFAULT_SSL_KEY = DEFAULT_DEV_CERT_DIR / "localhost.key"


def create_app(
    *,
    mode: str = "local",
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    data_dir: Path | None = None,
    web_dist: Path | None = None,
    session_token: str | None = None,
    extra_allowed_hosts: Iterable[str] = (),
    extra_allowed_origins: Iterable[str] = (),
    extra_frame_ancestors: Iterable[str] = (),
    monthly_limit: int = FREEMIUM_MONTHLY_LIMIT,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create configured FastAPI application with security guard and static UI serving."""
    token = session_token or generate_session_token()
    service = LegalWorkbenchService(
        data_dir=data_dir or DEFAULT_DATA_DIR,
        mode=mode,
        monthly_limit=monthly_limit,
        clock=clock,
    )
    app = FastAPI(
        title="ramen legal pre-filing review",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.service = service
    app.state.session_token = token

    app.include_router(build_workbench_router(service))

    dist_dir = web_dist or DEFAULT_WEB_DIST
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
    if DEFAULT_WORD_ASSETS.is_dir():
        app.mount(
            "/word-addin/assets",
            StaticFiles(directory=str(DEFAULT_WORD_ASSETS)),
            name="word-addin-assets",
        )
    if DEFAULT_OUTLOOK_DIR.is_dir():
        app.mount(
            "/outlook-addin",
            StaticFiles(directory=str(DEFAULT_OUTLOOK_DIR)),
            name="outlook-addin",
        )

    boot_data = {
        "token": token,
        "mode": mode,
        "vertical": "legal",
        "version": __version__,
        "nonAdvisoryNotice": NON_ADVISORY_NOTICE,
        "scenarios": service.public_scenarios(),
        "emailScenarios": service.public_email_scenarios(),
        "sampleDocument": MULTI_SECTION_DEMO_DOCUMENT,
        "defaultInternalDomains": list(get_configured_internal_domains()),
    }

    @app.get("/ramen-logo.png")
    def serve_brand_logo() -> FileResponse:
        for candidate in (dist_dir / "ramen-logo.png", DEFAULT_WEB_PUBLIC / "ramen-logo.png"):
            if candidate.is_file():
                return FileResponse(path=str(candidate), media_type="image/png")
        raise HTTPException(status_code=404, detail="Brand logo not found.")

    @app.get("/", response_class=HTMLResponse)
    def serve_index() -> HTMLResponse:
        index_file = dist_dir / "index.html"
        if index_file.is_file():
            html = index_file.read_text(encoding="utf-8")
            return HTMLResponse(content=inject_boot_payload(html, boot_data))
        fallback = (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<title>ramen legal | Pre-Filing &amp; Legal Document Review</title></head><body>"
            "<h1>ramen legal</h1>"
            "<p>Build web/dist via npm run build to serve the unified review workbench.</p>"
            "</body></html>"
        )
        return HTMLResponse(content=inject_boot_payload(fallback, boot_data))

    app.add_middleware(
        WorkbenchSecurityMiddleware,
        session_token=token,
        allowed_hosts=allowed_hosts_for(host, port, extra_allowed_hosts),
        allowed_origins=allowed_origins_for(host, port, extra_allowed_origins),
        extra_frame_ancestors=extra_frame_ancestors,
        max_body_bytes=MAX_BODY_BYTES,
        route_body_caps={
            "/api/precheck": MAX_BODY_BYTES,
            "/api/evaluate": MAX_BODY_BYTES,
        },
    )
    return app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ramen-legal-server",
        description="Run the local ramen legal pre-filing API and unified workbench.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--local",
        action="store_true",
        help="Run in offline Layer 1 + scripted Ed25519 mock mode (default).",
    )
    mode_group.add_argument(
        "--keyed",
        action="store_true",
        help="Run against live ramen__legal_workflow_invariance using process-env RAMEN_API_KEY.",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help="Loopback bind host: 127.0.0.1 or localhost (default: 127.0.0.1).",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Bind port (default: 8790).")
    parser.add_argument(
        "--https",
        action="store_true",
        help="Serve over HTTPS TLS using --ssl-cert and --ssl-key (required for Word/Outlook on the Web).",
    )
    parser.add_argument(
        "--ssl-cert",
        type=Path,
        default=DEFAULT_SSL_CERT,
        help="Path to TLS certificate PEM file (default: ~/.office-addin-dev-certs/localhost.crt).",
    )
    parser.add_argument(
        "--ssl-key",
        type=Path,
        default=DEFAULT_SSL_KEY,
        help="Path to TLS private key PEM file (default: ~/.office-addin-dev-certs/localhost.key).",
    )
    parser.add_argument(
        "--allow-frame-ancestor",
        action="append",
        default=[],
        help="Additional CSP frame-ancestor origin for local iframe verification.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Private 0o700 directory for SQLite and JSONL state.",
    )
    return parser.parse_args(argv)


def resolve_tls_paths(args: argparse.Namespace) -> tuple[Path, Path]:
    """Validate TLS certificate and key paths when --https is enabled."""
    cert_path = Path(args.ssl_cert).expanduser()
    key_path = Path(args.ssl_key).expanduser()
    if not cert_path.is_file() or not key_path.is_file():
        raise SystemExit(
            f"HTTPS requires TLS certificate ({cert_path}) and private key ({key_path}). "
            "Run 'npx office-addin-dev-certs install --days 30' or pass --ssl-cert and --ssl-key."
        )
    return cert_path, key_path


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if not is_loopback_host(args.host):
        raise SystemExit(
            f"Refusing non-loopback bind host {args.host!r}; workbench binds strictly to loopback."
        )
    ssl_kwargs: dict[str, str] = {}
    scheme = "http"
    if args.https:
        cert_path, key_path = resolve_tls_paths(args)
        ssl_kwargs = {
            "ssl_certfile": str(cert_path),
            "ssl_keyfile": str(key_path),
        }
        scheme = "https"

    mode = "keyed" if args.keyed else "local"
    app = create_app(
        mode=mode,
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        extra_frame_ancestors=args.allow_frame_ancestor,
    )
    print(f"ramen legal ({mode}) listening on {scheme}://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", **ssl_kwargs)


if __name__ == "__main__":
    main()
