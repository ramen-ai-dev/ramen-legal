import type {
  EmailPreSendScenario,
  HostKind,
  LawyerIssue,
  PrecheckResponse,
} from "../types/workbench";

interface EmailPreSendViewProps {
  host: HostKind;
  emailScenarios: EmailPreSendScenario[];
  selectedEmailScenarioId: string | null;
  toInput: string;
  ccInput: string;
  subjectInput: string;
  attachmentsInput: string;
  internalDomainsInput: string;
  bodyInput: string;
  showSuggestedFixes: boolean;
  hasCounselApproval: boolean;
  hasClientApproval: boolean;
  precheck: PrecheckResponse | null;
  busy: boolean;
  hostStatus: string | null;
  onChangeTo: (v: string) => void;
  onChangeCc: (v: string) => void;
  onChangeSubject: (v: string) => void;
  onChangeAttachments: (v: string) => void;
  onChangeInternalDomains: (v: string) => void;
  onChangeBody: (v: string) => void;
  onToggleSuggestedFixes: (v: boolean) => void;
  onToggleCounselApproval: (v: boolean) => void;
  onToggleClientApproval: (v: boolean) => void;
  onReadOutlookDraft: () => void;
  onQuickScanEmail: () => void;
  onRunFullEmailCheck: () => void;
  onLoadEmailScenario: (s: EmailPreSendScenario) => void;
  onRunEmailScenario: (s: EmailPreSendScenario) => void;
}

function verdictBadgeClass(code: string): string {
  if (code === "BLOCK") return "verdict-BLOCK";
  if (code === "HOLD" || code === "REVIEW_RECIPIENT") return "verdict-HOLD";
  return "verdict-ALLOW";
}

function severityLabel(severity: LawyerIssue["severity"]): string {
  if (severity === "block") return "Action Needed";
  if (severity === "review") return "Attorney Review";
  return "Recipient Check";
}

