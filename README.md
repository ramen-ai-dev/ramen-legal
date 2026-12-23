# ramen legal

Pre-filing and pre-send safety check API, Microsoft Word and Outlook add-ins, and light-mode browser workbench built on published `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6`.

> **Pre-Filing Safety Notice:** Pre-filing safety check. Flags unverified citations, confidentiality risks, and missing client authority before you file or send. Does not replace attorney judgment.

## Capabilities

- **Thin 5-Route Legal Governance API (`api/`, Python 3.12 via `uv`)**: Consumes `FilingIntegrityGate`, `PrivilegeWallGate`, `BindingLegalActionGate`, `SqliteLegalLedger`, `scan_privilege_markers`, `BrainHarness`, `SqliteBlockStore`, `JsonlDecisionJournal`, and `render_shadow_report` strictly from `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6` with zero duplicated core classes.
- **Context-Aware Local Document Intelligence (`api/doc_intel.py`, 0 Extra Cloud Calls)**: Parses numbered paragraphs, headings, defined terms, and internal cross-references locally; automatically pairs linked definition paragraphs alongside flagged operative clauses (e.g., Definitions vs. Indemnification); flags implied-privilege litigation-strategy and settlement-range language returning categories and paragraph indices only; and emits explicit three-valued document status (`Verified`, `Flagged`, `Unverified: Manual Review`).
- **Outlook Email Pre-Send Screening (`api/email_presend.py`, `outlook-addin/`)**: Inspects To/CC external recipients, mixed internal/external autocomplete risks, subject, body, and attachment names locally with zero raw email text persisted or echoed, surfacing clear lawyer verdicts (`Ready to Send`, `Review Recipient`, `Supervising Attorney Approval Required`, `Blocked: Action Needed`).
- **Citation Existence Verification (`api/citations.py`)**: Extracts case citations, U.S.C., C.F.R., and unresolved `[CITE]` placeholders locally, with opt-in live existence checks against keyless eCFR API v1 (`https://www.ecfr.gov/api/versioner/v1/`), CourtListener REST v4 (`https://www.courtlistener.com/api/rest/v4/citation-lookup/`, optional process-env `COURTLISTENER_API_TOKEN`), and GovInfo U.S. Code API (`https://api.govinfo.gov/`, optional process-env `GOVINFO_API_KEY`). Returns strict three-valued outcomes (`Verified`, `Not Found`, `Unverified`). Existence lookup confirms whether a citation resolves in public records and does not replace full subsequent-treatment or citator review.
- **Unified Light-Mode Review UI (`web/`)**: Single editorial light-mode codebase responsive from `320px` Word and Outlook Task Panes up to a `1440px` desktop browser workbench, featuring 1-click "Jump to Paragraph" highlighting, a Multi-Section Sample Brief with 5 catches, 6 document scenarios, and 3 browser-testable Email Pre-Send scenarios.

## Standardized 5-Route API

| Route | Behavior |
|---|---|
| `POST /api/precheck` | Fast local screen (`scan_privilege_markers()`, local dependency graph, implied-privilege heuristics, optional `email_context`, optional citation existence lookup); zero raw privileged text echoed. |
| `POST /api/evaluate` | Runs imported legal gates with paired cross-clause context or optional `email_context` plus optional suggested remediation trace in `--local` (offline Ed25519 mock) or `--keyed` (live `ramen__legal_workflow_invariance` at `https://api.ramenai.dev`). |
| `GET /api/audit` | Returns verified SHA-256 `DecisionJournal` entries and offline Ed25519 receipt verification status. |
| `GET /api/shadow-report` | Returns `render_shadow_report()` JSON cards with zero privileged text leaks. |
| `GET /api/usage` | Tracks monthly UTC freemium evaluations (`X / 20` per month) with Enterprise upgrade CTA (`https://ramenai.dev/solutions/legal` / `mailto:contact@ramenai.dev`). |

## Optional Process Environment Variables (Zero `.env` Auto-Loading)

| Variable | Purpose |
|---|---|
| `RAMEN_API_KEY` | Required in `--keyed` mode (and hosted production) for live `ramen__legal_workflow_invariance` evaluations on `https://api.ramenai.dev`. |
| `RAMEN_INTERNAL_DOMAINS` | Optional comma-separated list of firm internal email domains added to the default `firm.example`. |
| `COURTLISTENER_API_TOKEN` | Optional free CourtListener REST v4 token (`Authorization: Token`) for live case-law verification (graceful `Unverified` fallback when omitted). |
| `GOVINFO_API_KEY` | Optional free GovInfo API key (`X-Api-Key`) for live U.S. Code verification (graceful `Unverified` fallback when omitted). |
| `RAMEN_LEGAL_DATA_DIR` | Private `0o700` state directory for digest-only SQLite quota and audit stores (defaults to `/data` in Docker/Fly.io and `out/workbench_state` locally). |
| `RAMEN_PUBLIC_ORIGIN` | Public HTTPS origin in `--mode hosted` (default `https://legal.ramenai.dev`). |
| `CLERK_JWKS_URL` | Isolated Clerk application JWKS URL (required in `--mode hosted`, RS256 verification). |
| `CLERK_ISSUER` | Isolated Clerk JWT issuer URL (required in `--mode hosted`). |
| `CLERK_AUDIENCE` | Optional expected JWT `aud` claim in `--mode hosted`. |
| `CLERK_PUBLISHABLE_KEY` | Isolated Clerk publishable key used by `/auth/dialog` in `--mode hosted`. |
| `CLERK_FRONTEND_API_URL` | Isolated Clerk Frontend API origin used by `/auth/dialog` in `--mode hosted`. |

