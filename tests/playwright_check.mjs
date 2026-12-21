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

async function verifyDesktopBrowser(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const checks = [];
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="view-review"]');

  // 1. Document Quick Scan + 1-click Jump to Paragraph
  await page.click('[data-testid="btn-quick-scan"]');
  await page.waitForSelector('[data-testid="quick-scan-panel"]');
  await page.click('[data-testid="jump-para-4"]');
  const p4 = await page.locator('[data-testid="doc-para-4"]').getAttribute("data-highlighted");
  const p1 = await page.locator('[data-testid="doc-para-1"]').getAttribute("data-highlighted");
  if (p4 !== "true" || p1 !== "true") {
    throw new Error(`Expected paired paragraph highlight (1 & 4), got p1=${p1} p4=${p4}`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "desktop-document-jump", 1440));

  // 2. Email Pre-Send surface in Browser Workbench
  await page.click('[data-testid="surface-email"]');
  await page.waitForSelector('[data-testid="view-email-presend"]');
  await page.click('[data-testid="btn-email-quick-scan"]');
  await page.waitForSelector('[data-testid="email-scan-panel"]');
  const emailBadge = (await page.locator('[data-testid="email-verdict-badge"]').innerText()).trim();
  if (emailBadge !== "Blocked: Action Needed") {
    throw new Error(`Expected 'Blocked: Action Needed' on email scan, got '${emailBadge}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "desktop-email-scan", 1440));

  // 3. Run Settlement Acceptance Email Scenario -> Supervising Attorney Approval Required
  await page.click('[data-testid="run-email-scenario-email_unauthorized_settlement_acceptance"]');
  await page.waitForSelector('[data-testid="view-findings"]');
  const holdLabel = (await page.locator('[data-testid="verdict-badge"]').innerText()).trim();
  if (holdLabel !== "Supervising Attorney Approval Required") {
    throw new Error(`Expected 'Supervising Attorney Approval Required', got '${holdLabel}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "desktop-email-findings", 1440));

  // 4. Expand Verification Certificate
  await page.click('[data-testid="toggle-certificate"]');
  await page.waitForSelector('[data-testid="certificate-panel"]');
  checks.push(await assertCleanLayoutAndCopy(page, "desktop-certificate", 1440));

  // 5. Compliance Record
  await page.click('[data-testid="tab-record"]');
  await page.waitForSelector('[data-testid="view-record"]');
  await page.waitForSelector('[data-testid="audit-entry"]');
  await page.waitForSelector('[data-testid="shadow-card"]');
  checks.push(await assertCleanLayoutAndCopy(page, "desktop-compliance-record", 1440));

  if (consoleErrors.length > 0 || pageErrors.length > 0) {
    throw new Error(
      `Desktop errors: console=${JSON.stringify(consoleErrors)} page=${JSON.stringify(pageErrors)}`,
    );
  }
  await context.close();
  return checks;
}

async function verifyWordPane320(browser) {
  const context = await browser.newContext({ viewport: { width: 320, height: 720 } });
  const page = await context.newPage();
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
            getSelection: () => ({ text: "Section 1. Draft [CITE].", load: () => {} }),
            body: {
              text: "Section 1. Draft [CITE].",
              paragraphs: {
                items: [1, 2, 3, 4, 5, 6].map((n) => ({
                  text: `Section ${n}. Sample.`,
                  getRange: () => ({
                    select: () => {
                      window.__wordJumpCalls.push(n);
                    },
                    font: {},
                    insertComment: () => {},
                  }),
                })),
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

  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const checks = [];
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="view-review"]');
  const badge = await page.locator('[data-testid="host-badge"]').innerText();
  if (!badge.includes("Word Add-In")) {
    throw new Error(`Expected Word Add-In badge, got ${badge}`);
  }
  await page.click('[data-testid="btn-quick-scan"]');
  await page.waitForSelector('[data-testid="quick-scan-panel"]');
  await page.click('[data-testid="jump-para-4"]');
  const jumped = await page.evaluate(() => window.__wordJumpCalls || []);
  if (!jumped.includes(4)) {
    throw new Error(`Expected Word jump to paragraph 4, got ${JSON.stringify(jumped)}`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "word-320-jump", 320));

  await page.click('[data-testid="run-scenario-filing_verified_brief"]');
  await page.waitForSelector('[data-testid="view-findings"]');
  checks.push(await assertCleanLayoutAndCopy(page, "word-320-findings", 320));

  if (consoleErrors.length > 0 || pageErrors.length > 0) {
    throw new Error(
      `Word 320 errors: console=${JSON.stringify(consoleErrors)} page=${JSON.stringify(pageErrors)}`,
    );
  }
  await context.close();
  return checks;
}

async function verifyOutlookPane320(browser) {
  const context = await browser.newContext({ viewport: { width: 320, height: 720 } });
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.Office = {
      AsyncResultStatus: { Succeeded: "succeeded" },
      CoercionType: { Text: "text" },
      context: {
        host: "Outlook",
        mailbox: {
          item: {
            to: {
              getAsync: (cb) =>
                cb({
                  status: "succeeded",
                  value: [
                    { emailAddress: "associate@firm.example" },
                    { emailAddress: "counsel@opposing.example" },
                  ],
                }),
            },
            cc: {
              getAsync: (cb) => cb({ status: "succeeded", value: [] }),
            },
            subject: {
              getAsync: (cb) =>
                cb({ status: "succeeded", value: "Attorney-Client Privileged Draft Memo" }),
            },
            body: {
              getAsync: (_mode, cb) =>
                cb({
                  status: "succeeded",
                  value:
                    "ATTORNEY-CLIENT PRIVILEGED AND CONFIDENTIAL. Internal defense assessment and bottom-line settlement reserve.",
                }),
            },
            attachments: [{ name: "Matter_2026_Privileged_Work_Product.docx" }],
          },
        },
      },
    };
  });

  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const checks = [];
  await page.goto(`${BASE_URL}/?host=outlook`, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="view-email-presend"]');
  const badge = await page.locator('[data-testid="host-badge"]').innerText();
  if (!badge.includes("Outlook Add-In")) {
    throw new Error(`Expected Outlook Add-In badge, got ${badge}`);
  }

  // Read mocked Office.context.mailbox.item and verify instant pre-send catch
  await page.click('[data-testid="btn-read-outlook"]');
  await page.waitForSelector('[data-testid="email-scan-panel"]');
  const verdict = (await page.locator('[data-testid="email-verdict-badge"]').innerText()).trim();
  if (verdict !== "Blocked: Action Needed") {
    throw new Error(`Expected 'Blocked: Action Needed' in Outlook pane, got '${verdict}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "outlook-320-compose", 320));

  // Run full pre-send check in 320px Outlook pane
  await page.click('[data-testid="btn-email-full-check"]');
  await page.waitForSelector('[data-testid="view-findings"]');
  const fullVerdict = (await page.locator('[data-testid="verdict-badge"]').innerText()).trim();
  if (fullVerdict !== "Blocked: Action Needed") {
    throw new Error(`Expected 'Blocked: Action Needed' on Outlook full check, got '${fullVerdict}'`);
  }
  checks.push(await assertCleanLayoutAndCopy(page, "outlook-320-findings", 320));

  // Compliance Record at 320px
  await page.click('[data-testid="tab-record"]');
  await page.waitForSelector('[data-testid="view-record"]');
  checks.push(await assertCleanLayoutAndCopy(page, "outlook-320-record", 320));

  if (consoleErrors.length > 0 || pageErrors.length > 0) {
    throw new Error(
      `Outlook 320 errors: console=${JSON.stringify(consoleErrors)} page=${JSON.stringify(pageErrors)}`,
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
    const desktopChecks = await verifyDesktopBrowser(browser);
    const wordChecks = await verifyWordPane320(browser);
    const outlookChecks = await verifyOutlookPane320(browser);
    const allChecks = [...desktopChecks, ...wordChecks, ...outlookChecks];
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
