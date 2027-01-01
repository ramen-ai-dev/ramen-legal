"""Dual-mode FastAPI server for local loopback (--mode local) and hosted Fly.io (--mode hosted).

Zero .env auto-loading: reads all secrets and hosted configuration strictly from process env.
"""

from __future__ import annotations

import argparse
import html as html_escape
import os
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from api import __version__
from api.auth import ClerkJwksVerifier, SlidingWindowRateLimiter
from api.email_presend import get_configured_internal_domains
from api.engine import LegalWorkbenchService, NON_ADVISORY_NOTICE
from api.routes import build_workbench_router
from api.scenarios import MULTI_SECTION_DEMO_DOCUMENT
from api.security import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_PUBLIC_ORIGIN,
    MAX_BODY_BYTES,
    WorkbenchSecurityMiddleware,
    allowed_hosts_for,
    allowed_origins_for,
    generate_session_token,
    hosted_allowed_hosts,
    hosted_allowed_origins,
    inject_boot_payload,
    is_loopback_host,
)
from api.usage_store import FREEMIUM_MONTHLY_LIMIT

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WEB_DIST = REPO_ROOT / "web" / "dist"
DEFAULT_WEB_PUBLIC = REPO_ROOT / "web" / "public"
DEFAULT_WORD_DIR = REPO_ROOT / "word-addin"
DEFAULT_WORD_ASSETS = DEFAULT_WORD_DIR / "assets"
DEFAULT_OUTLOOK_DIR = REPO_ROOT / "outlook-addin"
DEFAULT_DATA_DIR = REPO_ROOT / "out" / "workbench_state"
DEFAULT_DEV_CERT_DIR = Path.home() / ".office-addin-dev-certs"
DEFAULT_SSL_CERT = DEFAULT_DEV_CERT_DIR / "localhost.crt"
DEFAULT_SSL_KEY = DEFAULT_DEV_CERT_DIR / "localhost.key"

DEFAULT_HOSTED_IP_RPM = 60
DEFAULT_HOSTED_USER_RPM = 30


