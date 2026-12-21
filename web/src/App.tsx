import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, VerticalWorkbenchClient, readBootPayload } from "./lib/apiClient";
import { detectHost, readHostDocumentText } from "./lib/hostAdapter";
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

  const [activeView, setActiveView] = useState<ActiveView>("workflow");
  const [selectedScenarioId, setSelectedScenarioId] = useState<string | null>(
    boot.scenarios[0]?.id ?? null,
  );
  const [gate, setGate] = useState<GateType>(boot.scenarios[0]?.gate ?? "filing");
  const [documentText, setDocumentText] = useState<string>(boot.scenarios[0]?.sample_text ?? "");
  const [includeRepairTrace, setIncludeRepairTrace] = useState<boolean>(true);
  const [hasCounselSignoff, setHasCounselSignoff] = useState<boolean>(false);
  const [hasClientAuthority, setHasClientAuthority] = useState<boolean>(false);

  const [precheck, setPrecheck] = useState<PrecheckResponse | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluateResponse | null>(null);
  const [audit, setAudit] = useState<AuditResponse | null>(null);
  const [shadow, setShadow] = useState<ShadowReportResponse | null>(null);
  const [usage, setUsage] = useState<UsageResponse | null>(null);

  const [busy, setBusy] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [hostStatus, setHostStatus] = useState<string | null>(null);

  const refreshAuditAndShadow = useCallback(async () => {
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
    void refreshAuditAndShadow();
  }, [refreshAuditAndShadow]);

  const handleSelectScenario = (scenario: CuratedScenario) => {
    setSelectedScenarioId(scenario.id);
    setGate(scenario.gate);
    setDocumentText(scenario.sample_text);
    setErrorMessage(null);
    setHostStatus(`Loaded scenario: ${scenario.title}`);
  };

  const handleRunPrecheck = async (overrideText?: string) => {
    const text = (overrideText ?? documentText).trim();
    if (!text) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.precheck(text);
      setPrecheck(res);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Pre-check failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleRunScenario = async (scenario: CuratedScenario) => {
    setSelectedScenarioId(scenario.id);
    setGate(scenario.gate);
    setDocumentText(scenario.sample_text);
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        scenario_id: scenario.id,
        include_repair_trace: includeRepairTrace && scenario.supports_repair,
      });
      setEvaluation(res);
      setPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("governance");
      await refreshAuditAndShadow();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage("Monthly freemium limit reached (20 / 20). Upgrade to Enterprise for unlimited checks.");
        await refreshAuditAndShadow();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Evaluation failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleEvaluateCustom = async () => {
    const text = documentText.trim();
    if (!text) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        gate,
        document_text: text,
        has_counsel_signoff: hasCounselSignoff,
        has_client_authority: hasClientAuthority,
        include_repair_trace: includeRepairTrace,
      });
      setEvaluation(res);
      setPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("governance");
      await refreshAuditAndShadow();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage("Monthly freemium limit reached (20 / 20). Upgrade to Enterprise for unlimited checks.");
        await refreshAuditAndShadow();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Custom evaluation failed.");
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
        setHostStatus(`Loaded ${result.text.length} chars from ${result.source}.`);
        await handleRunPrecheck(result.text);
      } else {
        setHostStatus(`No text selected in ${result.source}.`);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Unable to read host document text.");
    }
  };

  return (
    <div className="app-shell">
      <header className="masthead">
        <div className="brand-block">
          <h1 className="brand-title">ramen legal</h1>
          <span className="brand-subtitle">Legal-Operations Governance Workbench</span>
        </div>
        <div className="status-chips">
          <span className="chip chip-accent">
            {host === "word" ? "Word Add-In" : "Browser Workbench"}
          </span>
          <span className="chip">Mode: {boot.mode}</span>
          <span className="chip">ramen foundry 0.7.0</span>
        </div>
      </header>

      <NonAdvisoryBanner notice={boot.nonAdvisoryNotice} />

      <div className="toolbar-row">
        <nav className="view-tabs" aria-label="Workbench views">
          <button
            type="button"
            data-testid="tab-workflow"
            className={`tab-btn${activeView === "workflow" ? " active" : ""}`}
            onClick={() => setActiveView("workflow")}
          >
            Workflow &amp; Pre-Check
          </button>
          <button
            type="button"
            data-testid="tab-governance"
            className={`tab-btn${activeView === "governance" ? " active" : ""}`}
            onClick={() => setActiveView("governance")}
          >
            Live Governance &amp; Trace
          </button>
          <button
            type="button"
            data-testid="tab-audit"
            className={`tab-btn${activeView === "audit" ? " active" : ""}`}
            onClick={() => {
              setActiveView("audit");
              void refreshAuditAndShadow();
            }}
          >
            Audit Ledger &amp; Shadow Report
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
        {activeView === "workflow" && (
          <WorkflowPrecheckView
            host={host}
            scenarios={boot.scenarios}
            selectedScenarioId={selectedScenarioId}
            gate={gate}
            documentText={documentText}
            includeRepairTrace={includeRepairTrace}
            hasCounselSignoff={hasCounselSignoff}
            hasClientAuthority={hasClientAuthority}
            precheck={precheck}
            busy={busy}
            hostStatus={hostStatus}
            onSelectScenario={handleSelectScenario}
            onRunScenario={(s) => void handleRunScenario(s)}
            onChangeGate={(g) => {
              setGate(g);
              setSelectedScenarioId(null);
            }}
            onChangeDocumentText={(v) => {
              setDocumentText(v);
              setSelectedScenarioId(null);
            }}
            onToggleRepairTrace={setIncludeRepairTrace}
            onToggleCounselSignoff={setHasCounselSignoff}
            onToggleClientAuthority={setHasClientAuthority}
            onReadHost={(scope) => void handleReadHost(scope)}
            onRunPrecheck={() => void handleRunPrecheck()}
            onEvaluateCustom={() => void handleEvaluateCustom()}
          />
        )}

        {activeView === "governance" && (
          <GovernanceTraceView
            host={host}
            evaluation={evaluation}
            onJumpToWorkflow={() => setActiveView("workflow")}
          />
        )}

        {activeView === "audit" && (
          <AuditShadowView
            audit={audit}
            shadow={shadow}
            loading={busy}
            onRefresh={() => void refreshAuditAndShadow()}
          />
        )}
      </main>
    </div>
  );
}
