import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, VerticalWorkbenchClient, readBootPayload } from "./lib/apiClient";
import { detectHost, jumpToWordParagraph, readHostDocumentText } from "./lib/hostAdapter";
import { FALLBACK_SAMPLE_DOCUMENT } from "./data/fallbackScenarios";
import type {
  ActiveView,
  AuditResponse,
  CuratedScenario,
  EvaluateResponse,
  GateType,
  PrecheckResponse,
  ShadowReportResponse,
  UsageResponse,
} from "./types/workbench";
import { NonAdvisoryBanner } from "./components/NonAdvisoryBanner";
import { UsageMeter } from "./components/UsageMeter";
import { WorkflowPrecheckView } from "./components/WorkflowPrecheckView";
import { GovernanceTraceView } from "./components/GovernanceTraceView";
import { AuditShadowView } from "./components/AuditShadowView";

export function App() {
  const boot = useMemo(() => readBootPayload(), []);
  const client = useMemo(() => new VerticalWorkbenchClient(boot.token), [boot.token]);
  const host = useMemo(() => detectHost(), []);
  const sampleDocument = boot.sampleDocument ?? FALLBACK_SAMPLE_DOCUMENT;

  const [activeView, setActiveView] = useState<ActiveView>("review");
  const [selectedScenarioId, setSelectedScenarioId] = useState<string | null>(sampleDocument.id);
  const [gate, setGate] = useState<GateType>(sampleDocument.gate);
  const [documentText, setDocumentText] = useState<string>(sampleDocument.text);
  const [editorMode, setEditorMode] = useState<"preview" | "edit">("preview");
  const [highlightedParagraphs, setHighlightedParagraphs] = useState<number[]>([]);

  const [showSuggestedFixes, setShowSuggestedFixes] = useState<boolean>(true);
  const [hasCounselApproval, setHasCounselApproval] = useState<boolean>(false);
  const [hasClientApproval, setHasClientApproval] = useState<boolean>(false);
  const [verifyCitationsOnline, setVerifyCitationsOnline] = useState<boolean>(false);

  const [precheck, setPrecheck] = useState<PrecheckResponse | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluateResponse | null>(null);
  const [audit, setAudit] = useState<AuditResponse | null>(null);
  const [shadow, setShadow] = useState<ShadowReportResponse | null>(null);
  const [usage, setUsage] = useState<UsageResponse | null>(null);

  const [busy, setBusy] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [hostStatus, setHostStatus] = useState<string | null>(null);

  const refreshComplianceRecord = useCallback(async () => {
    try {
      const [auditRes, shadowRes, usageRes] = await Promise.all([
        client.audit(),
        client.shadowReport(),
        client.usage(),
      ]);
      setAudit(auditRes);
      setShadow(shadowRes);
      setUsage(usageRes);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      }
    }
  }, [client]);

  useEffect(() => {
    void refreshComplianceRecord();
  }, [refreshComplianceRecord]);

  const handleLoadSampleDocument = () => {
    setSelectedScenarioId(sampleDocument.id);
    setGate(sampleDocument.gate);
    setDocumentText(sampleDocument.text);
    setEditorMode("preview");
    setHighlightedParagraphs([]);
    setErrorMessage(null);
    setHostStatus("Loaded Multi-Section Sample Brief with 5 embedded review catches.");
  };

  const handleSelectScenario = (scenario: CuratedScenario) => {
    setSelectedScenarioId(scenario.id);
    setGate(scenario.gate);
    setDocumentText(scenario.sample_text);
    setEditorMode("preview");
    setHighlightedParagraphs([]);
    setErrorMessage(null);
    setHostStatus(`Loaded sample matter: ${scenario.title}`);
  };

  const handleQuickScan = async (overrideText?: string) => {
    const text = (overrideText ?? documentText).trim();
    if (!text) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.precheck(text, verifyCitationsOnline);
      setPrecheck(res);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Quick scan failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleRunScenario = async (scenario: CuratedScenario) => {
    setSelectedScenarioId(scenario.id);
    setGate(scenario.gate);
    setDocumentText(scenario.sample_text);
    setHighlightedParagraphs([]);
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        scenario_id: scenario.id,
        include_repair_trace: showSuggestedFixes && scenario.supports_repair,
        verify_citations: verifyCitationsOnline,
      });
      setEvaluation(res);
      setPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("findings");
      await refreshComplianceRecord();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(
          "Monthly allowance reached (20 / 20 checks). Contact sales or upgrade for unlimited reviews.",
        );
        await refreshComplianceRecord();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Full review check failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleRunFullCheck = async () => {
    const text = documentText.trim();
    if (!text) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        gate,
        document_text: text,
        has_counsel_signoff: hasCounselApproval,
        has_client_authority: hasClientApproval,
        include_repair_trace: showSuggestedFixes,
        verify_citations: verifyCitationsOnline,
      });
      setEvaluation(res);
      setPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("findings");
      await refreshComplianceRecord();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(
          "Monthly allowance reached (20 / 20 checks). Contact sales or upgrade for unlimited reviews.",
        );
        await refreshComplianceRecord();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Full review check failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleReadHost = async (scope: "selection" | "document") => {
    setErrorMessage(null);
    try {
      const result = await readHostDocumentText(scope, documentText);
      if (result.text) {
        setDocumentText(result.text);
        setSelectedScenarioId(null);
        setEditorMode("preview");
        setHostStatus(`Scanned ${result.source}.`);
        await handleQuickScan(result.text);
      } else {
        setHostStatus(`No text selected in ${result.source}.`);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Unable to read document text.");
    }
  };

  const handleJumpToParagraph = async (
    paragraphIndex: number,
    pairedParagraphs: number[] = [],
    note?: string,
  ) => {
    const targets =
      pairedParagraphs.length > 0
        ? Array.from(new Set([paragraphIndex, ...pairedParagraphs]))
        : [paragraphIndex];
    setHighlightedParagraphs(targets);
    setEditorMode("preview");
    setActiveView("review");

    if (host === "word") {
      try {
        const feedback = await jumpToWordParagraph(paragraphIndex, note);
        setHostStatus(feedback);
      } catch {
        setHostStatus(`Focused Paragraph ${paragraphIndex}.`);
      }
    } else {
      setHostStatus(
        targets.length > 1
          ? `Highlighted related Paragraphs ${targets.join(" & ")} inline.`
          : `Highlighted Paragraph ${paragraphIndex} inline.`,
      );
      window.setTimeout(() => {
        const el = document.getElementById(`doc-para-${paragraphIndex}`);
        if (el && typeof el.scrollIntoView === "function") {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }, 40);
    }
  };

  return (
    <div className="app-shell">
      <header className="masthead">
        <div className="brand-block">
          <img
            src="/ramen-logo.png"
            alt="ramen legal logo"
            className="brand-logo"
            width={36}
            height={36}
            data-testid="brand-logo"
          />
          <div className="brand-copy">
            <h1 className="brand-title">ramen legal</h1>
            <span className="brand-subtitle">Pre-Filing &amp; Legal Document Review</span>
          </div>
        </div>
        <div className="status-chips">
          <span className="chip chip-accent">
            {host === "word" ? "Word Add-In" : "Browser Review"}
          </span>
        </div>
      </header>

      <NonAdvisoryBanner notice={boot.nonAdvisoryNotice} />

      <div className="toolbar-row">
        <nav className="view-tabs" aria-label="Review sections">
          <button
            type="button"
            data-testid="tab-review"
            className={`tab-btn${activeView === "review" ? " active" : ""}`}
            onClick={() => setActiveView("review")}
          >
            Document Review
          </button>
          <button
            type="button"
            data-testid="tab-findings"
            className={`tab-btn${activeView === "findings" ? " active" : ""}`}
            onClick={() => setActiveView("findings")}
          >
            Review Findings
          </button>
          <button
            type="button"
            data-testid="tab-record"
            className={`tab-btn${activeView === "record" ? " active" : ""}`}
            onClick={() => {
              setActiveView("record");
              void refreshComplianceRecord();
            }}
          >
            Compliance Record
          </button>
        </nav>

        <UsageMeter usage={usage} />
      </div>

      {errorMessage && (
        <div className="alert-error" role="alert" data-testid="error-banner">
          {errorMessage}
        </div>
      )}

      <main className="main-content">
        {activeView === "review" && (
          <WorkflowPrecheckView
            host={host}
            scenarios={boot.scenarios}
            sampleDocument={sampleDocument}
            selectedScenarioId={selectedScenarioId}
            gate={gate}
            documentText={documentText}
            editorMode={editorMode}
            highlightedParagraphs={highlightedParagraphs}
            showSuggestedFixes={showSuggestedFixes}
            hasCounselApproval={hasCounselApproval}
            hasClientApproval={hasClientApproval}
            verifyCitationsOnline={verifyCitationsOnline}
            precheck={precheck}
            busy={busy}
            hostStatus={hostStatus}
            onChangeEditorMode={setEditorMode}
            onLoadSampleDocument={handleLoadSampleDocument}
            onSelectScenario={handleSelectScenario}
            onRunScenario={(s) => void handleRunScenario(s)}
            onChangeGate={(g) => {
              setGate(g);
              setSelectedScenarioId(null);
            }}
            onChangeDocumentText={(v) => {
              setDocumentText(v);
              setSelectedScenarioId(null);
              setHighlightedParagraphs([]);
            }}
            onToggleSuggestedFixes={setShowSuggestedFixes}
            onToggleCounselApproval={setHasCounselApproval}
            onToggleClientApproval={setHasClientApproval}
            onToggleVerifyCitations={setVerifyCitationsOnline}
            onReadHost={(scope) => void handleReadHost(scope)}
            onQuickScan={() => void handleQuickScan()}
            onRunFullCheck={() => void handleRunFullCheck()}
            onJumpToParagraph={(idx, paired, note) => void handleJumpToParagraph(idx, paired, note)}
          />
        )}

        {activeView === "findings" && (
          <GovernanceTraceView
            host={host}
            evaluation={evaluation}
            onJumpToReview={() => setActiveView("review")}
            onJumpToParagraph={(idx, paired, note) => void handleJumpToParagraph(idx, paired, note)}
          />
        )}

        {activeView === "record" && (
          <AuditShadowView
            audit={audit}
            shadow={shadow}
            loading={busy}
            onRefresh={() => void refreshComplianceRecord()}
          />
        )}
      </main>
    </div>
  );
}
