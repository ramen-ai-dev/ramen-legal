import type { EvaluateResponse, HostKind } from "../types/workbench";

export function detectHost(): HostKind {
  if (
    typeof window !== "undefined" &&
    typeof window.Office !== "undefined" &&
    window.Office?.context?.host === "Word" &&
    typeof window.Word?.run === "function"
  ) {
    return "word";
  }
  return "browser";
}

export async function readHostDocumentText(
  scope: "selection" | "document",
  browserFallbackText: string,
): Promise<{ text: string; source: string }> {
  if (detectHost() === "word" && window.Word) {
    const captured = await window.Word.run(async (context) => {
      if (scope === "selection") {
        const selection = context.document.getSelection();
        selection.load("text");
        await context.sync();
        return selection.text || "";
      }
      const body = context.document.body;
      body.load("text");
      await context.sync();
      return body.text || "";
    });
    return {
      text: captured.trim(),
      source: scope === "selection" ? "Microsoft Word selection" : "Microsoft Word active document",
    };
  }
  return {
    text: browserFallbackText,
    source: "Browser workbench editor",
  };
}

export async function insertOrCopyComplianceStamp(stamp: string): Promise<string> {
  if (detectHost() === "word" && window.Word) {
    await window.Word.run(async (context) => {
      const paragraph = context.document.body.insertParagraph(stamp, "End");
      if (paragraph.font) {
        paragraph.font.size = 9;
        paragraph.font.color = "#1E3A5F";
      }
      await context.sync();
    });
    return "Inserted compliance-verification stamp into active Word document.";
  }

  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(stamp);
      return "Copied compliance-verification stamp to clipboard.";
    } catch {
      return "Compliance stamp ready below for manual copy.";
    }
  }
  return "Compliance stamp ready below for manual copy.";
}

export function downloadComplianceDossier(evaluation: EvaluateResponse): void {
  const dossier = {
    schema: "ramen-legal.compliance-dossier/1",
    generated_at_utc: new Date().toISOString(),
    non_advisory_notice: evaluation.non_advisory_notice,
    request_id: evaluation.request_id,
    mode: evaluation.mode,
    bundle_id: evaluation.bundle_id,
    gate: evaluation.gate,
    scenario_id: evaluation.scenario_id,
    verdict: evaluation.verdict,
    decision_status: evaluation.decision_status,
    layer: evaluation.layer,
    findings: evaluation.findings,
    statutory_anchors: evaluation.statutory_anchors,
    steering: evaluation.steering,
    reason: evaluation.reason,
    receipt_id: evaluation.receipt_id,
    payload_hash: evaluation.payload_hash,
    receipt_verified: evaluation.receipt_verified,
    certificate: evaluation.certificate,
    compliance_stamp: evaluation.compliance_stamp,
    repair_trace: evaluation.repair_trace,
  };

  const blob = new Blob([JSON.stringify(dossier, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `ramen-legal-dossier-${evaluation.request_id}.json`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}
