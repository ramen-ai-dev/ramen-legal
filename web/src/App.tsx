import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, VerticalWorkbenchClient, readBootPayload } from "./lib/apiClient";
import {
  canUseOfficeDialog,
  getFreshHostedToken,
  hasHostedClerkConfig,
  resumeHostedClerkSession,
  shouldAutoResumeHostedClerk,
  signOutHostedClerk,
  startHostedSignIn,
} from "./lib/hostedAuth";
import {
  detectHost,
  jumpToWordParagraph,
  readHostDocumentText,
  readOutlookComposeDraft,
} from "./lib/hostAdapter";
import {
  DEFAULT_INTERNAL_DOMAINS,
  FALLBACK_EMAIL_SCENARIOS,
  FALLBACK_SAMPLE_DOCUMENT,
} from "./data/fallbackScenarios";
import type {
  ActiveView,
  AuditResponse,
  CuratedScenario,
  EmailContextPayload,
  EmailPreSendScenario,
  EvaluateResponse,
  GateType,
  PrecheckResponse,
  ReviewSurface,
  ShadowReportResponse,
  UsageResponse,
} from "./types/workbench";
import { NonAdvisoryBanner } from "./components/NonAdvisoryBanner";
import { UsageMeter } from "./components/UsageMeter";
import { WorkflowPrecheckView } from "./components/WorkflowPrecheckView";
import { EmailPreSendView } from "./components/EmailPreSendView";
import { GovernanceTraceView } from "./components/GovernanceTraceView";
import { AuditShadowView } from "./components/AuditShadowView";

