import { useMemo } from "react";
import type {
  CitationStatus,
  CuratedScenario,
  DocumentStatus,
  GateType,
  HostKind,
  LawyerIssue,
  PrecheckResponse,
  SampleDocument,
} from "../types/workbench";

interface WorkflowPrecheckViewProps {
  host: HostKind;
  scenarios: CuratedScenario[];
  sampleDocument: SampleDocument;
  selectedScenarioId: string | null;
  gate: GateType;
  documentText: string;
  editorMode: "preview" | "edit";
  highlightedParagraphs: number[];
  showSuggestedFixes: boolean;
  hasCounselApproval: boolean;
  hasClientApproval: boolean;
  verifyCitationsOnline: boolean;
  precheck: PrecheckResponse | null;
  busy: boolean;
  hostStatus: string | null;
  onChangeEditorMode: (mode: "preview" | "edit") => void;
  onLoadSampleDocument: () => void;
  onSelectScenario: (scenario: CuratedScenario) => void;
  onRunScenario: (scenario: CuratedScenario) => void;
  onChangeGate: (gate: GateType) => void;
  onChangeDocumentText: (value: string) => void;
  onToggleSuggestedFixes: (value: boolean) => void;
  onToggleCounselApproval: (value: boolean) => void;
  onToggleClientApproval: (value: boolean) => void;
  onToggleVerifyCitations: (value: boolean) => void;
  onReadHost: (scope: "selection" | "document") => void;
  onQuickScan: () => void;
  onRunFullCheck: () => void;
  onJumpToParagraph: (paragraphIndex: number, pairedParagraphs?: number[], note?: string) => void;
}

