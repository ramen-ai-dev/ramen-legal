import type { AuditResponse, ShadowReportResponse } from "../types/workbench";

interface AuditShadowViewProps {
  audit: AuditResponse | null;
  shadow: ShadowReportResponse | null;
  loading: boolean;
  onRefresh: () => void;
}

function humanOutcomeLabel(outcome: string | null, edStatus: string): string {
  if (edStatus === "verified") return "Signed Certificate Verified";
  if (edStatus === "failed") return "Signature Mismatch";
  const upper = (outcome ?? "").toUpperCase();
  if (upper.includes("EXECUTED") || upper === "ALLOW") return "Ready for Review";
  if (upper.includes("BLOCK") || upper.includes("HOLD")) return "Flagged";
  return "Recorded";
}

function humanComponentLabel(component: string | null): string {
  const lower = (component ?? "").toLowerCase();
  if (lower.includes("filing")) return "Court Filing Review";
  if (lower.includes("privilege")) return "Confidentiality & Ethical Wall";
  if (lower.includes("binding")) return "Settlement & Signatory Authority";
  return "Pre-Filing Review";
}

export function AuditShadowView({
  audit,
  shadow,
  loading,
  onRefresh,
}: AuditShadowViewProps) {
  return (
    <div className="split-grid" data-testid="view-record">
      <section className="panel" aria-label="Tamper-evident compliance log">
        <div className="panel-header">
          <h2 className="panel-title">Tamper-Evident Review Log</h2>
          <button type="button" className="btn btn-compact" disabled={loading} onClick={onRefresh}>
            Refresh
          </button>
        </div>

        {audit ? (
          <>
            <div className="metric-row">
              <div className="metric-box">
                <span className="metric-label">Record Integrity</span>
                <span className="metric-value">
                  {audit.chain.valid ? "Verified" : "Attention Needed"}
                </span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Logged Checks</span>
                <span className="metric-value">{audit.chain.entry_count}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Signed Certificates</span>
                <span className="metric-value">{audit.chain.verified_ed25519_receipts}</span>
              </div>
            </div>

            <div className="kv-item" style={{ marginBottom: 12 }}>
              <span className="kv-key">Latest Tamper-Evident Digest</span>
              <span className="kv-val">{audit.chain.head_hash}</span>
            </div>

            {audit.entries.length === 0 ? (
              <div className="empty-state">
                No checks have been recorded yet. Run a document check to append tamper-evident
                records.
              </div>
            ) : (
              <div className="card-stack">
                {audit.entries.slice(0, 15).map((entry) => (
                  <article
                    key={`${entry.seq}-${entry.entry_hash}`}
                    className="audit-row"
                    data-testid="audit-entry"
                  >
                    <div className="audit-row-top">
                      <strong>
                        #{entry.seq} {humanComponentLabel(entry.component)}
                      </strong>
                      <span
                        className={`verdict-badge ${
                          entry.offline_ed25519_status === "verified"
                            ? "verdict-ALLOW"
                            : entry.offline_ed25519_status === "failed"
                              ? "verdict-BLOCK"
                              : "verdict-HOLD"
                        }`}
                      >
                        {humanOutcomeLabel(entry.outcome, entry.offline_ed25519_status)}
                      </span>
                    </div>
                    <div className="kv-grid">
                      <div className="kv-item">
                        <span className="kv-key">Check ID</span>
                        <span className="kv-val">{entry.request_id ?? "n/a"}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-key">Timestamp</span>
                        <span className="kv-val">{entry.ts ?? "n/a"}</span>
                      </div>
                    </div>
                    {entry.statutory_anchors.length > 0 && (
                      <div className="anchor-list" style={{ marginTop: 8 }}>
                        {entry.statutory_anchors.map((a) => (
                          <span key={a} className="anchor-pill">
                            {a}
                          </span>
                        ))}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="empty-state">Loading compliance log...</div>
        )}
      </section>

      <section className="panel" aria-label="Recurring pre-filing risk summary">
        <div className="panel-header">
          <h2 className="panel-title">Recurring Risk Summary</h2>
          <span className="panel-meta">Zero confidential text stored</span>
        </div>

        {shadow ? (
          <>
            <div className="metric-row">
              <div className="metric-box">
                <span className="metric-label">Total Flags</span>
                <span className="metric-value">{shadow.report.totals.occurrences}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Distinct Risk Types</span>
                <span className="metric-value">{shadow.report.totals.distinct_classes}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Local Holds</span>
                <span className="metric-value">
                  {shadow.report.by_layer.layer_1_local_holds.occurrences}
                </span>
              </div>
            </div>

            {shadow.cards.length === 0 ? (
              <div className="empty-state">
                No flagged risks recorded yet. Run a check on a sample brief or draft to populate
                the risk summary.
              </div>
            ) : (
              <div className="card-stack">
                {shadow.cards.map((card) => (
                  <article
                    key={`${card.rank}-${card.finding}`}
                    className="audit-row"
                    data-testid="shadow-card"
                  >
                    <div className="audit-row-top">
                      <strong>
                        #{card.rank} {card.finding.replace(/_/g, " ")}
                      </strong>
                      <span className="verdict-badge verdict-BLOCK">{card.occurrences} flagged</span>
                    </div>
                    {card.statutory_anchors.length > 0 && (
                      <div className="anchor-list" style={{ marginBottom: 6 }}>
                        {card.statutory_anchors.map((a) => (
                          <span key={a} className="anchor-pill">
                            {a}
                          </span>
                        ))}
                      </div>
                    )}
                    {card.steering_directive && (
                      <p className="scenario-summary" style={{ margin: 0 }}>
                        {card.steering_directive}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="empty-state">Loading risk summary...</div>
        )}
      </section>
    </div>
  );
}
