import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("../web/node_modules/playwright-core");

const BASE_URL = process.env.WORKBENCH_URL || "http://127.0.0.1:8790";

const FORBIDDEN_VISIBLE_JARGON = [
  "FilingIntegrityGate",
  "PrivilegeWallGate",
  "BindingLegalActionGate",
  "BrainHarness",
  "Attach counsel Ed25519 sign-off",
  "Instant Layer 1 Pre-Check",
  "Latency",
  "ALLOW_TO_GATE",
  "DETECTED CATEGORIES",
  "BLOCKED_LOCAL",
  "BLOCKED_LIVE",
];

function findChromiumExecutable() {
  if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) {
    return process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  }
  const cacheDir = path.join(os.homedir(), "Library", "Caches", "ms-playwright");
  if (fs.existsSync(cacheDir)) {
    const dirs = fs
      .readdirSync(cacheDir)
      .filter((name) => name.startsWith("chromium_headless_shell-") || name.startsWith("chromium-"))
      .sort()
      .reverse();
    for (const dir of dirs) {
      const candidates = [
        path.join(cacheDir, dir, "chrome-headless-shell-mac-arm64", "chrome-headless-shell"),
        path.join(
          cacheDir,
          dir,
          "chrome-mac-arm64",
          "Google Chrome for Testing.app",
          "Contents",
          "MacOS",
          "Google Chrome for Testing",
        ),
        path.join(cacheDir, dir, "chrome-mac", "Chromium.app", "Contents", "MacOS", "Chromium"),
      ];
      for (const candidate of candidates) {
        if (fs.existsSync(candidate)) {
          return candidate;
        }
      }
    }
  }
  return undefined;
}

async function assertCleanLayoutAndCopy(page, label, width) {
  const metrics = await page.evaluate((jargonList) => {
    const doc = document.documentElement;
    const bodyText = document.body.innerText || "";
    const foundJargon = jargonList.filter((term) => bodyText.includes(term));
    const logo = document.querySelector('[data-testid="brand-logo"]');
    const logoLoaded = Boolean(logo && logo.complete && logo.naturalWidth > 0);
    const panels = Array.from(
      document.querySelectorAll(".panel, .light-well, .mono-block, .audit-row, .issue-card"),
    );
    const darkBoxes = [];
    for (const el of panels) {
      const bg = getComputedStyle(el).backgroundColor;
      const match = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
      if (match) {
        const lum = 0.2126 * Number(match[1]) + 0.7152 * Number(match[2]) + 0.0722 * Number(match[3]);
        if (lum < 180) {
          darkBoxes.push({ cls: el.className, bg, lum });
        }
      }
    }
    return {
      innerWidth: window.innerWidth,
      scrollWidth: doc.scrollWidth,
      logoLoaded,
      logoWidth: logo ? logo.naturalWidth : 0,
      foundJargon,
      darkBoxes,
    };
  }, FORBIDDEN_VISIBLE_JARGON);

  const overflow = Math.max(0, metrics.scrollWidth - metrics.innerWidth);
  if (overflow > 0) {
    throw new Error(
      `[${label} @ ${width}px] Horizontal overflow: scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`,
    );
  }
  if (!metrics.logoLoaded) {
    throw new Error(`[${label} @ ${width}px] Brand logo did not load (naturalWidth=${metrics.logoWidth})`);
  }
  if (metrics.foundJargon.length > 0) {
    throw new Error(
      `[${label} @ ${width}px] Developer jargon leaked into visible DOM: ${JSON.stringify(metrics.foundJargon)}`,
    );
  }
  if (metrics.darkBoxes.length > 0) {
    throw new Error(`[${label} @ ${width}px] Dark boxes detected: ${JSON.stringify(metrics.darkBoxes)}`);
  }
  return { label, width, overflow, logoWidth: metrics.logoWidth };
}

