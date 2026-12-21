import { useState } from "react";
import type { CitationStatus, DocumentStatus, EvaluateResponse, HostKind } from "../types/workbench";
import { downloadComplianceDossier, insertOrCopyComplianceStamp } from "../lib/hostAdapter";

interface GovernanceTraceViewProps {
  host: HostKind;
  evaluation: EvaluateResponse | null;
  onJumpToReview: () => void;
  onJumpToParagraph: (paragraphIndex: number, pairedParagraphs?: number[], note?: string) => void;
}

function documentStatusClass(status: DocumentStatus): string {
  if (status === "Verified") return "status-Verified";
  if (status === "Flagged") return "status-Flagged";
  return "status-Unverified";
}

function citationStatusClass(status: CitationStatus): string {
  if (status === "Verified") return "status-Verified";
  if (status === "Not Found") return "status-NotFound";
  return "status-Unverified";
}

export function GovernanceTraceView({
  host,
  evaluation,
  onJumpToReview,
  onJumpToParagraph,
}: GovernanceTraceViewProps) {
  const [stampFeedback, setStampFeedback] = useState<string | null>(null);
  const [showCertificate, setShowCertificate] = useState(false);

  if (!evaluation) {
    return (
      <section className="panel" data-testid="view-findings">
        <div className="empty-state">
          <p style={{ marginTop: 0 }}>
            Run a full document check to see whether your draft is ready to file or send.
          </p>
          <button type="button" className="btn btn-primary" onClick={onJumpToReview}>
            Return to Document Review
          </button>
        </div>
      </section>
    );
  }

  const handleStamp = async () => {
    const msg = await insertOrCopyComplianceStamp(evaluation.compliance_stamp);
    setStampFeedback(msg);
  };

  const isEmailCheck = Boolean(evaluation.email_presend);

  const verdictQuestionAnswer =
    evaluation.verdict === "BLOCK"
      ? isEmailCheck
        ? "Do not send this email until the confidentiality or recipient issues below are resolved."
        : "Do not file or send until the items below are resolved."
      : evaluation.verdict === "HOLD"
        ? evaluation.verdict_label === "Review Recipient"
          ? "Mixed internal and external recipients detected; verify every recipient before sending."
          : "Supervising attorney or client approval is required before proceeding."
        : isEmailCheck
          ? "No blocking pre-send issues were found; verify recipients and proceed when ready."
          : "No blocking compliance issues were found; attorney review still applies.";

  return (
    <div className="split-grid" data-testid="view-findings">
      <section className="panel" aria-label="Pre-filing decision and findings">
        <div className={`decision-callout verdict-${evaluation.verdict}`}>
          <p className="decision-question">
            {isEmailCheck ? "Is this email safe to send?" : "Is this safe to file or send?"}
          </p>
          <div className="audit-row-top" style={{ marginBottom: 4 }}>
            <h2 className="decision-headline" data-testid="verdict-badge">
              {evaluation.verdict_label}
            </h2>
            <span className={`verdict-badge ${documentStatusClass(evaluation.document_status)}`}>
              {evaluation.document_status}
            </span>
          </div>
          <p className="scenario-summary" style={{ margin: 0 }}>
            {verdictQuestionAnswer}
          </p>
        </div>

        {evaluation.email_presend && (
          <div className="metric-row" style={{ marginBottom: 12 }}>
            <div className="metric-box">
              <span className="metric-label">External Recipients</span>
              <span className="metric-value">
                {evaluation.email_presend.external_recipient_count}
              </span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Internal Recipients</span>
              <span className="metric-value">
                {evaluation.email_presend.internal_recipient_count}
              </span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Flagged Attachments</span>
              <span className="metric-value">
                {evaluation.email_presend.privileged_attachment_count}
              </span>
            </div>
          </div>
        )}

        <div className="light-well" style={{ marginTop: 0 }}>
          <h3 className="well-title">Applicable Rules &amp; Standards</h3>
          <div className="anchor-list">
            {evaluation.statutory_anchors.map((anchor) => (
              <span key={anchor} className="anchor-pill">
                {anchor}
              </span>
            ))}
          </div>
        </div>

        <div className="light-well">
          <h3 className="well-title">What Is Wrong &amp; What To Do Next</h3>
          {evaluation.issues.length > 0 ? (
            <div className="issue-list">
              {evaluation.issues.map((issue) => (
                <article key={issue.id} className={`issue-card sev-${issue.severity}`}>
                  <div className="issue-head">
                    <h4 className="issue-title">{issue.title}</h4>
                    <span
                      className={`verdict-badge ${
                        issue.severity === "block"
                          ? "verdict-BLOCK"
                          : issue.severity === "review"
                            ? "verdict-HOLD"
                            : "status-Unverified"
                      }`}
                    >
                      {issue.category}
                    </span>
                  </div>
                  <p className="issue-detail">
                    <strong>What is wrong:</strong> {issue.what_is_wrong}
                  </p>
                  <p className="issue-next">
                    <strong>Next step:</strong> {issue.what_to_do_next}
                  </p>
                  {issue.paragraph_index !== null && (
                    <div className="action-bar" style={{ marginTop: 8 }}>
                      <button
                        type="button"
                        className="btn btn-compact"
                        data-testid={`finding-jump-${issue.paragraph_index}`}
                        onClick={() =>
                          onJumpToParagraph(
                            issue.paragraph_index!,
                            issue.paired_paragraphs,
                            `${issue.title}: ${issue.what_to_do_next}`,
                          )
                        }
                      >
                        {issue.paired_paragraphs.length >= 2
                          ? `Jump to Paragraphs ${issue.paired_paragraphs.join(" & ")}`
                          : `Jump to Paragraph ${issue.paragraph_index}`}
                      </button>
                    </div>
                  )}
                </article>
              ))}
            </div>
          ) : (
            <p className="scenario-summary" style={{ margin: 0 }}>
              {evaluation.steering ||
                evaluation.reason ||
                "All checked citations, confidentiality controls, and approvals cleared pre-filing review."}
            </p>
          )}
        </div>

        {evaluation.citation_report.citations.length > 0 && (
          <div className="light-well">
            <h3 className="well-title">Citation Verification Results</h3>
            <div className="card-stack">
              {evaluation.citation_report.citations.map((cit) => (
                <div
                  key={`${cit.paragraph_index}-${cit.citation}`}
                  className="audit-row"
                  style={{ background: "#ffffff" }}
                >
                  <div className="audit-row-top">
                    <strong>
                      {cit.citation} ({cit.section_ref})
                    </strong>
                    <span className={`verdict-badge ${citationStatusClass(cit.status)}`}>
                      {cit.status}
                    </span>
                  </div>
                  <p className="scenario-summary" style={{ margin: 0 }}>
                    {cit.detail}{" "}
                    {cit.url && (
                      <a href={cit.url} target="_blank" rel="noreferrer">
                        View source
                      </a>
                    )}
                  </p>
                </div>
              ))}
            </div>
            <p className="citation-disclaimer">{evaluation.citation_report.disclaimer}</p>
          </div>
        )}
      </section>

      <section className="panel" aria-label="Suggested fixes, verification stamp, and certificate">
        <div className="panel-header">
          <h2 className="panel-title">Actions &amp; Suggested Fixes</h2>
          <span
            className={`verdict-badge ${evaluation.receipt_verified ? "verdict-ALLOW" : "verdict-HOLD"}`}
          >
            {evaluation.receipt_verified ? "Signed Record" : "Review Hold"}
          </span>
        </div>

        <div className="light-well" style={{ marginTop: 0 }}>
          <h3 className="well-title">Suggested Fixes</h3>
          {evaluation.repair_trace ? (
            <div data-testid="suggested-fixes-panel">
              <p className="scenario-summary" style={{ marginBottom: 10 }}>
                {evaluation.repair_trace.final_message}
              </p>
              <div className="card-stack">
                {evaluation.repair_trace.steps.map((step) => (
                  <div key={step.step} className="audit-row" style={{ background: "#ffffff" }}>
                    <div className="audit-row-top">
                      <strong>
                        Step {step.step}: {step.phase}
                      </strong>
                      <span className={`verdict-badge verdict-${step.verdict}`}>
                        {step.verdict_label ?? step.verdict}
                      </span>
                    </div>
                    {step.steering && (
                      <p className="scenario-summary" style={{ margin: 0 }}>
                        {step.steering}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="scenario-summary" style={{ margin: 0 }}>
              Enable &quot;Show suggested fixes&quot; before running a full check to preview
              step-by-step remediation options.
            </p>
          )}
        </div>

        <div className="light-well">
          <h3 className="well-title">Verification Stamp &amp; Export</h3>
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
              Download Compliance Dossier
            </button>
          </div>
          {stampFeedback && <div className="alert-info">{stampFeedback}</div>}
        </div>

        <div className="light-well">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <h3 className="well-title" style={{ margin: 0 }}>
              Cryptographic Proof (Auditors)
            </h3>
            <button
              type="button"
              className="btn btn-compact"
              data-testid="toggle-certificate"
              onClick={() => setShowCertificate((prev) => !prev)}
            >
              {showCertificate ? "Hide Verification Certificate" : "View Verification Certificate"}
            </button>
          </div>

          {showCertificate && (
            <div style={{ marginTop: 12 }} data-testid="certificate-panel">
              <div className="kv-grid">
                <div className="kv-item">
                  <span className="kv-key">Check ID</span>
                  <span className="kv-val">{evaluation.request_id}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Certificate ID</span>
                  <span className="kv-val">{evaluation.receipt_id ?? "Pending remediation"}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Signing Key</span>
                  <span className="kv-val">{evaluation.certificate?.kid ?? "Local review hold"}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Signature Status</span>
                  <span className="kv-val">
                    {evaluation.receipt_verified ? "Verified (Schema V5 Ed25519)" : "Not issued (blocked prior to sign-off)"}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Document Digest (SHA-256)</span>
                  <span className="kv-val">{evaluation.payload_hash ?? "n/a"}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-key">Log Entry</span>
                  <span className="kv-val">
                    {evaluation.journal_seq !== null ? `#${evaluation.journal_seq}` : "n/a"}
                  </span>
                </div>
              </div>
              {evaluation.certificate && (
                <pre className="mono-block">
                  {JSON.stringify(evaluation.certificate, null, 2)}
                </pre>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