export function EmailPreSendView({
  host,
  emailScenarios,
  selectedEmailScenarioId,
  toInput,
  ccInput,
  subjectInput,
  attachmentsInput,
  internalDomainsInput,
  bodyInput,
  showSuggestedFixes,
  hasCounselApproval,
  hasClientApproval,
  precheck,
  busy,
  hostStatus,
  onChangeTo,
  onChangeCc,
  onChangeSubject,
  onChangeAttachments,
  onChangeInternalDomains,
  onChangeBody,
  onToggleSuggestedFixes,
  onToggleCounselApproval,
  onToggleClientApproval,
  onReadOutlookDraft,
  onQuickScanEmail,
  onRunFullEmailCheck,
  onLoadEmailScenario,
  onRunEmailScenario,
}: EmailPreSendViewProps) {
  const emailSummary = precheck?.email_presend ?? null;

  return (
    <div className="split-grid" data-testid="view-email-presend">
      <section className="panel" aria-label="Outlook email pre-send check">
        <div className="panel-header">
          <h2 className="panel-title">Email Pre-Send Check</h2>
          <button
            type="button"
            className="btn btn-compact"
            data-testid="btn-read-outlook"
            disabled={busy}
            onClick={onReadOutlookDraft}
          >
            {host === "outlook" ? "Read Outlook Draft" : "Scan Current Email"}
          </button>
        </div>

        {hostStatus && (
          <div className="alert-info" data-testid="email-host-status" style={{ marginBottom: 10 }}>
            {hostStatus}
          </div>
        )}

        <div className="email-field-grid">
          <div className="field-group">
            <label className="field-label" htmlFor="email-to">
              To (comma or semicolon separated)
            </label>
            <input
              id="email-to"
              data-testid="email-to-input"
              className="text-input"
              value={toInput}
              onChange={(e) => onChangeTo(e.target.value)}
              placeholder="colleague@firm.example, counsel@opposing.example"
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="email-cc">
              CC
            </label>
            <input
              id="email-cc"
              data-testid="email-cc-input"
              className="text-input"
              value={ccInput}
              onChange={(e) => onChangeCc(e.target.value)}
              placeholder="partner@firm.example"
            />
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="email-subject">
            Subject
          </label>
          <input
            id="email-subject"
            data-testid="email-subject-input"
            className="text-input"
            value={subjectInput}
            onChange={(e) => onChangeSubject(e.target.value)}
            placeholder="Email subject line"
          />
        </div>

        <div className="email-field-grid">
          <div className="field-group">
            <label className="field-label" htmlFor="email-attachments">
              Attachment Names
            </label>
            <input
              id="email-attachments"
              data-testid="email-attachments-input"
              className="text-input"
              value={attachmentsInput}
              onChange={(e) => onChangeAttachments(e.target.value)}
              placeholder="Draft_Memo.docx"
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="email-internal-domains">
              Allowed Firm Domains
            </label>
            <input
              id="email-internal-domains"
              data-testid="email-domains-input"
              className="text-input"
              value={internalDomainsInput}
              onChange={(e) => onChangeInternalDomains(e.target.value)}
              placeholder="firm.example"
            />
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="email-body">
            Email Body (Screened locally; never persisted when confidential)
          </label>
          <textarea
            id="email-body"
            data-testid="email-body-input"
            className="text-area"
            value={bodyInput}
            onChange={(e) => onChangeBody(e.target.value)}
            placeholder="Draft message text to check before clicking Send..."
          />
        </div>

        <div className="toggle-list">
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={showSuggestedFixes}
              onChange={(e) => onToggleSuggestedFixes(e.target.checked)}
            />
            Show suggested fixes
          </label>
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={hasCounselApproval}
              onChange={(e) => onToggleCounselApproval(e.target.checked)}
            />
            Add supervising attorney approval
          </label>
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={hasClientApproval}
              onChange={(e) => onToggleClientApproval(e.target.checked)}
            />
            Add client signatory approval
          </label>
        </div>

        <div className="action-bar">
          <button
            type="button"
            className="btn"
            data-testid="btn-email-quick-scan"
            disabled={busy || (!bodyInput.trim() && !subjectInput.trim())}
            onClick={onQuickScanEmail}
          >
            Quick Scan
          </button>
          <button
            type="button"
            className="btn btn-primary"
            data-testid="btn-email-full-check"
            disabled={busy || (!bodyInput.trim() && !subjectInput.trim())}
            onClick={onRunFullEmailCheck}
          >
            Run Full Check
          </button>
        </div>

        {precheck && emailSummary && (
          <div className="light-well" data-testid="email-scan-panel">
            <div className="audit-row-top">
              <h3 className="well-title" style={{ margin: 0 }}>
                Pre-Send Verdict
              </h3>
              <span
                className={`verdict-badge ${verdictBadgeClass(emailSummary.verdict)}`}
                data-testid="email-verdict-badge"
              >
                {emailSummary.verdict_label}
              </span>
            </div>

            <div className="metric-row" style={{ marginTop: 8 }}>
              <div className="metric-box">
                <span className="metric-label">External Recipients</span>
                <span className="metric-value">{emailSummary.external_recipient_count}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Internal Recipients</span>
                <span className="metric-value">{emailSummary.internal_recipient_count}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Flagged Attachments</span>
                <span className="metric-value">{emailSummary.privileged_attachment_count}</span>
              </div>
            </div>

            {precheck.issues.length > 0 ? (
              <div className="issue-list">
                {precheck.issues.map((issue) => (
                  <div key={issue.id} className={`issue-card sev-${issue.severity}`}>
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
                        {severityLabel(issue.severity)}
                      </span>
                    </div>
                    <p className="issue-detail">
                      <strong>What is wrong:</strong> {issue.what_is_wrong}
                    </p>
                    <p className="issue-next">
                      <strong>Next step:</strong> {issue.what_to_do_next}
                    </p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="scenario-summary" style={{ margin: 0 }}>
                No confidentiality, wrong-recipient, or unauthorized commitment risks flagged.
                Confirm recipients and proceed when ready.
              </p>
            )}
          </div>
        )}
      </section>

      <section className="panel" aria-label="Outlook email pre-send demo scenarios">
        <div className="panel-header">
          <h2 className="panel-title">Email Pre-Send Scenarios</h2>
          <span className="panel-meta">Test Outlook send catches in any browser</span>
        </div>

        <div className="card-stack">
          {emailScenarios.map((scenario) => (
            <article
              key={scenario.id}
              data-testid={`email-scenario-card-${scenario.id}`}
              className={`scenario-card${selectedEmailScenarioId === scenario.id ? " selected" : ""}`}
            >
              <div>
                <div className="scenario-top">
                  <span className="gate-tag">{scenario.gate_label}</span>
                  <span className={`verdict-badge ${verdictBadgeClass(scenario.expected_verdict)}`}>
                    {scenario.expected_label}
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
                  data-testid={`run-email-scenario-${scenario.id}`}
                  disabled={busy}
                  onClick={() => onRunEmailScenario(scenario)}
                >
                  Run Full Check
                </button>
                <button
                  type="button"
                  className="btn btn-compact"
                  disabled={busy}
                  onClick={() => onLoadEmailScenario(scenario)}
                >
                  Load Draft
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
