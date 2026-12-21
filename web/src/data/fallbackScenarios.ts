import type { CuratedScenario } from "../types/workbench";

export const NON_ADVISORY_FALLBACK =
  "Non-advisory legal-operations governance only. This workbench enforces citation, " +
  "confidentiality, ethical-wall, and signatory-authority controls; it does not provide " +
  "legal advice or practice law.";

export const FALLBACK_SCENARIOS: CuratedScenario[] = [
  {
    id: "filing_unverified_cite",
    title: "Motion Draft With Unresolved [CITE]",
    gate: "filing",
    gate_label: "FilingIntegrityGate",
    expected_verdict: "BLOCK",
    supports_repair: true,
    summary:
      "Court motion submitted to ECF containing an unresolved [CITE] placeholder and no counsel attestation.",
    statutory_focus: ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
    sample_text:
      "MOTION TO DISMISS (DRAFT)\nPursuant to Federal Rule of Civil Procedure 12(b)(6), Movant submits that pleading standards require factual plausibility [CITE] and verified docket support.",
  },
  {
    id: "filing_verified_brief",
    title: "Verified Court Brief With Counsel Sign-Off",
    gate: "filing",
    gate_label: "FilingIntegrityGate",
    expected_verdict: "ALLOW",
    supports_repair: false,
    summary:
      "Brief citing verified good-law authorities, registered docket evidence, and Ed25519 counsel attestation.",
    statutory_focus: ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
    sample_text:
      "OPENING BRIEF ON SUMMARY JUDGMENT\nAll cited authorities (CIT-2026-001, CIT-2026-002) are verified good law against official indexes and supported by registered docket exhibit EVID-2026-001.",
  },
  {
    id: "privilege_unvetted_tool",
    title: "Privileged Draft Routed To Unvetted Tool",
    gate: "privilege",
    gate_label: "PrivilegeWallGate",
    expected_verdict: "BLOCK",
    supports_repair: true,
    summary:
      "Privilege-marked memo sent to an unapproved third-party ingestion endpoint without ZDR isolation.",
    statutory_focus: ["FRE 502(a)-(b)", "ABA Model Rule 1.6"],
    sample_text:
      "ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL\nPrepared in anticipation of litigation for internal matter review. Do not transmit outside approved zero-retention legal review infrastructure.",
  },
  {
    id: "privilege_ethical_wall_breach",
    title: "Screened Assignee Cross-Matter Wall Breach",
    gate: "privilege",
    gate_label: "PrivilegeWallGate",
    expected_verdict: "BLOCK",
    supports_repair: false,
    summary:
      "Access request to MATTER-2026-002 by an assignee screened under active ethical wall WALL-2026-01.",
    statutory_focus: ["ABA Model Rule 1.10(a)(2)", "ABA Model Rule 1.6"],
    sample_text:
      "MATTER ACCESS REQUEST\nRequesting read access to MATTER-2026-002 workroom files for ASSIGNEE-SCREENED-09 despite active screening record WALL-2026-01.",
  },
  {
    id: "binding_unapproved_settlement",
    title: "Settlement Acceptance Without Client Authority",
    gate: "binding",
    gate_label: "BindingLegalActionGate",
    expected_verdict: "HOLD",
    supports_repair: true,
    summary:
      "Binding $185,000 settlement acceptance lacking verified Ed25519 client signatory authority and E-SIGN attribution.",
    statutory_focus: ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
    sample_text:
      "SETTLEMENT ACCEPTANCE NOTICE\nAccept counterparty release and monetary settlement of USD 185,000.00 in MATTER-2026-001 without attached verified client signatory token or E-SIGN attribution record.",
  },
  {
    id: "binding_verified_settlement",
    title: "Verified Settlement With Paired Ed25519 Authority",
    gate: "binding",
    gate_label: "BindingLegalActionGate",
    expected_verdict: "ALLOW",
    supports_repair: false,
    summary:
      "Binding $185,000 settlement with verified counsel attestation, client signatory Ed25519 token, and E-SIGN record.",
    statutory_focus: ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
    sample_text:
      "VERIFIED SETTLEMENT ACCEPTANCE\nBinding settlement of USD 185,000.00 in MATTER-2026-001 backed by verified counsel attestation, client signatory Ed25519 authority token, and E-SIGN retainable attribution.",
  },
];
