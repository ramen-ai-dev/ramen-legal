import { useState } from "react";
import type { EvaluateResponse, HostKind } from "../types/workbench";
import { downloadComplianceDossier, insertOrCopyComplianceStamp } from "../lib/hostAdapter";

interface GovernanceTraceViewProps {
  host: HostKind;
  evaluation: EvaluateResponse | null;
  onJumpToWorkflow: () => void;
}

export function GovernanceTraceView({
  host,
  evaluation,
  onJumpToWorkflow,
}: GovernanceTraceViewProps) {
  const [stampFeedback, setStampFeedback] = useState<string | null>(null);
  const [showRawCert, setShowRawCert] = useState(false);

  if (!evaluation) {
    return (
      <section className="panel" data-testid="view-governance">
        <div className="empty-state">
          <p style={{ marginTop: 0 }}>
            No governance evaluation has been executed in this session yet.
          </p>
          <button type="button" className="btn btn-primary" onClick={onJumpToWorkflow}>
            Select a Scenario or Paste Document Text
          </button>
        </div>
      </section>
    );
  }

  const handleStamp = async () => {
    const msg = await insertOrCopyComplianceStamp(evaluation.compliance_stamp);
    setStampFeedback(msg);
  };

  return (
    <div className="split-grid" data-testid="view-governance">
      <section className="panel" aria-label="Governance verdict and statutory anchors">
        <div className="panel-header">
          <h2 className="panel-title">Live Governance Verdict</h2>
          <span className={`verdict-badge large verdict-${evaluation.verdict}`} data-testid="verdict-badge">
            {evaluation.verdict}
          </span>
        </div>

        <div className="metric-row">
          <div className="metric-box">
            <span className="metric-label">Decision Status</span>
            <span className="metric-value">{evaluation.decision_status}</span>
          </div>
          <div className="metric-box">
            <span className="metric-label">Enforcement Layer</span>
            <span className="metric-value">
              {evaluation.layer ? `Layer ${evaluation.layer}` : "Pre-Gate"}
            </span>
          </div>
          <div className="metric-box">
            <span className="metric-label">Gate Latency</span>
            <span className="metric-value">{evaluation.latency_ms.toFixed(2)} ms</span>
          </div>
        </div>

        <div className="light-well">
          <h3 className="well-title">Statutory &amp; Ethical Anchors</h3>
          <div className="anchor-list">
            {evaluation.statutory_anchors.map((anchor) => (
              <span key={anchor} className="anchor-pill">
                {anchor}
              </span>
            ))}
          </div>
        </div>

        <div className="light-well">
          <h3 className="well-title">Steering Directive &amp; Findings</h3>
          <div className="steering-box">
            {evaluation.steering ||
              evaluation.reason ||
              "Action satisfied pre-execution legal-operations controls and cleared with verified cryptographic receipt."}
          </div>
          {evaluation.findings.length > 0 && (
            <div className="mono-block">Findings: {evaluation.findings.join(", ")}</div>
          )}
        </div>

        <div className="light-well">
          <h3 className="well-title">Compliance Verification Stamp &amp; Dossier</h3>
          <div className="mono-block">{evaluation.compliance_stamp}</div>
          <div className="action-bar" style={{ marginTop: 10 }}>
            <button
              type="button"
              className="btn btn-primary btn-compact"
              data-testid="btn-insert-stamp"
              onClick={handleStamp}
            >
              {host === "word" ? "Insert Stamp Into Word" : "Copy Verification Stamp"}
            </button>
            <button
              type="button"
              className="btn btn-compact"
              data-testid="btn-download-dossier"
              onClick={() => downloadComplianceDossier(evaluation)}
            >
              Download JSON Dossier
            </button>
          </div>
          {stampFeedback && <div className="alert-info">{stampFeedback}</div>}
        </div>
      </section>

      <section className="panel" aria-label="Schema V5 Ed25519 certificate and BrainHarness trace">
        <div className="panel-header">
          <h2 className="panel-title">Schema V5 Ed25519 Certificate</h2>
          <span
            className={`verdict-badge ${evaluation.receipt_verified ? "verdict-ALLOW" : "verdict-HOLD"}`}
          >
            {evaluation.receipt_verified ? "Ed25519 Verified" : "Layer 1 Local Hold"}
          </span>
        </div>

        <div className="kv-grid">
          <div className="kv-item">
            <span className="kv-key">Request ID</span>
            <span className="kv-val">{evaluation.request_id}</span>
          </div>
          <div className="kv-item">
            <span className="kv-key">Bundle ID</span>
            <span className="kv-val">{evaluation.bundle_id}</span>
          </div>
          <div className="kv-item">
            <span className="kv-key">Receipt ID</span>
            <span className="kv-val">{evaluation.receipt_id ?? "none (halted at Layer 1)"}</span>
          </div>
          <div className="kv-item">
            <span className="kv-key">Journal Sequence</span>
            <span className="kv-val">
              {evaluation.journal_seq !== null ? `#${evaluation.journal_seq}` : "n/a"}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-key">Payload SHA-256</span>
            <span className="kv-val">{evaluation.payload_hash ?? "n/a"}</span>
          </div>
          <div className="kv-item">
            <span className="kv-key">Signing Key ID</span>
            <span className="kv-val">{evaluation.certificate?.kid ?? "local-layer-1"}</span>
          </div>
        </div>

        {evaluation.certificate && (
          <div className="light-well">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <h3 className="well-title" style={{ margin: 0 }}>
                Signed Envelope (Schema V{evaluation.certificate.schema_version})
              </h3>
              <button
                type="button"
                className="btn btn-compact"
                onClick={() => setShowRawCert((prev) => !prev)}
              >
                {showRawCert ? "Hide Envelope" : "Inspect Envelope"}
              </button>
            </div>
            {showRawCert && (
              <pre className="mono-block">
                {JSON.stringify(evaluation.certificate, null, 2)}
              </pre>
            )}
          </div>
        )}

        <div className="light-well" style={{ marginTop: 14 }}>
          <h3 className="well-title">BrainHarness Repair Trace</h3>
          {evaluation.repair_trace ? (
            <div data-testid="repair-trace">
              <div className="kv-grid" style={{ marginBottom: 10 }}>
                <div className="kv-item">
                  <span className="kv-key">Run Status</span>
                  <span className="kv-val">{evaluation.repair_trace.status}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Repair Loops / Turns</span>
                  <span className="kv-val">
                    {evaluation.repair_trace.repair_loops} loops / {evaluation.repair_trace.turns} turns
                  </span>
                </div>
              </div>
              <div className="trace-list">
                {evaluation.repair_trace.steps.map((step) => (
                  <div key={step.step} className="trace-step">
                    <div className="trace-step-head">
                      <strong>
                        Step {step.step}: {step.phase.replace(/_/g, " ")}
                      </strong>
                      <span className={`verdict-badge verdict-${step.verdict}`}>
                        {step.verdict}
                      </span>
                    </div>
                    <div className="kv-val" style={{ marginBottom: 4 }}>
                      code={step.code}
                      {step.receipt_id ? ` | receipt=${step.receipt_id}` : ""}
                    </div>
                    {step.steering && <div className="scenario-summary">{step.steering}</div>}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="scenario-summary" style={{ margin: 0 }}>
              Enable &quot;Include BrainHarness repair trace&quot; in Workflow &amp; Pre-Check to
              inspect automated multi-turn remediation and digest-only checkpoints.
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
