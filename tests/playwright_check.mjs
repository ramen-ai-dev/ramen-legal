import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("../web/node_modules/playwright-core");

const BASE_URL = process.env.WORKBENCH_URL || "http://127.0.0.1:8790";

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
        path.join(cacheDir, dir, "chrome-mac-arm64", "Google Chrome for Testing.app", "Contents", "MacOS", "Google Chrome for Testing"),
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

async function assertNoOverflowAndLightTheme(page, label, width) {
  const metrics = await page.evaluate(() => {
    const doc = document.documentElement;
    const bodyBg = getComputedStyle(document.body).backgroundColor;
    const panels = Array.from(document.querySelectorAll(".panel, .light-well, .mono-block, .audit-row"));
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
      bodyBg,
      darkBoxes,
    };
  });

  const overflow = Math.max(0, metrics.scrollWidth - metrics.innerWidth);
  if (overflow > 0) {
    throw new Error(
      `[${label} @ ${width}px] Horizontal overflow detected: scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`,
    );
  }
  if (metrics.darkBoxes.length > 0) {
    throw new Error(`[${label} @ ${width}px] Dark boxes detected: ${JSON.stringify(metrics.darkBoxes)}`);
  }
  return { label, width, overflow, bodyBg: metrics.bodyBg };
}

async function verifyViewport(browser, width, height, simulateWord) {
  const context = await browser.newContext({ viewport: { width, height } });
  const page = await context.newPage();

  if (simulateWord) {
    await page.addInitScript(() => {
      window.Office = { context: { host: "Word" } };
      window.Word = {
        run: async (cb) =>
          cb({
            document: {
              getSelection: () => ({
                text: "ATTORNEY-CLIENT PRIVILEGED draft paragraph with [CITE].",
                load: () => {},
              }),
              body: {
                text: "Active Word document body with [CITE] placeholder.",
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
  await page.waitForSelector('[data-testid="view-workflow"]');

  if (simulateWord) {
    const badgeText = await page.locator(".chip-accent").innerText();
    if (!badgeText.includes("Word Add-In")) {
      throw new Error(`Expected Word Add-In badge, got ${badgeText}`);
    }
  }

  // View 1: Workflow & Pre-Check
  await page.click('[data-testid="btn-precheck"]');
  await page.waitForSelector('[data-testid="precheck-panel"]');
  checks.push(await assertNoOverflowAndLightTheme(page, "workflow", width));

  // View 2: Live Governance & Trace (BLOCK + BrainHarness repair trace)
  await page.click('[data-testid="run-scenario-filing_unverified_cite"]');
  await page.waitForSelector('[data-testid="view-governance"]');
  await page.waitForSelector('[data-testid="repair-trace"]');
  const blockBadge = await page.locator('[data-testid="verdict-badge"]').innerText();
  if (blockBadge.trim() !== "BLOCK") {
    throw new Error(`Expected BLOCK verdict, got ${blockBadge}`);
  }
  checks.push(await assertNoOverflowAndLightTheme(page, "governance-block", width));

  // Switch back and evaluate ALLOW scenario to inspect verified Schema V5 certificate
  await page.click('[data-testid="tab-workflow"]');
  await page.waitForSelector('[data-testid="run-scenario-filing_verified_brief"]');
  await page.click('[data-testid="run-scenario-filing_verified_brief"]');
  await page.waitForSelector('[data-testid="view-governance"]');
  const allowBadge = await page.locator('[data-testid="verdict-badge"]').innerText();
  if (allowBadge.trim() !== "ALLOW") {
    throw new Error(`Expected ALLOW verdict, got ${allowBadge}`);
  }
  checks.push(await assertNoOverflowAndLightTheme(page, "governance-allow", width));

  // View 3: Audit Ledger & Shadow Report
  await page.click('[data-testid="tab-audit"]');
  await page.waitForSelector('[data-testid="view-audit"]');
  await page.waitForSelector('[data-testid="audit-entry"]');
  await page.waitForSelector('[data-testid="shadow-card"]');
  checks.push(await assertNoOverflowAndLightTheme(page, "audit-shadow", width));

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
