export type GateType = "filing" | "privilege" | "binding";
export type VerdictType = "ALLOW" | "BLOCK" | "HOLD";
export type DocumentStatus = "Verified" | "Flagged" | "Unverified: Manual Review";
export type CitationStatus = "Verified" | "Not Found" | "Unverified";
export type HostKind = "word" | "outlook" | "browser";
export type DeploymentMode = "local" | "hosted";
export type ActiveView = "review" | "findings" | "record";
export type ReviewSurface = "document" | "email";

export interface CuratedScenario {
  id: string;
  title: string;
  gate: GateType;
  gate_label: string;
  expected_verdict: VerdictType;
  supports_repair: boolean;
  summary: string;
  statutory_focus: string[];
  sample_text: string;
}

export interface EmailPreSendScenario {
  id: string;
  title: string;
  gate: "privilege" | "binding";
  gate_label: string;
  expected_verdict: VerdictType;
  expected_label: string;
  summary: string;
  to: string[];
  cc: string[];
  subject: string;
  attachment_names: string[];
  body: string;
  statutory_focus: string[];
}

export interface EmailContextPayload {
  to: string[];
  cc: string[];
  bcc?: string[];
  subject: string;
  attachment_names: string[];
  internal_domains: string[];
}

export interface EmailPreSendSummary {
  verdict: "ALLOW" | "REVIEW_RECIPIENT" | "HOLD" | "BLOCK";
  verdict_label: string;
  recommended_gate: "privilege" | "binding";
  has_external_recipients: boolean;
  external_recipient_count: number;
  internal_recipient_count: number;
  external_domain_count: number;
  mixed_internal_external: boolean;
  subject_has_privilege: boolean;
  body_has_privilege: boolean;
  body_has_implied_privilege: boolean;
  privileged_attachment_count: number;
  total_attachment_count: number;
  has_binding_authority_risk: boolean;
  privilege_categories: string[];
}

export interface SampleDocument {
  id: string;
  title: string;
  gate: GateType;
  summary: string;
  text: string;
}

export interface BootPayload {
  token: string;
  deploymentMode?: DeploymentMode;
  mode: "local" | "keyed";
  vertical: string;
  version: string;
  nonAdvisoryNotice: string;
  scenarios: CuratedScenario[];
  emailScenarios?: EmailPreSendScenario[];
  sampleDocument?: SampleDocument;
  defaultInternalDomains?: string[];
  publicOrigin?: string;
  clerkPublishableKey?: string;
  clerkFrontendApiUrl?: string;
}

export interface DocSectionMeta {
  paragraph_index: number;
  section_ref: string;
  heading: string | null;
  char_count: number;
}

export interface DefinedTermMeta {
  term: string;
  paragraph_index: number;
  section_ref: string;
  has_exclusion: boolean;
  has_cap: boolean;
}

export interface DependencyLinkMeta {
  source_paragraph: number;
  source_section: string;
  target_paragraph: number;
  target_section: string;
  link_type: "defined_term" | "cross_reference";
  label: string;
}

export interface CrossClauseContradictionMeta {
  code: string;
  definition_paragraph: number;
  operative_paragraph: number;
  term: string;
  summary: string;
  recommended_action: string;
  paired_paragraphs: number[];
}

export interface PrivilegeSignalMeta {
  category: string;
  signal_kind: "explicit" | "implied";
  paragraph_index: number;
  section_ref: string;
}

export interface AuthoritySignalMeta {
  paragraph_index: number;
  section_ref: string;
  summary: string;
}

export interface DocumentIntelReport {
  paragraph_count: number;
  sections: DocSectionMeta[];
  defined_terms: DefinedTermMeta[];
  dependency_links: DependencyLinkMeta[];
  contradictions: CrossClauseContradictionMeta[];
  privilege_signals: PrivilegeSignalMeta[];
  authority_signals: AuthoritySignalMeta[];
  cite_placeholder_paragraphs: number[];
}

export interface CitationItem {
  citation: string;
  kind: "case" | "usc" | "cfr" | "placeholder";
  status: CitationStatus;
  paragraph_index: number;
  section_ref: string;
  source: string;
  detail: string;
  url: string | null;
}

export interface CitationReport {
  total: number;
  verified_count: number;
  not_found_count: number;
  unverified_count: number;
  live_lookup_used: boolean;
  disclaimer: string;
  citations: CitationItem[];
}