def _render_auth_dialog_html(
    *,
    clerk_publishable_key: str,
    clerk_frontend_api_url: str,
) -> str:
    """Render editorial light-mode first-party Clerk sign-in dialog for Office.context.ui.displayDialogAsync."""
    pk_js = html_escape.escape(clerk_publishable_key, quote=True)
    fapi_js = html_escape.escape(clerk_frontend_api_url.rstrip("/"), quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ramen legal | Sign In</title>
  <style>
    :root {{ color-scheme: light; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
      background: #faf9f6;
      color: #182026;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }}
    .dialog-card {{
      width: 100%;
      max-width: 420px;
      background: #ffffff;
      border: 1px solid #e4dfd5;
      border-radius: 14px;
      padding: 24px;
      box-shadow: 0 2px 12px rgba(24, 32, 38, 0.05);
    }}
    .brand-row {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 14px;
    }}
    .brand-row img {{
      width: 32px;
      height: 32px;
      border-radius: 7px;
      border: 1px solid #e4dfd5;
    }}
    h1 {{
      margin: 0;
      font-family: Georgia, "Times New Roman", serif;
      font-size: 20px;
    }}
    p {{
      margin: 8px 0 16px;
      font-size: 13px;
      color: #485460;
      line-height: 1.5;
    }}
    .status {{
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid #d5e2f0;
      background: #eef3f9;
      color: #1e3a5f;
      font-size: 12.5px;
      margin-bottom: 14px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 100%;
      padding: 10px 14px;
      border-radius: 8px;
      border: 1px solid #1e3a5f;
      background: #1e3a5f;
      color: #ffffff;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }}
    .btn:disabled {{ opacity: 0.6; cursor: not-allowed; }}
    #clerk-mount {{ margin-top: 12px; }}
  </style>
</head>
<body>
  <main class="dialog-card" data-testid="auth-dialog-card">
    <div class="brand-row">
      <img src="/ramen-logo.png" alt="ramen legal logo" width="32" height="32" />
      <h1>ramen legal</h1>
    </div>
    <p>
      Sign in to your isolated ramen legal account to activate pre-filing and pre-send reviews.
      Your session token stays strictly in memory and is never written to browser storage or cookies.
    </p>
    <div id="auth-status" class="status" data-testid="auth-dialog-status">
      Initializing secure sign-in...
    </div>
    <div id="clerk-mount"></div>
    <button id="complete-btn" type="button" class="btn" style="display:none;" data-testid="auth-dialog-complete">
      Continue to ramen legal
    </button>
  </main>

  <script>
    (function () {{
      var PUBLISHABLE_KEY = "{pk_js}";
      var FRONTEND_API = "{fapi_js}";
      var statusEl = document.getElementById("auth-status");
      var mountEl = document.getElementById("clerk-mount");
      var completeBtn = document.getElementById("complete-btn");

      var delivered = false;

      function setStatus(text) {{
        if (statusEl) statusEl.textContent = text;
      }}

      function deliverToken(jwt) {{
        if (delivered) {{
          return;
        }}
        if (!jwt || typeof jwt !== "string") {{
          setStatus("Sign-in did not return a session token. Please retry.");
          return;
        }}
        delivered = true;
        var payload = JSON.stringify({{ type: "ramen_auth_token", token: jwt }});
        if (
          typeof window.Office !== "undefined" &&
          window.Office.context &&
          window.Office.context.ui &&
          typeof window.Office.context.ui.messageParent === "function"
        ) {{
          window.Office.context.ui.messageParent(payload);
          setStatus("Signed in. Returning to your Office pane...");
          return;
        }}
        if (window.opener && typeof window.opener.postMessage === "function") {{
          window.opener.postMessage({{ type: "ramen_auth_token", token: jwt }}, window.location.origin);
          setStatus("Signed in. You may close this window.");
          window.setTimeout(function () {{ window.close(); }}, 250);
          return;
        }}
        setStatus("Signed in cleanly. Return to the ramen legal window.");
      }}

      window.__deliverHostedToken = deliverToken;

      function loadScript(src, attrs, onLoad, onError) {{
        var script = document.createElement("script");
        script.async = true;
        script.crossOrigin = "anonymous";
        if (attrs) {{
          Object.keys(attrs).forEach(function (k) {{
            script.setAttribute(k, attrs[k]);
          }});
        }}
        script.src = src;
        script.onload = onLoad;
        script.onerror = onError;
        document.head.appendChild(script);
      }}

      function bootClerkCore3() {{
        if (!window.Clerk) {{
          setStatus("Identity script loaded without Clerk runtime.");
          return;
        }}
        var uiCtor = window.__internal_ClerkUICtor;
        var loadOpts = uiCtor ? {{ ui: {{ ClerkUI: uiCtor }} }} : {{}};
        window.Clerk.load(loadOpts).then(function () {{
          if (window.Clerk.session) {{
            setStatus("Active session found. Issuing short-lived token...");
            window.Clerk.session.getToken().then(deliverToken);
            return;
          }}
          setStatus("Sign in with your ramen legal account below.");
          window.Clerk.mountSignIn(mountEl, {{
            routing: "virtual",
            fallbackRedirectUrl: window.location.href,
          }});
          window.Clerk.addListener(function (state) {{
            if (!delivered && state && state.session) {{
              state.session.getToken().then(deliverToken);
            }}
          }});
        }}).catch(function () {{
          setStatus("Unable to initialize sign-in right now. Please try again.");
        }});
      }}

      function initClerk() {{
        if (typeof window.__HOSTED_DIALOG_TEST_TOKEN__ === "string" && window.__HOSTED_DIALOG_TEST_TOKEN__) {{
          setStatus("Ready to complete sign-in.");
          completeBtn.style.display = "inline-flex";
          completeBtn.onclick = function () {{
            deliverToken(window.__HOSTED_DIALOG_TEST_TOKEN__);
          }};
          return;
        }}

        if (!PUBLISHABLE_KEY || !FRONTEND_API) {{
          setStatus("Clerk publishable key is not configured on this instance yet.");
          return;
        }}

        var uiSrc = FRONTEND_API + "/npm/@clerk/ui@1/dist/ui.browser.js";
        var jsSrc = FRONTEND_API + "/npm/@clerk/clerk-js@6/dist/clerk.browser.js";
        var onLoadError = function () {{
          setStatus("Unable to load the sign-in service. Check network connectivity.");
        }};

        loadScript(uiSrc, null, function () {{
          loadScript(
            jsSrc,
            {{ "data-clerk-publishable-key": PUBLISHABLE_KEY }},
            bootClerkCore3,
            onLoadError
          );
        }}, onLoadError);
      }}

      function startAuth() {{
        if (typeof window.Office !== "undefined" && typeof window.Office.onReady === "function") {{
          window.Office.onReady(initClerk);
        }} else {{
          initClerk();
        }}
      }}

      var params = new URLSearchParams(window.location.search);
      if (typeof window.Office === "undefined" && params.get("office") === "1") {{
        var settled = false;
        var finish = function () {{
          if (!settled) {{
            settled = true;
            startAuth();
          }}
        }};
        var timer = window.setTimeout(finish, 1800);
        var officeScript = document.createElement("script");
        officeScript.src = "https://appsforoffice.microsoft.com/lib/1/hosted/office.js";
        officeScript.async = true;
        officeScript.onload = function () {{
          window.clearTimeout(timer);
          finish();
        }};
        officeScript.onerror = function () {{
          window.clearTimeout(timer);
          finish();
        }};
        document.head.appendChild(officeScript);
      }} else {{
        startAuth();
      }}
    }})();
  </script>
</body>
</html>"""


def create_app(
    *,
    mode: str = "local",
    deployment_mode: Literal["local", "hosted"] = "local",
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    public_origin: str | None = None,
    data_dir: Path | None = None,
    web_dist: Path | None = None,
    session_token: str | None = None,
    jwt_verifier: ClerkJwksVerifier | None = None,
    clerk_publishable_key: str | None = None,
    clerk_frontend_api_url: str | None = None,
    ip_rate_limit_rpm: int = DEFAULT_HOSTED_IP_RPM,
    user_rate_limit_rpm: int = DEFAULT_HOSTED_USER_RPM,
    require_https_proxy: bool | None = None,
    extra_allowed_hosts: Iterable[str] = (),
    extra_allowed_origins: Iterable[str] = (),
    extra_frame_ancestors: Iterable[str] = (),
    monthly_limit: int = FREEMIUM_MONTHLY_LIMIT,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create configured FastAPI application for either --mode local or --mode hosted."""
    if deployment_mode not in ("local", "hosted"):
        raise ValueError("deployment_mode must be 'local' or 'hosted'")

    resolved_data_dir = data_dir
    if resolved_data_dir is None:
        env_data_dir = os.environ.get("RAMEN_LEGAL_DATA_DIR", "").strip()
        resolved_data_dir = Path(env_data_dir) if env_data_dir else DEFAULT_DATA_DIR

    resolved_public_origin = (
        public_origin
        or os.environ.get("RAMEN_PUBLIC_ORIGIN", "").strip()
        or DEFAULT_PUBLIC_ORIGIN
    )

    resolved_pk = (
        clerk_publishable_key
        if clerk_publishable_key is not None
        else os.environ.get("CLERK_PUBLISHABLE_KEY", "").strip()
    )
    resolved_fapi = (
        clerk_frontend_api_url
        if clerk_frontend_api_url is not None
        else os.environ.get("CLERK_FRONTEND_API_URL", "").strip()
    )

    token: str | None = None
    verifier: ClerkJwksVerifier | None = None
    ip_limiter: SlidingWindowRateLimiter | None = None
    user_limiter: SlidingWindowRateLimiter | None = None

    if deployment_mode == "hosted":
        verifier = jwt_verifier or ClerkJwksVerifier.from_env()
        allowed_hosts = hosted_allowed_hosts(resolved_public_origin, extra_allowed_hosts)
        allowed_origins = hosted_allowed_origins(resolved_public_origin, extra_allowed_origins)
        frame_ancestors = [resolved_public_origin, *extra_frame_ancestors]
        ip_limiter = SlidingWindowRateLimiter(max_requests=ip_rate_limit_rpm, window_seconds=60.0)
        user_limiter = SlidingWindowRateLimiter(max_requests=user_rate_limit_rpm, window_seconds=60.0)
        https_proxy_required = True if require_https_proxy is None else require_https_proxy
    else:
        token = session_token or generate_session_token()
        allowed_hosts = allowed_hosts_for(host, port, extra_allowed_hosts)
        allowed_origins = allowed_origins_for(host, port, extra_allowed_origins)
        frame_ancestors = list(extra_frame_ancestors)
        https_proxy_required = False

    service = LegalWorkbenchService(
        data_dir=resolved_data_dir,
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
    app.state.deployment_mode = deployment_mode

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
        "token": token or "",
        "deploymentMode": deployment_mode,
        "mode": mode,
        "vertical": "legal",
        "version": __version__,
        "nonAdvisoryNotice": NON_ADVISORY_NOTICE,
        "scenarios": service.public_scenarios(),
        "emailScenarios": service.public_email_scenarios(),
        "sampleDocument": MULTI_SECTION_DEMO_DOCUMENT,
        "defaultInternalDomains": list(get_configured_internal_domains()),
        "publicOrigin": resolved_public_origin if deployment_mode == "hosted" else "",
        "clerkPublishableKey": resolved_pk if deployment_mode == "hosted" else "",
        "clerkFrontendApiUrl": resolved_fapi if deployment_mode == "hosted" else "",
    }

    @app.get("/health")
    def get_health() -> dict[str, str]:
        return {
            "status": "ok",
            "mode": deployment_mode,
            "version": __version__,
        }

    @app.get("/auth/dialog", response_class=HTMLResponse)
    def serve_auth_dialog() -> HTMLResponse:
        return HTMLResponse(
            content=_render_auth_dialog_html(
                clerk_publishable_key=resolved_pk,
                clerk_frontend_api_url=resolved_fapi,
            )
        )

    @app.get("/word-addin/manifest.prod.xml")
    def serve_word_prod_manifest() -> FileResponse:
        manifest = DEFAULT_WORD_DIR / "manifest.prod.xml"
        if manifest.is_file():
            return FileResponse(path=str(manifest), media_type="application/xml")
        raise HTTPException(status_code=404, detail="Production Word manifest not found.")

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
        deployment_mode=deployment_mode,
        session_token=token,
        jwt_verifier=verifier,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        clerk_frontend_api_url=resolved_fapi if deployment_mode == "hosted" else "",
        extra_frame_ancestors=frame_ancestors,
        ip_rate_limiter=ip_limiter,
        user_rate_limiter=user_limiter,
        require_https_proxy=https_proxy_required,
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
        description="Run the ramen legal pre-filing API and unified workbench (local or hosted).",
    )
    parser.add_argument(
        "--mode",
        choices=("local", "hosted"),
        default="local",
        help="Deployment mode: 'local' (loopback + session token) or 'hosted' (0.0.0.0 + Clerk JWKS).",
    )
    eval_group = parser.add_mutually_exclusive_group()
    eval_group.add_argument(
        "--local",
        action="store_true",
        help="Use offline Layer 1 + scripted Ed25519 mock evaluator.",
    )
    eval_group.add_argument(
        "--keyed",
        action="store_true",
        help="Use live ramen__legal_workflow_invariance evaluator with process-env RAMEN_API_KEY.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind host (local defaults to 127.0.0.1; hosted defaults to 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port (local defaults to 8790; hosted reads PORT env or 8080).",
    )
    parser.add_argument(
        "--public-origin",
        default=None,
        help="Hosted public HTTPS origin (default: RAMEN_PUBLIC_ORIGIN or https://legal.ramenai.dev).",
    )
    parser.add_argument(
        "--https",
        action="store_true",
        help="Serve local TLS using --ssl-cert and --ssl-key (for local Word/Outlook sideloading).",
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
        "--allow-host",
        action="append",
        default=[],
        help="Additional Host allowlist entry (useful for local hosted smoke testing).",
    )
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="Additional Origin allowlist entry (useful for local hosted smoke testing).",
    )
    parser.add_argument(
        "--allow-missing-forwarded-proto-for-tests",
        action="store_true",
        help="Test-only flag allowing omitted X-Forwarded-Proto in local non-TLS hosted smoke tests.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Private 0o700 directory for SQLite and JSONL state (default: RAMEN_LEGAL_DATA_DIR or out/workbench_state).",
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
    deployment_mode: Literal["local", "hosted"] = args.mode

    if deployment_mode == "hosted":
        bind_host = args.host or "0.0.0.0"
        env_port = os.environ.get("PORT", "").strip()
        bind_port = args.port if args.port is not None else (int(env_port) if env_port.isdigit() else 8080)
        eval_mode = "local" if args.local else ("keyed" if (args.keyed or os.environ.get("RAMEN_API_KEY", "").strip()) else "local")
    else:
        bind_host = args.host or DEFAULT_HOST
        bind_port = args.port if args.port is not None else DEFAULT_PORT
        if not is_loopback_host(bind_host):
            raise SystemExit(
                f"Refusing non-loopback bind host {bind_host!r}; local workbench binds strictly to loopback."
            )
        eval_mode = "keyed" if args.keyed else "local"

    ssl_kwargs: dict[str, str] = {}
    scheme = "http"
    if args.https:
        cert_path, key_path = resolve_tls_paths(args)
        ssl_kwargs = {
            "ssl_certfile": str(cert_path),
            "ssl_keyfile": str(key_path),
        }
        scheme = "https"

    app = create_app(
        mode=eval_mode,
        deployment_mode=deployment_mode,
        host=bind_host,
        port=bind_port,
        public_origin=args.public_origin,
        data_dir=args.data_dir,
        require_https_proxy=(
            False
            if (deployment_mode == "hosted" and args.allow_missing_forwarded_proto_for_tests)
            else None
        ),
        extra_allowed_hosts=args.allow_host,
        extra_allowed_origins=args.allow_origin,
        extra_frame_ancestors=args.allow_frame_ancestor,
    )
    print(f"ramen legal ({deployment_mode}/{eval_mode}) listening on {scheme}://{bind_host}:{bind_port}")
    uvicorn.run(app, host=bind_host, port=bind_port, log_level="info", **ssl_kwargs)


if __name__ == "__main__":
    main()