## Security & Privacy Defaults

- **Local Mode (`--mode local`, default):** Binds strictly to `127.0.0.1:8790`, enforces `Host`, `Origin`, `Sec-Fetch-Site`, and `X-Workbench-Token` (`hmac.compare_digest`), plus a streaming `64 KB` body cap and zero external auth UI.
- **Hosted Mode (`--mode hosted`):** Binds `0.0.0.0:$PORT`, enforces `X-Forwarded-Proto: https`, strict `Host`/`Origin`/`CSP frame-ancestors` (`https://legal.ramenai.dev` + Microsoft Office Web hosts), HSTS, per-IP and per-user rate limits (`429`), and isolated Clerk RS256 JWKS verification (`Authorization: Bearer <jwt>`) on all `/api/*` routes. Public routes are strictly `GET /health`, static UI, `GET /auth/dialog`, and static add-in assets/manifests.
- **In-Memory JWTs & Zero-Leak Storage:** Browser and Office Task Pane clients keep JWTs strictly in memory (never written to `localStorage`, `sessionStorage`, or cookies) and authenticate inside Office iframes via `Office.context.ui.displayDialogAsync("/auth/dialog?office=1")` + `messageParent(jwt)`. Server disk state uses `0o700`/`0o600` permissions, `block_store_arguments=False`, per-user `SHA-256(sub)` quota keys, and persists zero raw emails, user IDs, or privileged text.

## Quick Start (Browser Workbench)

```zsh
uv sync --python 3.12
cd web && npm install && npm run build && cd ..
uv run python -m api.server --local
```

Open `http://127.0.0.1:8790` in a browser.

## Hosted Deployment on Fly.io (`https://legal.ramenai.dev`)

Production hosting uses `Dockerfile` (multi-stage Node 24 + slim Python 3.12 non-root image) and `fly.toml` with a mounted NVMe volume at `/data` and `/health` readiness checks:

```zsh
fly apps create ramen-legal
fly volumes create ramen_legal_data --region iad --size 1
fly secrets set \
  RAMEN_API_KEY="<live-ramen-api-key>" \
  CLERK_JWKS_URL="https://<isolated-clerk-domain>/.well-known/jwks.json" \
  CLERK_ISSUER="https://<isolated-clerk-domain>" \
  CLERK_PUBLISHABLE_KEY="pk_live_<isolated-clerk-key>" \
  CLERK_FRONTEND_API_URL="https://<isolated-clerk-domain>"
fly certs add legal.ramenai.dev
fly deploy
```

Point DNS for `legal.ramenai.dev` (`A` / `AAAA` or `CNAME` from `fly certs show legal.ramenai.dev`) to Fly.io. Optional `COURTLISTENER_API_TOKEN` and `GOVINFO_API_KEY` can also be added via `fly secrets set`.

## Microsoft Word & Outlook Sideloading & AppSource Production Manifests

- **Local Development Sideloading (`https://localhost:8790`):** `word-addin/manifest.xml` and `outlook-addin/manifest.xml` share the `< 8 KB` AppSource PNG icons in `word-addin/assets/`.
- **AppSource Production Manifests (`https://legal.ramenai.dev`):** `word-addin/manifest.prod.xml` and `outlook-addin/manifest.prod.xml` carry distinct AppSource `<Id>` GUIDs so localhost dev and hosted production add-ins coexist side by side cleanly, with privacy/support wired to `https://ramenai.dev/privacy` and support contact `mailto:contact@ramenai.dev`. Regenerate anytime via:
  ```zsh
  uv run python scripts/build_manifests.py
  ```

### Local HTTPS Sideloading Setup

1. Install trusted local development certificates once:
   ```zsh
   npx office-addin-dev-certs install --days 30
   ```
2. Start the server in HTTPS mode (automatically loads `~/.office-addin-dev-certs/localhost.crt` and `localhost.key`, or pass `--ssl-cert` and `--ssl-key`):
   ```zsh
   uv run python -m api.server --local --https --host localhost
   ```
3. **Word on the Web / Desktop:** Sideload `word-addin/manifest.xml` (local) or `word-addin/manifest.prod.xml` (hosted) via **Home -> Add-ins -> Upload My Add-in** (or macOS `~/Library/Containers/com.microsoft.Word/Data/Documents/wef/`).
4. **Outlook on the Web / Desktop:** Sideload `outlook-addin/manifest.xml` (local) or `outlook-addin/manifest.prod.xml` (hosted) via **Settings -> Mail -> Customize actions / Add-ins -> Add custom add-in**.

### Outlook Requirement-Set Compatibility & Fallback

| Outlook Client | Requirement Set | Behavior |
|---|---|---|
| Outlook on the Web, new Outlook macOS/Windows, current Microsoft 365 Windows | Mailbox `1.12+` / `1.13+` | Automatic `OnMessageSend` Smart Alerts (`SendMode="SoftBlock"`): blocks severe external privilege leaks (`allowEvent: false`), prompts on recipient/authority review or local outage (`PromptUser`), plus full Compose Task Pane. |
| Legacy Outlook clients without Smart Alerts | Mailbox `1.5+` | Graceful fallback to the manual **Pre-Send Check** Compose Task Pane (`Office.context.mailbox.item`), with zero send lockouts. |

## Verification

```zsh
cd web && npx tsc --noEmit && npm run build && cd ..
uv run pytest -q
npx --yes office-addin-manifest validate word-addin/manifest.xml
npx --yes office-addin-manifest validate word-addin/manifest.prod.xml
npx --yes office-addin-manifest validate outlook-addin/manifest.xml
npx --yes office-addin-manifest validate outlook-addin/manifest.prod.xml
```