export interface LawyerIssue {
  id: string;
  priority: number;
  severity: "block" | "review" | "info";
  category: string;
  title: string;
  what_is_wrong: string;
  what_to_do_next: string;
  paragraph_index: number | null;
  section_ref: string | null;
  paired_paragraphs: number[];
  statutory_anchors: string[];
}

export interface PrecheckFinding {
  category: string;
  source: string;
  field_path: string | null;
}

export interface PrecheckResponse {
  vertical: string;
  layer: number;
  elapsed_ms: number;
  document_status: DocumentStatus;
  has_privilege_markers: boolean;
  has_implied_privilege: boolean;
  categories: string[];
  findings: PrecheckFinding[];
  has_unresolved_cite_placeholders: boolean;
  unresolved_cite_count: number;
  recommended_action: string;
  doc_intel: DocumentIntelReport;
  citation_report: CitationReport;
  email_presend?: EmailPreSendSummary | null;
  issues: LawyerIssue[];
  non_advisory_notice: string;
}

export interface EnterpriseCta {
  label: string;
  url: string;
  contact: string;
  message: string;
}

export interface UsageResponse {
  vertical?: string;
  mode?: string;
  used: number;
  limit: number;
  remaining: number;
  period_utc: string;
  reset_at_utc: string;
  quota_exceeded: boolean;
  tier: string;
  enterprise_cta: EnterpriseCta;
  non_advisory_notice?: string;
}

export interface SchemaV5Certificate {
  id: string;
  kid: string;
  signature: string;
  canonical_payload: string;
  timestamp: string;
  schema_version: string;
}

export interface RepairTraceStep {
  step: number;
  phase: string;
  verdict: VerdictType;
  verdict_label?: string;
  layer: number | null;
  code: string;
  steering: string;
  receipt_id: string | null;
  receipt_verified: boolean;
  statutory_anchors: string[];
}

export interface RepairCheckpoint {
  seq: number;
  state_hash: string;
  action_hash: string;
  receipt_id: string;
  created_at: string;
}

export interface RepairTrace {
  run_id: string;
  status: string;
  turns: number;
  repair_loops: number;
  final_message: string;
  steps: RepairTraceStep[];
  checkpoints: RepairCheckpoint[];
}

export interface EvaluateResponse {
  request_id: string;
  gate: GateType;
  verdict: VerdictType;
  verdict_label: string;
  document_status: DocumentStatus;
  decision_status: string;
  executed: boolean;
  layer: number | null;
  reason: string | null;
  steering: string | null;
  findings: string[];
  statutory_anchors: string[];
  receipt_id: string | null;
  payload_hash: string | null;
  receipt_verified: boolean;
  certificate: SchemaV5Certificate | null;
  journal_seq: number | null;
  latency_ms: number;
  execution_ref: string | null;
  scenario_id: string | null;
  mode: string;
  bundle_id: string;
  paired_clause_paragraphs: number[];
  doc_intel: DocumentIntelReport;
  citation_report: CitationReport;
  email_presend?: EmailPreSendSummary | null;
  issues: LawyerIssue[];
  precheck: PrecheckResponse | null;
  repair_trace: RepairTrace | null;
  compliance_stamp: string;
  usage: UsageResponse;
  non_advisory_notice: string;
}

export interface AuditEntry {
  seq: number | null;
  ts: string | null;
  event: string | null;
  component: string | null;
  outcome: string | null;
  layer: number | null;
  request_id: string | null;
  findings: string[];
  receipt_id: string | null;
  payload_hash: string | null;
  entry_hash: string | null;
  prev_hash: string | null;
  statutory_anchors: string[];
  offline_ed25519_status: "verified" | "failed" | "not_applicable";
  offline_ed25519_reason: string | null;
}

export interface AuditResponse {
  vertical: string;
  mode: string;
  chain: {
    valid: boolean;
    entry_count: number;
    head_hash: string;
    problems: string[];
    verified_ed25519_receipts: number;
  };
  entries: AuditEntry[];
  non_advisory_notice: string;
}

export interface ShadowFindingCard {
  rank: number;
  occurrences: number;
  layer: number;
  bundle_id: string | null;
  tool_name: string | null;
  finding: string;
  statutory_anchors: string[];
  steering_directive: string | null;
  first_seen_at: string;
  last_seen_at: string;
  last_receipt_id: string | null;
  receipt_class: string | null;
}

