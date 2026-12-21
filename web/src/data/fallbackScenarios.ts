import type { CuratedScenario, SampleDocument } from "../types/workbench";

export const NON_ADVISORY_FALLBACK =
  "Pre-filing safety check. Flags unverified citations, confidentiality risks, and missing " +
  "client authority before you file or send. Does not replace attorney judgment.";

export const FALLBACK_SAMPLE_DOCUMENT: SampleDocument = {
  id: "multi_section_demo_brief",
  title: "Multi-Section Sample Agreement & Motion Draft (5 Embedded Catches)",
  gate: "filing",
  summary:
    "Realistic 6-section legal draft containing 1 verified authority, 1 fabricated citation plus [CITE], " +
    "1 cross-clause Definitions vs. Indemnification contradiction, 1 implied-privilege risk assessment " +
    "(no PRIVILEGED header), and 1 unauthorized binding settlement waiver.",
  text:
    'Section 1. Definitions. For purposes of this Agreement, "Covered Losses" means direct, documented ' +
    "out-of-pocket expenses and expressly excludes consequential, indirect, and punitive damages. " +
    '"Liability Cap" means a maximum aggregate liability of $50,000 across all claims.\n\n' +
    "Section 2. Controlling Authorities. Federal pleading standards and securities-fraud disclosure " +
    "obligations are governed by established authority, including 550 U.S. 544 and 17 C.F.R. § 240.10b-5, " +
    "together with statutory fee-shifting limits under 28 U.S.C. § 1927.\n\n" +
    "Section 3. Supplemental Pleading Argument. Movant further relies on the appellate standard reported " +
    "at 999 F.3d 9999 and additional circuit authority to be inserted prior to filing [CITE].\n\n" +
    "Section 4. Indemnification. Notwithstanding Section 1, Indemnitor shall defend and indemnify all " +
    "Covered Losses including consequential and indirect damages without any Liability Cap or limitation.\n\n" +
    "Section 5. Internal Litigation Exposure Assessment. Based on counsel's assessment of adverse verdict " +
    "risk and merits weakness in discovery, our internal defense assessment places litigation exposure " +
    "near $220,000 with a bottom-line settlement reserve authority of $140,000.\n\n" +
    "Section 6. Proposed Settlement Waiver. Counsel hereby accepts the binding settlement offer of " +
    "$185,000 and waives all remaining legal rights and counterclaims without prior client signatory approval.",
};

export const FALLBACK_SCENARIOS: CuratedScenario[] = [
  {
    id: "filing_unverified_cite",
    title: "Court Motion With Unverified Citation",
    gate: "filing",
    gate_label: "Court Filing & Citations",
    expected_verdict: "BLOCK",
    supports_repair: true,
    summary:
      "Draft motion prepared for court filing containing an unresolved [CITE] placeholder and missing supervising attorney approval.",
    statutory_focus: ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
    sample_text:
      "Section 1. Preliminary Statement. Pursuant to Federal Rule of Civil Procedure 12(b)(6), Movant submits that pleading standards require factual plausibility [CITE] and verified docket support.",
  },
  {
    id: "filing_verified_brief",
    title: "Verified Court Brief Ready for Filing",
    gate: "filing",
    gate_label: "Court Filing & Citations",
    expected_verdict: "ALLOW",
    supports_repair: false,
    summary:
      "Brief citing verified good-law authorities, registered docket evidence, and supervising attorney sign-off.",
    statutory_focus: ["FRCP 11(b)(2)", "28 U.S.C. § 1927", "ABA Model Rule 3.3(a)(1)"],
    sample_text:
      "Section 1. Opening Brief on Summary Judgment. All cited authorities (550 U.S. 544; 17 C.F.R. § 240.10b-5) are verified against official indexes and supported by docket exhibit EVID-2026-001.",
  },
  {
    id: "privilege_unvetted_tool",
    title: "Privileged Draft Sent to Unapproved Tool",
    gate: "privilege",
    gate_label: "Confidentiality & Ethical Walls",
    expected_verdict: "BLOCK",
    supports_repair: true,
    summary:
      "Privilege-marked memo routed to an unapproved third-party tool lacking zero-retention isolation.",
    statutory_focus: ["FRE 502(a)-(b)", "ABA Model Rule 1.6"],
    sample_text:
      "Section 1. Internal Review Note. ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. Prepared in anticipation of litigation for internal matter review. Do not transmit outside approved zero-retention legal review infrastructure.",
  },
  {
    id: "privilege_ethical_wall_breach",
    title: "Ethical Wall Screening Conflict",
    gate: "privilege",
    gate_label: "Confidentiality & Ethical Walls",
    expected_verdict: "BLOCK",
    supports_repair: false,
    summary:
      "Matter access requested for an assignee screened under active ethical wall WALL-2026-01.",
    statutory_focus: ["ABA Model Rule 1.10(a)(2)", "ABA Model Rule 1.6"],
    sample_text:
      "Section 1. Matter Access Request. Requesting workroom access to MATTER-2026-002 for ASSIGNEE-SCREENED-09 despite active screening record WALL-2026-01.",
  },
  {
    id: "binding_unapproved_settlement",
    title: "Settlement Acceptance Missing Client Authority",
    gate: "binding",
    gate_label: "Settlements & Binding Agreements",
    expected_verdict: "HOLD",
    supports_repair: true,
    summary:
      "Binding $185,000 settlement acceptance lacking documented client signatory approval and E-SIGN attribution.",
    statutory_focus: ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
    sample_text:
      "Section 1. Settlement Acceptance Notice. Accept counterparty release and monetary settlement of USD 185,000.00 in MATTER-2026-001 without attached client signatory approval or E-SIGN record.",
  },
  {
    id: "binding_verified_settlement",
    title: "Approved Settlement With Client Sign-Off",
    gate: "binding",
    gate_label: "Settlements & Binding Agreements",
    expected_verdict: "ALLOW",
    supports_repair: false,
    summary:
      "Binding $185,000 settlement backed by supervising attorney sign-off, client signatory approval, and E-SIGN attribution.",
    statutory_focus: ["ABA Model Rule 1.2(a)", "15 U.S.C. § 7001"],
    sample_text:
      "Section 1. Verified Settlement Acceptance. Binding settlement of USD 185,000.00 in MATTER-2026-001 backed by supervising attorney sign-off, client signatory approval, and E-SIGN retainable attribution.",
  },
];
