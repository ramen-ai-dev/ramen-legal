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
      source: scope === "selection" ? "Word selection" : "Word document",
    };
  }
  return {
    text: browserFallbackText,
    source: "Document editor",
  };
}

export async function jumpToWordParagraph(
  paragraphIndex: number,
  commentNote?: string,
): Promise<string> {
  if (detectHost() !== "word" || !window.Word) {
    return `Highlighted Paragraph ${paragraphIndex} in document preview.`;
  }

  const supportsComments = Boolean(
    window.Office?.context?.requirements?.isSetSupported?.("WordApi", "1.4"),
  );

  let commented = false;
  await window.Word.run(async (context) => {
    const paragraphs = context.document.body.paragraphs;
    if (!paragraphs) {
      return;
    }
    paragraphs.load("text");
    await context.sync();
    const nonEmpty = paragraphs.items.filter((p) => p.text && p.text.trim().length > 0);
    const target = nonEmpty[Math.max(0, Math.min(paragraphIndex - 1, nonEmpty.length - 1))];
    if (!target) {
      return;
    }
    const range = target.getRange();
    range.select();
    if (range.font) {
      range.font.highlightColor = "Yellow";
    }
    if (supportsComments && commentNote && typeof range.insertComment === "function") {
      try {
        range.insertComment(commentNote);
        commented = true;
      } catch {
        commented = false;
      }
    }
    await context.sync();
  });

  return commented
    ? `Highlighted Paragraph ${paragraphIndex} in Word and added a review comment.`
    : `Scrolled to and highlighted Paragraph ${paragraphIndex} in Word.`;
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
    return "Inserted verification stamp at the end of the Word document.";
  }

  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(stamp);
      return "Copied verification stamp to clipboard.";
    } catch {
      return "Verification stamp ready below.";
    }
  }
  return "Verification stamp ready below.";
}

export function downloadComplianceDossier(evaluation: EvaluateResponse): void {
  const dossier = {
    schema: "ramen-legal.compliance-dossier/2",
    generated_at_utc: new Date().toISOString(),
    non_advisory_notice: evaluation.non_advisory_notice,
    request_id: evaluation.request_id,
    verdict: evaluation.verdict_label,
    document_status: evaluation.document_status,
    statutory_anchors: evaluation.statutory_anchors,
    issues: evaluation.issues,
    citation_report: evaluation.citation_report,
    receipt_id: evaluation.receipt_id,
    payload_hash: evaluation.payload_hash,
    receipt_verified: evaluation.receipt_verified,
    certificate: evaluation.certificate,
    compliance_stamp: evaluation.compliance_stamp,
  };

  const blob = new Blob([JSON.stringify(dossier, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `ramen-legal-review-${evaluation.request_id}.json`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}