function splitListInput(raw: string): string[] {
  return raw
    .split(/[;,\n]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function initialSurfaceForHost(host: "word" | "outlook" | "browser"): ReviewSurface {
  if (host === "outlook") return "email";
  if (typeof window !== "undefined") {
    const params = new URLSearchParams(window.location.search);
    if (params.get("host") === "outlook") return "email";
  }
  return "document";
}

export function App() {
  const boot = useMemo(() => readBootPayload(), []);
  const isHostedMode = boot.deploymentMode === "hosted";
  const [hostedJwt, setHostedJwt] = useState<string | null>(null);
  const [authBusy, setAuthBusy] = useState<boolean>(false);
  const hostedJwtRef = useRef<string | null>(null);
  const autoResumeAttemptedRef = useRef<boolean>(false);
  hostedJwtRef.current = hostedJwt;

  const client = useMemo(
    () =>
      new VerticalWorkbenchClient({
        deploymentMode: isHostedMode ? "hosted" : "local",
        localToken: boot.token,
        getBearerToken: async (opts) => {
          const fresh = await getFreshHostedToken({
            skipCache: Boolean(opts?.skipCache),
            fallbackToken: hostedJwtRef.current,
          });
          if (fresh && fresh !== hostedJwtRef.current) {
            hostedJwtRef.current = fresh;
            setHostedJwt(fresh);
          }
          return fresh;
        },
      }),
    [isHostedMode, boot.token],
  );
  const host = useMemo(() => detectHost(), []);
  const sampleDocument = boot.sampleDocument ?? FALLBACK_SAMPLE_DOCUMENT;
  const emailScenarios = boot.emailScenarios ?? FALLBACK_EMAIL_SCENARIOS;
  const defaultDomains = boot.defaultInternalDomains ?? DEFAULT_INTERNAL_DOMAINS;

  const [activeView, setActiveView] = useState<ActiveView>("review");
  const [reviewSurface, setReviewSurface] = useState<ReviewSurface>(() =>
    initialSurfaceForHost(host),
  );

  // Document & Brief state
  const [selectedScenarioId, setSelectedScenarioId] = useState<string | null>(sampleDocument.id);
  const [gate, setGate] = useState<GateType>(sampleDocument.gate);
  const [documentText, setDocumentText] = useState<string>(sampleDocument.text);
  const [editorMode, setEditorMode] = useState<"preview" | "edit">("preview");
  const [highlightedParagraphs, setHighlightedParagraphs] = useState<number[]>([]);

  // Outlook / Email Pre-Send state
  const firstEmail = emailScenarios[0];
  const [selectedEmailScenarioId, setSelectedEmailScenarioId] = useState<string | null>(
    firstEmail?.id ?? null,
  );
  const [emailTo, setEmailTo] = useState<string>((firstEmail?.to ?? []).join(", "));
  const [emailCc, setEmailCc] = useState<string>((firstEmail?.cc ?? []).join(", "));
  const [emailSubject, setEmailSubject] = useState<string>(firstEmail?.subject ?? "");
  const [emailAttachments, setEmailAttachments] = useState<string>(
    (firstEmail?.attachment_names ?? []).join(", "),
  );
  const [internalDomainsInput, setInternalDomainsInput] = useState<string>(
    defaultDomains.join(", "),
  );
  const [emailBody, setEmailBody] = useState<string>(firstEmail?.body ?? "");

  // Shared review options
  const [showSuggestedFixes, setShowSuggestedFixes] = useState<boolean>(true);
  const [hasCounselApproval, setHasCounselApproval] = useState<boolean>(false);
  const [hasClientApproval, setHasClientApproval] = useState<boolean>(false);
  const [verifyCitationsOnline, setVerifyCitationsOnline] = useState<boolean>(false);

  const [precheck, setPrecheck] = useState<PrecheckResponse | null>(null);
  const [emailPrecheck, setEmailPrecheck] = useState<PrecheckResponse | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluateResponse | null>(null);
  const [audit, setAudit] = useState<AuditResponse | null>(null);
  const [shadow, setShadow] = useState<ShadowReportResponse | null>(null);
  const [usage, setUsage] = useState<UsageResponse | null>(null);

  const [busy, setBusy] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [hostStatus, setHostStatus] = useState<string | null>(null);
  const [emailHostStatus, setEmailHostStatus] = useState<string | null>(null);

  const handleAuthFailure = useCallback(
    (err: unknown): boolean => {
      if (isHostedMode && err instanceof ApiError && err.status === 401) {
        hostedJwtRef.current = null;
        setHostedJwt(null);
        setAudit(null);
        setShadow(null);
        setUsage(null);
        setErrorMessage("Your session expired or requires sign-in. Please sign in to continue.");
        return true;
      }
      return false;
    },
    [isHostedMode],
  );

  const refreshComplianceRecord = useCallback(async () => {
    if (isHostedMode && !hostedJwtRef.current) {
      return;
    }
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
      if (handleAuthFailure(err)) {
        return;
      }
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      }
    }
  }, [client, isHostedMode, handleAuthFailure]);

  useEffect(() => {
    if (!isHostedMode || hostedJwt) {
      void refreshComplianceRecord();
    }
  }, [isHostedMode, hostedJwt, refreshComplianceRecord]);

  useEffect(() => {
    if (autoResumeAttemptedRef.current) {
      return;
    }
    const clerkConfig = {
      publishableKey: boot.clerkPublishableKey,
      frontendApiUrl: boot.clerkFrontendApiUrl,
    };
    if (
      !isHostedMode ||
      hostedJwt ||
      canUseOfficeDialog() ||
      !hasHostedClerkConfig(clerkConfig) ||
      !shouldAutoResumeHostedClerk(clerkConfig)
    ) {
      return;
    }
    autoResumeAttemptedRef.current = true;
    let cancelled = false;
    setAuthBusy(true);
    void resumeHostedClerkSession(clerkConfig)
      .then((jwt) => {
        if (!cancelled && jwt) {
          hostedJwtRef.current = jwt;
          setHostedJwt(jwt);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMessage(err instanceof Error ? err.message : "Unable to complete sign-in.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setAuthBusy(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isHostedMode, hostedJwt, boot.clerkPublishableKey, boot.clerkFrontendApiUrl]);

  const handleHostedSignIn = async () => {
    setAuthBusy(true);
    setErrorMessage(null);
    try {
      await startHostedSignIn({
        publishableKey: boot.clerkPublishableKey,
        frontendApiUrl: boot.clerkFrontendApiUrl,
        onToken: (jwt) => {
          hostedJwtRef.current = jwt;
          setHostedJwt(jwt);
        },
      });
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Sign-in did not complete.");
    } finally {
      setAuthBusy(false);
    }
  };

  const handleHostedSignOut = () => {
    hostedJwtRef.current = null;
    setHostedJwt(null);
    setPrecheck(null);
    setEmailPrecheck(null);
    setEvaluation(null);
    setAudit(null);
    setShadow(null);
    setUsage(null);
    setErrorMessage(null);
    void signOutHostedClerk();
  };

  const buildEmailContext = (): EmailContextPayload => ({
    to: splitListInput(emailTo),
    cc: splitListInput(emailCc),
    subject: emailSubject.trim(),
    attachment_names: splitListInput(emailAttachments),
    internal_domains: splitListInput(internalDomainsInput),
  });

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
      if (!handleAuthFailure(err)) {
        setErrorMessage(err instanceof Error ? err.message : "Quick scan failed.");
      }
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
      if (handleAuthFailure(err)) {
        return;
      }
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
      if (handleAuthFailure(err)) {
        return;
      }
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
    setReviewSurface("document");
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

  // Outlook / Email Pre-Send handlers
  const handleLoadEmailScenario = (scenario: EmailPreSendScenario) => {
    setSelectedEmailScenarioId(scenario.id);
    setEmailTo(scenario.to.join(", "));
    setEmailCc(scenario.cc.join(", "));
    setEmailSubject(scenario.subject);
    setEmailAttachments(scenario.attachment_names.join(", "));
    setEmailBody(scenario.body);
    setErrorMessage(null);
    setEmailHostStatus(`Loaded email draft: ${scenario.title}`);
  };

  const handleQuickScanEmail = async (
    overrideBody?: string,
    overrideCtx?: EmailContextPayload,
  ) => {
    const ctx = overrideCtx ?? buildEmailContext();
    const body = (overrideBody ?? emailBody).trim();
    if (!body && !ctx.subject) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.precheck(body, false, [], ctx);
      setEmailPrecheck(res);
    } catch (err) {
      if (!handleAuthFailure(err)) {
        setErrorMessage(err instanceof Error ? err.message : "Email quick scan failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleReadOutlookDraft = async () => {
    setErrorMessage(null);
    try {
      const draft = await readOutlookComposeDraft({
        to: splitListInput(emailTo),
        cc: splitListInput(emailCc),
        subject: emailSubject,
        body: emailBody,
        attachmentNames: splitListInput(emailAttachments),
      });
      setEmailTo(draft.to.join(", "));
      setEmailCc(draft.cc.join(", "));
      setEmailSubject(draft.subject);
      setEmailAttachments(draft.attachmentNames.join(", "));
      setEmailBody(draft.body);
      setSelectedEmailScenarioId(null);
      setEmailHostStatus(`Loaded draft from ${draft.source}.`);
      await handleQuickScanEmail(draft.body, {
        to: draft.to,
        cc: draft.cc,
        subject: draft.subject,
        attachment_names: draft.attachmentNames,
        internal_domains: splitListInput(internalDomainsInput),
      });
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Unable to read Outlook draft.");
    }
  };

  const handleRunEmailScenario = async (scenario: EmailPreSendScenario) => {
    setSelectedEmailScenarioId(scenario.id);
    setEmailTo(scenario.to.join(", "));
    setEmailCc(scenario.cc.join(", "));
    setEmailSubject(scenario.subject);
    setEmailAttachments(scenario.attachment_names.join(", "));
    setEmailBody(scenario.body);
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        scenario_id: scenario.id,
        include_repair_trace: showSuggestedFixes,
      });
      setEvaluation(res);
      setEmailPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("findings");
      await refreshComplianceRecord();
    } catch (err) {
      if (handleAuthFailure(err)) {
        return;
      }
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(
          "Monthly allowance reached (20 / 20 checks). Contact sales or upgrade for unlimited reviews.",
        );
        await refreshComplianceRecord();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Email pre-send check failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleRunFullEmailCheck = async () => {
    const ctx = buildEmailContext();
    const body = emailBody.trim();
    if (!body && !ctx.subject) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await client.evaluate({
        document_text: body,
        email_context: ctx,
        has_counsel_signoff: hasCounselApproval,
        has_client_authority: hasClientApproval,
        include_repair_trace: showSuggestedFixes,
      });
      setEvaluation(res);
      setEmailPrecheck(res.precheck);
      setUsage(res.usage);
      setActiveView("findings");
      await refreshComplianceRecord();
    } catch (err) {
      if (handleAuthFailure(err)) {
        return;
      }
      if (err instanceof ApiError && err.status === 429) {
        setErrorMessage(
          "Monthly allowance reached (20 / 20 checks). Contact sales or upgrade for unlimited reviews.",
        );
        await refreshComplianceRecord();
      } else {
        setErrorMessage(err instanceof Error ? err.message : "Email pre-send check failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const hostChipLabel =
    host === "outlook"
      ? "Outlook Add-In"
      : host === "word"
        ? "Word Add-In"
        : "Browser Review";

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
          <span className="chip chip-accent" data-testid="host-badge">
            {hostChipLabel}
          </span>
          {isHostedMode && hostedJwt && (
            <button
              type="button"
              className="btn btn-compact"
              data-testid="btn-hosted-signout"
              onClick={handleHostedSignOut}
            >
              Sign Out
            </button>
          )}
        </div>
      </header>

      <NonAdvisoryBanner notice={boot.nonAdvisoryNotice} />

      {isHostedMode && !hostedJwt ? (
        <main className="main-content">
          {errorMessage && (
            <div className="alert-error" role="alert" data-testid="error-banner">
              {errorMessage}
            </div>
          )}
          <section className="panel hosted-signin-card" data-testid="hosted-signin-card">
            <div className="panel-header">
              <h2 className="panel-title">Sign in to ramen legal</h2>
              <span className="panel-meta">20 monthly reviews included</span>
            </div>
            <p className="signin-copy">
              Sign in with your ramen legal account to screen citations, confidentiality risks,
              cross-clause definitions, and client authority before filing or sending.
            </p>
            <p className="signin-meta">
              Your sign-in session stays strictly in memory (never written to browser storage or
              cookies) and zero raw privileged documents or emails are stored on our servers.
            </p>
            <div className="action-bar">
              <button
                type="button"
                className="btn btn-primary"
                data-testid="btn-hosted-signin"
                disabled={authBusy}
                onClick={() => void handleHostedSignIn()}
              >
                {authBusy ? "Waiting for sign-in..." : "Sign In"}
              </button>
            </div>
          </section>
        </main>
      ) : (
        <>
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
              <>
                <div className="surface-bar" role="tablist" aria-label="Review channel">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={reviewSurface === "document"}
                    data-testid="surface-document"
                    className={`surface-btn${reviewSurface === "document" ? " active" : ""}`}
                    onClick={() => setReviewSurface("document")}
                  >
                    Document &amp; Brief Review
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={reviewSurface === "email"}
                    data-testid="surface-email"
                    className={`surface-btn${reviewSurface === "email" ? " active" : ""}`}
                    onClick={() => setReviewSurface("email")}
                  >
                    Email Pre-Send (Outlook)
                  </button>
                </div>

                {reviewSurface === "document" ? (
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
                    onJumpToParagraph={(idx, paired, note) =>
                      void handleJumpToParagraph(idx, paired, note)
                    }
                  />
                ) : (
                  <EmailPreSendView
                    host={host}
                    emailScenarios={emailScenarios}
                    selectedEmailScenarioId={selectedEmailScenarioId}
                    toInput={emailTo}
                    ccInput={emailCc}
                    subjectInput={emailSubject}
                    attachmentsInput={emailAttachments}
                    internalDomainsInput={internalDomainsInput}
                    bodyInput={emailBody}
                    showSuggestedFixes={showSuggestedFixes}
                    hasCounselApproval={hasCounselApproval}
                    hasClientApproval={hasClientApproval}
                    precheck={emailPrecheck}
                    busy={busy}
                    hostStatus={emailHostStatus}
                    onChangeTo={(v) => {
                      setEmailTo(v);
                      setSelectedEmailScenarioId(null);
                    }}
                    onChangeCc={(v) => {
                      setEmailCc(v);
                      setSelectedEmailScenarioId(null);
                    }}
                    onChangeSubject={(v) => {
                      setEmailSubject(v);
                      setSelectedEmailScenarioId(null);
                    }}
                    onChangeAttachments={(v) => {
                      setEmailAttachments(v);
                      setSelectedEmailScenarioId(null);
                    }}
                    onChangeInternalDomains={setInternalDomainsInput}
                    onChangeBody={(v) => {
                      setEmailBody(v);
                      setSelectedEmailScenarioId(null);
                    }}
                    onToggleSuggestedFixes={setShowSuggestedFixes}
                    onToggleCounselApproval={setHasCounselApproval}
                    onToggleClientApproval={setHasClientApproval}
                    onReadOutlookDraft={() => void handleReadOutlookDraft()}
                    onQuickScanEmail={() => void handleQuickScanEmail()}
                    onRunFullEmailCheck={() => void handleRunFullEmailCheck()}
                    onLoadEmailScenario={handleLoadEmailScenario}
                    onRunEmailScenario={(s) => void handleRunEmailScenario(s)}
                  />
                )}
              </>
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
        </>
      )}
    </div>
  );
}