function splitParagraphsForPreview(text: string): string[] {
  const cleaned = text.replace(/\r\n/g, "\n").trim();
  if (!cleaned) return [];
  const blocks = cleaned
    .split(/\n\s*\n+/)
    .map((b) => b.trim())
    .filter(Boolean);
  return blocks;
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

function verdictPillLabel(verdict: "ALLOW" | "BLOCK" | "HOLD"): string {
  if (verdict === "BLOCK") return "Blocked: Action Needed";
  if (verdict === "HOLD") return "Attorney Review Required";
  return "Ready for Review";
}

function severityLabel(severity: LawyerIssue["severity"]): string {
  if (severity === "block") return "Action Needed";
  if (severity === "review") return "Attorney Review";
  return "Manual Check";
}

export function WorkflowPrecheckView({
  host,
  scenarios,
  sampleDocument,
  selectedScenarioId,
  gate,
  documentText,
  editorMode,
  highlightedParagraphs,
  showSuggestedFixes,
  hasCounselApproval,
  hasClientApproval,
  verifyCitationsOnline,
  precheck,
  busy,
  hostStatus,
  onChangeEditorMode,
  onLoadSampleDocument,
  onSelectScenario,
  onRunScenario,
  onChangeGate,
  onChangeDocumentText,
  onToggleSuggestedFixes,
  onToggleCounselApproval,
  onToggleClientApproval,
  onToggleVerifyCitations,
  onReadHost,
  onQuickScan,
  onRunFullCheck,
  onJumpToParagraph,
}: WorkflowPrecheckViewProps) {
  const paragraphs = useMemo(() => splitParagraphsForPreview(documentText), [documentText]);

  const flaggedParagraphSet = useMemo(() => {
    const set = new Set<number>();
    if (precheck) {
      for (const issue of precheck.issues) {
        if (issue.severity !== "info" && issue.paragraph_index) {
          set.add(issue.paragraph_index);
        }
      }
    }
    return set;
  }, [precheck]);

  return (
    <div className="split-grid" data-testid="view-review">
      <section className="panel" aria-label="Document review and quick scan">
        <div className="panel-header">
          <h2 className="panel-title">Document Under Review</h2>
          <div className="action-bar">
            <button
              type="button"
              className="btn btn-compact"
              onClick={() => onChangeEditorMode(editorMode === "preview" ? "edit" : "preview")}
            >
              {editorMode === "preview" ? "Edit Draft Text" : "Paragraph View"}
            </button>
            <button
              type="button"
              className="btn btn-compact"
              disabled={busy}
              onClick={onLoadSampleDocument}
            >
              Load Sample Brief
            </button>
          </div>
        </div>

        <div className="action-bar" style={{ marginBottom: 10 }}>
          <button
            type="button"
            className="btn btn-compact"
            disabled={busy}
            onClick={() => onReadHost("selection")}
          >
            {host === "word" ? "Read Selection" : "Scan Current Text"}
          </button>
          <button
            type="button"
            className="btn btn-compact"
            disabled={busy}
            onClick={() => onReadHost("document")}
          >
            {host === "word" ? "Read Full Document" : "Check Full Draft"}
          </button>
        </div>

        {hostStatus && (
          <div className="alert-info" data-testid="host-status">
            {hostStatus}
          </div>
        )}

        <div className="field-group" style={{ marginTop: 10 }}>
          <label className="field-label" htmlFor="review-focus-select">
            Review Focus
          </label>
          <select
            id="review-focus-select"
            className="select-input"
            value={gate}
            onChange={(e) => onChangeGate(e.target.value as GateType)}
          >
            <option value="filing">Court Filing &amp; Citations (FRCP 11 / 28 U.S.C. § 1927)</option>
            <option value="privilege">
              Confidentiality &amp; Ethical Walls (FRE 502 / ABA Rules 1.6 &amp; 1.10)
            </option>
            <option value="binding">
              Settlements &amp; Binding Agreements (ABA Rule 1.2 / E-SIGN)
            </option>
          </select>
        </div>

        <div className="field-group">
          <span className="field-label">
            Draft Text (Confidential passages are screened locally and never stored)
          </span>
          {editorMode === "edit" ? (
            <textarea
              id="document-input"
              data-testid="document-input"
              className="text-area"
              value={documentText}
              onChange={(e) => onChangeDocumentText(e.target.value)}
              placeholder="Paste a motion, agreement, or email draft to review before filing or sending..."
            />
          ) : (
            <div className="paragraph-list" data-testid="paragraph-preview">
              {paragraphs.length === 0 ? (
                <div className="empty-state">
                  Paste draft text or load the Multi-Section Sample Brief to begin review.
                </div>
              ) : (
                paragraphs.map((paraText, idx) => {
                  const paraNum = idx + 1;
                  const isHighlighted = highlightedParagraphs.includes(paraNum);
                  const isFlagged = flaggedParagraphSet.has(paraNum);
                  return (
                    <article
                      key={paraNum}
                      id={`doc-para-${paraNum}`}
                      data-testid={`doc-para-${paraNum}`}
                      data-highlighted={isHighlighted ? "true" : "false"}
                      className={`doc-paragraph${isFlagged ? " flagged" : ""}${
                        isHighlighted ? " highlighted" : ""
                      }`}
                    >
                      <div className="doc-paragraph-head">
                        <span className="para-index-label">Paragraph {paraNum}</span>
                        {isHighlighted && (
                          <span className="verdict-badge verdict-HOLD">Selected Issue</span>
                        )}
                        {!isHighlighted && isFlagged && (
                          <span className="verdict-badge verdict-BLOCK">Flagged</span>
                        )}
                      </div>
                      <p className="doc-paragraph-body">{paraText}</p>
                    </article>
                  );
                })
              )}
            </div>
          )}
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
          {gate === "binding" && (
            <label className="toggle-item">
              <input
                type="checkbox"
                checked={hasClientApproval}
                onChange={(e) => onToggleClientApproval(e.target.checked)}
              />
              Add client signatory approval
            </label>
          )}
          <label className="toggle-item">
            <input
              type="checkbox"
              checked={verifyCitationsOnline}
              onChange={(e) => onToggleVerifyCitations(e.target.checked)}
            />
            Verify citations online (CourtListener &amp; eCFR)
          </label>
        </div>

        <div className="action-bar">
          <button
            type="button"
            className="btn"
            data-testid="btn-quick-scan"
            disabled={busy || !documentText.trim()}
            onClick={onQuickScan}
          >
            Quick Scan
          </button>
          <button
            type="button"
            className="btn btn-primary"
            data-testid="btn-run-full-check"
            disabled={busy || !documentText.trim()}
            onClick={onRunFullCheck}
          >
            Run Full Check
          </button>
        </div>

        {precheck && (
          <div className="light-well" data-testid="quick-scan-panel">
            <div className="audit-row-top">
              <h3 className="well-title" style={{ margin: 0 }}>
                Quick Scan Summary
              </h3>
              <span
                className={`verdict-badge ${documentStatusClass(precheck.document_status)}`}
                data-testid="document-status-badge"
              >
                {precheck.document_status}
              </span>
            </div>

            <div className="metric-row" style={{ marginTop: 8 }}>
              <div className="metric-box">
                <span className="metric-label">Sections Parsed</span>
                <span className="metric-value">{precheck.doc_intel.paragraph_count}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Flagged Items</span>
                <span className="metric-value">
                  {precheck.issues.filter((i) => i.severity !== "info").length}
                </span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Citations Found</span>
                <span className="metric-value">{precheck.citation_report.total}</span>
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
                    {issue.paragraph_index !== null && (
                      <div className="action-bar" style={{ marginTop: 8 }}>
                        <button
                          type="button"
                          className="btn btn-compact"
                          data-testid={`jump-para-${issue.paragraph_index}`}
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
                  </div>
                ))}
              </div>
            ) : (
              <p className="scenario-summary" style={{ margin: 0 }}>
                No automated flags detected. Status remains Unverified: Manual Review until cited
                authorities and approvals are confirmed.
              </p>
            )}

            {precheck.citation_report.citations.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <h4 className="well-title">Citation Existence Check</h4>
                <div className="card-stack">
                  {precheck.citation_report.citations.map((cit) => (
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
                            View record
                          </a>
                        )}
                      </p>
                    </div>
                  ))}
                </div>
                <p className="citation-disclaimer">{precheck.citation_report.disclaimer}</p>
              </div>
            )}
          </div>
        )}
      </section>

      <section className="panel" aria-label="Sample agreement and curated review scenarios">
        <div className="panel-header">
          <h2 className="panel-title">Sample Documents &amp; Matter Checks</h2>
          <span className="panel-meta">Test common filing and review risks</span>
        </div>

        <article
          className={`scenario-card${selectedScenarioId === sampleDocument.id ? " selected" : ""}`}
          style={{ marginBottom: 12 }}
        >
          <div>
            <div className="scenario-top">
              <span className="gate-tag">Multi-Section Brief</span>
              <span className="verdict-badge verdict-BLOCK">5 Embedded Catches</span>
            </div>
            <h3 className="scenario-title" style={{ marginTop: 8 }}>
              {sampleDocument.title}
            </h3>
            <p className="scenario-summary" style={{ marginTop: 4 }}>
              {sampleDocument.summary}
            </p>
          </div>
          <div className="scenario-actions">
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={busy}
              onClick={onLoadSampleDocument}
            >
              Load Into Reviewer
            </button>
          </div>
        </article>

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
                    {verdictPillLabel(scenario.expected_verdict)}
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
                  Run Full Check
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