async function verifyViewport(browser, width, height, simulateWord) {
  const context = await browser.newContext({ viewport: { width, height } });
  const page = await context.newPage();

  if (simulateWord) {
    await page.addInitScript(() => {
      window.__wordJumpCalls = [];
      window.Office = {
        context: {
          host: "Word",
          requirements: { isSetSupported: () => true },
        },
      };
      window.Word = {
        run: async (cb) =>
          cb({
            document: {
              getSelection: () => ({
                text: "Section 1. Motion paragraph requiring [CITE] verification.",
                load: () => {},
              }),
              body: {
                text: "Active Word document body with [CITE] placeholder.",
                paragraphs: {
                  items: [
                    { text: "Section 1. Definitions.", getRange: () => ({ select: () => { window.__wordJumpCalls.push(1); }, font: {}, insertComment: () => {} }) },
                    { text: "Section 2. Authority.", getRange: () => ({ select: () => { window.__wordJumpCalls.push(2); }, font: {}, insertComment: () => {} }) },
                    { text: "Section 3. Unverified [CITE].", getRange: () => ({ select: () => { window.__wordJumpCalls.push(3); }, font: {}, insertComment: () => {} }) },
                    { text: "Section 4. Indemnification.", getRange: () => ({ select: () => { window.__wordJumpCalls.push(4); }, font: {}, insertComment: () => {} }) },
                    { text: "Section 5. Exposure.", getRange: () => ({ select: () => { window.__wordJumpCalls.push(5); }, font: {}, insertComment: () => {} }) },
                    { text: "Section 6. Waiver.", getRange: () => ({ select: () => { window.__wordJumpCalls.push(6); }, font: {}, insertComment: () => {} }) },
                  ],
                  load: () => {},
                },
                load: () => {},
                insertParagraph: () => ({ font: {} }),
              },
            },
            sync: async () => {},
          }),
      };
    });
  }

  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const checks = [];
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="view-review"]');

  if (simulateWord) {
    const badgeText = await page.locator(".chip-accent").innerText();
    if (!badgeText.includes("Word Add-In")) {
      throw new Error(`Expected Word Add-In badge, got ${badgeText}`);
    }
  }

  // View 1: Quick Scan on pre-loaded Multi-Section Sample Brief & 1-click Jump to Paragraph
  await page.click('[data-testid="btn-quick-scan"]');
  await page.waitForSelector('[data-testid="quick-scan-panel"]');
  await page.click('[data-testid="jump-para-4"]');
  const para4Highlighted = await page.locator('[data-testid="doc-para-4"]').getAttribute("data-highlighted");
  const para1Highlighted = await page.locator('[data-testid="doc-para-1"]').getAttribute("data-highlighted");
  if (para4Highlighted !== "true" || para1Highlighted !== "true") {
    throw new Error(
      `Expected cross-clause Jump to highlight paragraphs 1 and 4, got p1=${para1Highlighted} p4=${para4Highlighted}`,
    );
  }
  if (simulateWord) {
    const jumped = await page.evaluate(() => window.__wordJumpCalls || []);
    if (!jumped.includes(4)) {
      throw new Error(`Expected Word.run jump to paragraph 4, got ${JSON.stringify(jumped)}`);
    }
  }
  checks.push(await assertCleanLayoutAndCopy(page, "document-review-jump", width));

  // View 2: Full Check (BLOCK + Suggested Fixes + expandable Verification Certificate)
  await page.click('[data-testid="run-scenario-filing_unverified_cite"]');
  await page.waitForSelector('[data-testid="view-findings"]');
  await page.waitForSelector('[data-testid="suggested-fixes-panel"]');
  const blockLabel = (await page.locator('[data-testid="verdict-badge"]').innerText()).trim();
  if (blockLabel !== "Blocked: Action Needed") {
    throw new Error(`Expected 'Blocked: Action Needed', got '${blockLabel}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "findings-blocked", width));

  // Expand Verification Certificate cleanly
  await page.click('[data-testid="toggle-certificate"]');
  await page.waitForSelector('[data-testid="certificate-panel"]');
  checks.push(await assertCleanLayoutAndCopy(page, "findings-certificate", width));

  // Full Check ALLOW scenario
  await page.click('[data-testid="tab-review"]');
  await page.waitForSelector('[data-testid="run-scenario-filing_verified_brief"]');
  await page.click('[data-testid="run-scenario-filing_verified_brief"]');
  await page.waitForSelector('[data-testid="view-findings"]');
  const allowLabel = (await page.locator('[data-testid="verdict-badge"]').innerText()).trim();
  if (allowLabel !== "Ready for Review") {
    throw new Error(`Expected 'Ready for Review', got '${allowLabel}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "findings-ready", width));

  // View 3: Compliance Record
  await page.click('[data-testid="tab-record"]');
  await page.waitForSelector('[data-testid="view-record"]');
  await page.waitForSelector('[data-testid="audit-entry"]');
  await page.waitForSelector('[data-testid="shadow-card"]');
  checks.push(await assertCleanLayoutAndCopy(page, "compliance-record", width));

  if (consoleErrors.length > 0 || pageErrors.length > 0) {
    throw new Error(
      `Browser errors at ${width}px: console=${JSON.stringify(consoleErrors)} page=${JSON.stringify(pageErrors)}`,
    );
  }

  await context.close();
  return checks;
}

async function main() {
  const executablePath = findChromiumExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  try {
    const desktopChecks = await verifyViewport(browser, 1440, 900, false);
    const wordPaneChecks = await verifyViewport(browser, 320, 720, true);
    const allChecks = [...desktopChecks, ...wordPaneChecks];
    console.log(
      JSON.stringify(
        {
          ok: true,
          executable: executablePath || "default",
          passed_checks: allChecks.length,
          checks: allChecks,
        },
        null,
        2,
      ),
    );
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
