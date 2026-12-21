# ramen legal

Non-advisory legal-operations governance API and unified light-mode workbench built on published `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6`.

> **Non-Advisory Notice:** This software performs pre-execution legal-operations governance (citation integrity, confidentiality and ethical-wall enforcement, and client/counsel signatory authority verification). It does not provide legal advice or practice law.

## Architecture

- **`api/` (Python 3.12 via `uv`)**: Thin 5-route Vertical Workbench JSON API importing `FilingIntegrityGate`, `PrivilegeWallGate`, `BindingLegalActionGate`, `SqliteLegalLedger`, `scan_privilege_markers`, `BrainHarness`, `SqliteBlockStore`, `JsonlDecisionJournal`, and `render_shadow_report` directly from `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6` with zero duplicated core classes.
- **`web/` (React + Vite + TypeScript)**: Single editorial light-mode frontend (zero dark boxes) responsive from a `320px` Microsoft Word Task Pane up to a `1440px` desktop browser workbench, served directly from `api/server.py` on `http://127.0.0.1:8790`.
- **`tests/`**: Offline `pytest` verification covering all 5 routes, 6 curated scenarios, freeform document paste, `BrainHarness` repair loops, security guards, `0o700`/`0o600` file permissions, 0-byte privileged-text leakage, monthly UTC quota resets, and neutrality hygiene.

## Standardized 5-Route API

| Route | Purpose |
|---|---|
| `POST /api/precheck` | Sub-2 ms Layer 1 screen (`scan_privilege_markers()`, `[CITE]` placeholder check) returning categories and field paths only; zero raw text echoed. |
| `POST /api/evaluate` | Runs `FilingIntegrityGate`, `PrivilegeWallGate`, or `BindingLegalActionGate` (plus optional `BrainHarness` repair trace) in `--local` offline mock mode or `--keyed` live `ramen__legal_workflow_invariance` mode. |
| `GET /api/audit` | Returns verified SHA-256 `DecisionJournal` entries and offline Ed25519 receipt verification status. |
| `GET /api/shadow-report` | Returns `render_shadow_report()` JSON cards with zero privileged text leaks. |
| `GET /api/usage` | Tracks monthly UTC freemium evaluations (`X / 20` per month) with Enterprise upgrade CTA (`https://ramenai.dev/solutions/legal` / `mailto:contact@ramenai.dev`). |

## Security & Privacy Defaults

- Strictly binds to `127.0.0.1:8790` (rejects non-loopback hosts).
- Enforces `Host`, `Origin`, `Sec-Fetch-Site`, and `X-Workbench-Token` (`hmac.compare_digest`) guards plus a streaming `64 KB` body cap.
- Enforces `0o700` state directory and `0o600` SQLite/JSONL file permissions.
- Enforces `block_store_arguments=False` and persists zero raw privileged text.
- Zero `.env` auto-loading: `--keyed` reads `RAMEN_API_KEY` exclusively from the process environment.

## Quick Start (Milestone 1 Local Workbench)

```zsh
uv sync --python 3.12
cd web && npm install && npm run build && cd ..
uv run python -m api.server --local
```

Open `http://127.0.0.1:8790` in a browser.

## Offline Verification

```zsh
cd web && npx tsc --noEmit && npm run build && cd ..
uv run pytest -q
```
