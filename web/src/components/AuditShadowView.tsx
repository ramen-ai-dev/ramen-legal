import type { AuditResponse, ShadowReportResponse } from "../types/workbench";

interface AuditShadowViewProps {
  audit: AuditResponse | null;
  shadow: ShadowReportResponse | null;
  loading: boolean;
  onRefresh: () => void;
}

export function AuditShadowView({
  audit,
  shadow,
  loading,
  onRefresh,
}: AuditShadowViewProps) {
  return (
    <div className="split-grid" data-testid="view-audit">
      <section className="panel" aria-label="Tamper-evident SHA-256 decision journal">
        <div className="panel-header">
          <h2 className="panel-title">SHA-256 Decision Journal</h2>
          <button type="button" className="btn btn-compact" disabled={loading} onClick={onRefresh}>
            Refresh
          </button>
        </div>

        {audit ? (
          <>
            <div className="metric-row">
              <div className="metric-box">
                <span className="metric-label">Hash Chain</span>
                <span className="metric-value">
                  {audit.chain.valid ? "VERIFIED" : "BROKEN"}
                </span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Journal Entries</span>
                <span className="metric-value">{audit.chain.entry_count}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Offline Ed25519 OK</span>
                <span className="metric-value">{audit.chain.verified_ed25519_receipts}</span>
              </div>
            </div>

            <div className="kv-item" style={{ marginBottom: 12 }}>
              <span className="kv-key">Chain Head SHA-256</span>
              <span className="kv-val">{audit.chain.head_hash}</span>
            </div>

            {audit.entries.length === 0 ? (
              <div className="empty-state">
                No journal entries recorded yet. Evaluate a scenario to append tamper-evident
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
                        #{entry.seq} {entry.component ?? "legal-gate"} ({entry.event})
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
                        {entry.offline_ed25519_status === "verified"
                          ? "Ed25519 Verified"
                          : entry.outcome ?? "recorded"}
                      </span>
                    </div>
                    <div className="kv-grid">
                      <div className="kv-item">
                        <span className="kv-key">Request ID</span>
                        <span className="kv-val">{entry.request_id ?? "n/a"}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-key">Receipt ID</span>
                        <span className="kv-val">{entry.receipt_id ?? "layer-1-hold"}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-key">Entry Hash</span>
                        <span className="kv-val">{entry.entry_hash ?? "n/a"}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-key">Timestamp</span>
                        <span className="kv-val">{entry.ts ?? "n/a"}</span>
                      </div>
                    </div>
                    {entry.findings.length > 0 && (
                      <div className="mono-block">Findings: {entry.findings.join(", ")}</div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="empty-state">Loading tamper-evident audit ledger...</div>
        )}
      </section>

      <section className="panel" aria-label="Shadow report governance cards">
        <div className="panel-header">
          <h2 className="panel-title">Shadow Report Cards</h2>
          <span className="panel-meta">0 privileged text leaks</span>
        </div>

        {shadow ? (
          <>
            <div className="metric-row">
              <div className="metric-box">
                <span className="metric-label">Total Blocks</span>
                <span className="metric-value">{shadow.report.totals.occurrences}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Distinct Classes</span>
                <span className="metric-value">{shadow.report.totals.distinct_classes}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Layer 1 Holds</span>
                <span className="metric-value">
                  {shadow.report.by_layer.layer_1_local_holds.occurrences}
                </span>
              </div>
            </div>

            {shadow.cards.length === 0 ? (
              <div className="empty-state">
                No blocked findings recorded yet. Run a BLOCK or HOLD scenario to populate
                deduplicated shadow report cards.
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
                        #{card.rank} {card.finding}
                      </strong>
                      <span className="verdict-badge verdict-BLOCK">
                        {card.occurrences}x | Layer {card.layer}
                      </span>
                    </div>
                    <div className="kv-val" style={{ marginBottom: 6 }}>
                      tool={card.tool_name ?? "unknown"} | bundle={card.bundle_id ?? "legal"}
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
          <div className="empty-state">Loading shadow report cards...</div>
        )}
      </section>
    </div>
  );
}