export interface ShadowReportResponse {
  vertical: string;
  mode: string;
  report: {
    schema: string;
    title: string;
    generated_at: string;
    totals: {
      occurrences: number;
      candidates: number;
      distinct_classes: number;
      trial_occurrences: number;
    };
    by_layer: {
      layer_1_local_holds: { occurrences: number; classes: number };
      layer_2_live_blocks: { occurrences: number; classes: number };
    };
    by_tool: Record<string, number>;
    top_findings: ShadowFindingCard[];
    notes: string[];
  };
  cards: ShadowFindingCard[];
  non_advisory_notice: string;
}

export interface WordRangeLike {
  select: () => void;
  font?: { highlightColor?: string };
  insertComment?: (text: string) => void;
}

export interface WordParagraphLike {
  text: string;
  getRange: () => WordRangeLike;
}

export interface WordContextLike {
  document: {
    getSelection: () => { text: string; load: (prop: string) => void };
    body: {
      text: string;
      paragraphs?: {
        items: WordParagraphLike[];
        load: (prop: string) => void;
      };
      load: (prop: string) => void;
      insertParagraph: (text: string, location: string) => {
        font?: { size?: number; color?: string };
      };
    };
  };
  sync: () => Promise<void>;
}

export interface OfficeAsyncResultLike<T> {
  status: string;
  value: T;
}

export interface MailboxRecipientLike {
  emailAddress: string;
  displayName?: string;
}

export interface MailboxItemLike {
  to?: { getAsync: (cb: (res: OfficeAsyncResultLike<MailboxRecipientLike[]>) => void) => void };
  cc?: { getAsync: (cb: (res: OfficeAsyncResultLike<MailboxRecipientLike[]>) => void) => void };
  subject?: { getAsync: (cb: (res: OfficeAsyncResultLike<string>) => void) => void };
  body?: {
    getAsync: (
      coercionType: string,
      cb: (res: OfficeAsyncResultLike<string>) => void,
    ) => void;
  };
  getAttachmentsAsync?: (
    cb: (res: OfficeAsyncResultLike<Array<{ name?: string }>>) => void,
  ) => void;
  attachments?: Array<{ name?: string }>;
}

export interface OfficeDialogLike {
  addEventHandler: (
    eventType: string,
    handler: (arg: { message?: string; error?: number }) => void,
  ) => void;
  close: () => void;
}

export interface ClerkSessionLike {
  getToken: (options?: { skipCache?: boolean }) => Promise<string | null>;
}

export interface ClerkRuntimeLike {
  loaded?: boolean;
  version?: string;
  session?: ClerkSessionLike | null;
  load: (options?: { ui?: { ClerkUI?: unknown } }) => Promise<void>;
  handleRedirectCallback?: (params?: Record<string, unknown>) => Promise<unknown>;
  openSignIn: (options?: { fallbackRedirectUrl?: string }) => void;
  closeSignIn?: () => void;
  signOut: (options?: { redirectUrl?: string }) => Promise<void>;
  addListener: (cb: (state: { session?: ClerkSessionLike | null }) => void) => () => void;
}

declare global {
  interface Window {
    __WORKBENCH_BOOT__?: BootPayload;
    __internal_ClerkUICtor?: unknown;
    Clerk?: ClerkRuntimeLike;
    Office?: {
      AsyncResultStatus?: { Succeeded: string; Failed?: string };
      CoercionType?: { Text: string };
      EventType?: {
        DialogMessageReceived?: string;
        DialogEventReceived?: string;
      };
      context?: {
        host?: string;
        mailbox?: {
          item?: MailboxItemLike;
        };
        ui?: {
          displayDialogAsync?: (
            startAddress: string,
            options: { height?: number; width?: number; displayInIframe?: boolean },
            callback: (res: OfficeAsyncResultLike<OfficeDialogLike>) => void,
          ) => void;
          messageParent?: (message: string) => void;
        };
        requirements?: {
          isSetSupported?: (name: string, minVersion: string) => boolean;
        };
      };
      onReady?: (cb: () => void) => void;
    };
    Word?: {
      run: <T>(callback: (context: WordContextLike) => Promise<T>) => Promise<T>;
    };
  }
}
