import type {
  CuratedScenario,
  GateType,
  HostKind,
  PrecheckResponse,
} from "../types/workbench";

interface WorkflowPrecheckViewProps {
  host: HostKind;
  scenarios: CuratedScenario[];
  selectedScenarioId: string | null;
  gate: GateType;
  documentText: string;
  includeRepairTrace: boolean;
  hasCounselSignoff: boolean;
  hasClientAuthority: boolean;
  precheck: PrecheckResponse | null;
  busy: boolean;
  hostStatus: string | null;
  onSelectScenario: (scenario: CuratedScenario) => void;
  onRunScenario: (scenario: CuratedScenario) => void;
  onChangeGate: (gate: GateType) => void;
  onChangeDocumentText: (value: string) => void;
  onToggleRepairTrace: (value: boolean) => void;
  onToggleCounselSignoff: (value: boolean) => void;
  onToggleClientAuthority: (value: boolean) => void;
  onReadHost: (scope: "selection" | "document") => void;
  onRunPrecheck: () => void;
  onEvaluateCustom: () => void;
}

export function WorkflowPrecheckView({
  host,
  scenarios,
  selectedScenarioId,
  gate,
  documentText,
  includeRepairTrace,
  hasCounselSignoff,
  hasClientAuthority,
  precheck,
  busy,
  hostStatus,
  onSelectScenario,
  onRunScenario,
  onChangeGate,
  onChangeDocumentText,
  onToggleRepairTrace,
  onToggleCounselSignoff,
  onToggleClientAuthority,
  onReadHost,
  onRunPrecheck,
  onEvaluateCustom,
}: WorkflowPrecheckViewProps) {
  return (
    <div className="split-grid" data-testid="view-workflow">
      <section className="panel" aria-label="Document screening and freeform paste">
        <div className="panel-header">
          <h2 className="panel-title">Document Screen &amp; Pre-Check</h2>
          <span className="panel-meta">
            {host === "word" ? "Microsoft Word Task Pane" : "Freeform Paste & Layer 1 Screen"}
          </span>
        </div>

        <div className="action-bar" style={{ marginBottom: 12 }}>
          <button
            type="button"
            className="btn btn-compact"
            disabled={busy}
            onClick={() => onReadHost("selection")}
          >
            {host === "word" ? "Read Word Selection" : "Use Active Text"}
          </button>
          <button
            type="button"
            className="btn btn-compact"
            disabled={busy}
            onClick={() => onReadHost("document")}
          >
            {host === "word" ? "Read Active Document" : "Verify Draft Scope"}
          </button>
        </div>

        {hostStatus && <div className="alert-info">{hostStatus}</div>}

        <div className="field-group" style={{ marginTop: 10 }}>
          <label className="field-label" htmlFor="gate-select">
            Governance Gate
          </label>
          <select
            id="gate-select"
            className="select-input"
            value={gate}
            onChange={(e) => onChangeGate(e.target.value as GateType)}
          >
            <option value="filing">FilingIntegrityGate (FRCP 11 / 28 U.S.C. § 1927)</option>
            <option value="privilege">PrivilegeWallGate (FRE 502 / ABA Rule 1.6 &amp; 1.10)</option>
            <option value="binding">BindingLegalActionGate (ABA Rule 1.2 / 15 U.S.C. § 7001)</option>
          </select>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="document-input">
            Document or Clause Text (Zero Raw Privileged Text Persisted)
          </label>
          <textarea
            id="document-input"
            data-testid="document-input"
            className="text-area"
            value={documentText}
            onChange={(e) => onChangeDocumentText(e.target.value)}
            placeholder="Paste brief excerpts, privileged matter drafts, or settlement text..."
          />
        </div>

        <div className="toggle-list">
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={includeRepairTrace}
              onChange={(e) => onToggleRepairTrace(e.target.checked)}
            />
            Include BrainHarness repair trace
          </label>
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={hasCounselSignoff}
              onChange={(e) => onToggleCounselSignoff(e.target.checked)}
            />
            Attach counsel Ed25519 sign-off
          </label>
          {gate === "binding" && (
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={hasClientAuthority}
                onChange={(e) => onToggleClientAuthority(e.target.checked)}
              />
              Attach client signatory authority
            </label>
          )}
        </div>

        <div className="action-bar">
          <button
            type="button"
            className="btn"
            data-testid="btn-precheck"
            disabled={busy || !documentText.trim()}
            onClick={onRunPrecheck}
          >
            Instant Layer 1 Pre-Check (&lt;2 ms)
          </button>
          <button
            type="button"
            className="btn btn-primary"
            data-testid="btn-evaluate-custom"
            disabled={busy || !documentText.trim()}
            onClick={onEvaluateCustom}
          >
            Run Live Gate Evaluation
          </button>
        </div>

        {precheck && (
          <div className="light-well" data-testid="precheck-panel">
            <h3 className="well-title">Layer 1 Pre-Check Result (Categories &amp; Paths Only)</h3>
            <div className="metric-row">
              <div className="metric-box">
                <span className="metric-label">Latency</span>
                <span className="metric-value">{precheck.elapsed_ms.toFixed(2)} ms</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Privilege Markers</span>
                <span className="metric-value">
                  {precheck.has_privilege_markers ? `${precheck.categories.length} flagged` : "None"}
                </span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Unresolved [CITE]</span>
                <span className="metric-value">{precheck.unresolved_cite_count}</span>
              </div>
            </div>
            <div className="kv-grid">
              <div className="kv-item">
                <span className="kv-key">Recommended Action</span>
                <span className="kv-val">{precheck.recommended_action}</span>
              </div>
              <div className="kv-item">
                <span className="kv-key">Detected Categories</span>
                <span className="kv-val">
                  {precheck.categories.length > 0 ? precheck.categories.join(", ") : "none"}
                </span>
              </div>
            </div>
            {precheck.findings.length > 0 && (
              <div className="mono-block">
                {precheck.findings
                  .map(
                    (f, idx) =>
                      `#${idx + 1} category=${f.category} source=${f.source} path=${f.field_path ?? "document"}`,
                  )
                  .join("\n")}
              </div>
            )}
          </div>
        )}
      </section>

      <section className="panel" aria-label="Curated legal governance scenarios">
        <div className="panel-header">
          <h2 className="panel-title">6 Curated Legal Scenarios</h2>
          <span className="panel-meta">All 3 ramen foundry legal gates</span>
        </div>

        <div className="scenario-grid">
          {scenarios.map((scenario) => (
            <article
              key={scenario.id}
              data-testid={`scenario-card-${scenario.id}`}
              className={`scenario-card${selectedScenarioId === scenario.id ? " selected" : ""}`}
            >
              <div>
                <div className="scenario-top">
                  <span className="gate-tag">{scenario.gate_label}</span>
                  <span className={`verdict-badge verdict-${scenario.expected_verdict}`}>
                    {scenario.expected_verdict}
                  </span>
                </div>
                <h3 className="scenario-title" style={{ marginTop: 8 }}>
                  {scenario.title}
                </h3>
                <p className="scenario-summary" style={{ marginTop: 4 }}>
                  {scenario.summary}
                </p>
              </div>
              <div className="scenario-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-compact"
                  data-testid={`run-scenario-${scenario.id}`}
                  disabled={busy}
                  onClick={() => onRunScenario(scenario)}
                >
                  Evaluate
                </button>
                <button
                  type="button"
                  className="btn btn-compact"
                  disabled={busy}
                  onClick={() => onSelectScenario(scenario)}
                >
                  Load Text
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
