# ramen legal

Pre-filing safety check and legal document review API, Microsoft Word add-in, and light-mode browser workbench built on published `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6`.

> **Pre-Filing Safety Notice:** Pre-filing safety check. Flags unverified citations, confidentiality risks, and missing client authority before you file or send. Does not replace attorney judgment.

## Capabilities

- **Thin 5-Route Legal Governance API (`api/`, Python 3.12 via `uv`)**: Consumes `FilingIntegrityGate`, `PrivilegeWallGate`, `BindingLegalActionGate`, `SqliteLegalLedger`, `scan_privilege_markers`, `BrainHarness`, `SqliteBlockStore`, `JsonlDecisionJournal`, and `render_shadow_report` strictly from `ramen-foundry==0.7.0` and `ramen-ai-core==0.3.6` with zero duplicated core classes.
- **Context-Aware Local Document Intelligence (`api/doc_intel.py`, 0 Extra Cloud Calls)**: Parses numbered paragraphs, headings, defined terms, and internal cross-references locally; automatically pairs linked definition paragraphs alongside flagged operative clauses (e.g., Definitions vs. Indemnification); flags implied-privilege litigation-strategy and settlement-range language returning categories and paragraph indices only; and emits explicit three-valued document status (`Verified`, `Flagged`, `Unverified: Manual Review`).
- **Automatic Keyless Citation Verification (`api/citations.py`)**: Extracts case citations, U.S.C., C.F.R., and unresolved `[CITE]` placeholders locally, with opt-in live existence verification against keyless CourtListener REST v4 (`https://www.courtlistener.com/api/rest/v4/citation-lookup/`) and eCFR API v1 (`https://www.ecfr.gov/api/versioner/v1/`) returning strict three-valued outcomes (`Verified`, `Not Found`, `Unverified`). Existence lookup confirms whether a citation resolves in public records and does not replace full subsequent-treatment or citator review.
- **Unified Light-Mode Review UI (`web/`) & Word Add-In (`word-addin/manifest.xml`)**: Single editorial light-mode codebase responsive from a `320px` Microsoft Word Task Pane up to a `1440px` desktop browser workbench, featuring 1-click "Jump to Paragraph" highlighting, an embedded Multi-Section Sample Brief with 5 test catches, 6 curated matter scenarios, priority-ordered verdicts, and an expandable verification certificate panel.

## Standardized 5-Route API

| Route | Behavior |
|---|---|
| `POST /api/precheck` | Fast local screen (`scan_privilege_markers()`, local dependency graph, implied-privilege heuristics, optional citation existence lookup); zero raw privileged text echoed. |
| `POST /api/evaluate` | Runs imported legal gates with paired cross-clause context and optional suggested remediation trace in `--local` (offline Ed25519 mock) or `--keyed` (live `ramen__legal_workflow_invariance` at `https://api.ramenai.dev`). |
| `GET /api/audit` | Returns verified SHA-256 `DecisionJournal` entries and offline Ed25519 receipt verification status. |
| `GET /api/shadow-report` | Returns `render_shadow_report()` JSON cards with zero privileged text leaks. |
| `GET /api/usage` | Tracks monthly UTC freemium evaluations (`X / 20` per month) with Enterprise upgrade CTA (`https://ramenai.dev/solutions/legal` / `mailto:contact@ramenai.dev`). |

## Security & Privacy Defaults

- Binds strictly to `127.0.0.1:8790` (rejects non-loopback hosts).
- Enforces `Host`, `Origin`, `Sec-Fetch-Site`, and `X-Workbench-Token` (`hmac.compare_digest`) guards plus a streaming `64 KB` body cap.
- Enforces `0o700` state directory and `0o600` SQLite/JSONL file permissions.
- Enforces `block_store_arguments=False` and persists zero raw privileged text.
- Zero `.env` auto-loading: `--keyed` reads `RAMEN_API_KEY` exclusively from the process environment.

## Quick Start (Browser Workbench)

```zsh
uv sync --python 3.12
cd web && npm install && npm run build && cd ..
uv run python -m api.server --local
```

Open `http://127.0.0.1:8790` in a browser.

## Microsoft Word Sideloading (HTTPS Localhost)

Microsoft Word requires HTTPS for local task pane sideloading (`word-addin/manifest.xml` points to `https://localhost:8790/` and `word-addin/assets/icon-{16,32,64,80,128}.png`):

1. Install trusted local development certificates once:
   ```zsh
   npx office-addin-dev-certs install --days 30
   ```
2. Run a local HTTPS proxy (or uvicorn with `--ssl-keyfile ~/.office-addin-dev-certs/localhost.key --ssl-certfile ~/.office-addin-dev-certs/localhost.crt`) serving `https://localhost:8790`.
3. Sideload `word-addin/manifest.xml` in Word on macOS (`~/Library/Containers/com.microsoft.Word/Data/Documents/wef/`), Word on Windows, or Word on the Web (**Home -> Add-ins -> Upload My Add-in**).

## Verification

```zsh
cd web && npx tsc --noEmit && npm run build && cd ..
uv run pytest -q
```
