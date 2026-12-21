import type {
  AuditResponse,
  BootPayload,
  EmailContextPayload,
  EvaluateResponse,
  GateType,
  PrecheckResponse,
  ShadowReportResponse,
  UsageResponse,
} from "../types/workbench";
import {
  DEFAULT_INTERNAL_DOMAINS,
  FALLBACK_EMAIL_SCENARIOS,
  FALLBACK_SAMPLE_DOCUMENT,
  FALLBACK_SCENARIOS,
  NON_ADVISORY_FALLBACK,
} from "../data/fallbackScenarios";

export function readBootPayload(): BootPayload {
  const boot = typeof window !== "undefined" ? window.__WORKBENCH_BOOT__ : undefined;
  if (boot && typeof boot.token === "string") {
    return {
      ...boot,
      sampleDocument: boot.sampleDocument ?? FALLBACK_SAMPLE_DOCUMENT,
      emailScenarios: boot.emailScenarios ?? FALLBACK_EMAIL_SCENARIOS,
      defaultInternalDomains: boot.defaultInternalDomains ?? DEFAULT_INTERNAL_DOMAINS,
    };
  }
  return {
    token: "",
    mode: "local",
    vertical: "legal",
    version: "0.1.0",
    nonAdvisoryNotice: NON_ADVISORY_FALLBACK,
    scenarios: FALLBACK_SCENARIOS,
    emailScenarios: FALLBACK_EMAIL_SCENARIOS,
    sampleDocument: FALLBACK_SAMPLE_DOCUMENT,
    defaultInternalDomains: DEFAULT_INTERNAL_DOMAINS,
  };
}

export class ApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload: unknown) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

export interface EvaluatePayload {
  gate?: GateType;
  scenario_id?: string;
  document_text?: string;
  channel?: string;
  has_counsel_signoff?: boolean;
  has_client_authority?: boolean;
  include_repair_trace?: boolean;
  verify_citations?: boolean;
  email_context?: EmailContextPayload;
}

export class VerticalWorkbenchClient {
  private readonly token: string;

  constructor(token: string) {
    this.token = token;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);
    if (this.token) {
      headers.set("X-Workbench-Token", this.token);
    }
    if (init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const response = await fetch(path, {
      ...init,
      headers,
      credentials: "same-origin",
    });
    const text = await response.text();
    let parsed: unknown = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = { detail: text };
    }
    if (!response.ok) {
      const detail =
        typeof parsed === "object" &&
        parsed !== null &&
        "detail" in parsed &&
        typeof (parsed as { detail?: unknown }).detail === "string"
          ? (parsed as { detail: string }).detail
          : `Request failed with status ${response.status}`;
      throw new ApiError(response.status, detail, parsed);
    }
    return parsed as T;
  }

  precheck(
    text: string,
    verifyCitations = false,
    knownConfidentialTerms: string[] = [],
    emailContext?: EmailContextPayload,
  ): Promise<PrecheckResponse> {
    return this.request<PrecheckResponse>("/api/precheck", {
      method: "POST",
      body: JSON.stringify({
        text,
        verify_citations: verifyCitations,
        known_confidential_terms: knownConfidentialTerms,
        ...(emailContext ? { email_context: emailContext } : {}),
      }),
    });
  }

  evaluate(payload: EvaluatePayload): Promise<EvaluateResponse> {
    return this.request<EvaluateResponse>("/api/evaluate", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  audit(): Promise<AuditResponse> {
    return this.request<AuditResponse>("/api/audit", { method: "GET" });
  }

  shadowReport(): Promise<ShadowReportResponse> {
    return this.request<ShadowReportResponse>("/api/shadow-report", { method: "GET" });
  }

  usage(): Promise<UsageResponse> {
    return this.request<UsageResponse>("/api/usage", { method: "GET" });
  }
}
