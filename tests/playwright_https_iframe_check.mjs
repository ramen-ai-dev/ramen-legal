import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("../web/node_modules/playwright-core");

const HTTPS_URL = process.env.HTTPS_WORKBENCH_URL || "https://localhost:8790";
const PARENT_PORT = Number(process.env.PARENT_PORT || "18799");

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

function startParentServer(port, iframeSrc) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((_req, res) => {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end(
        `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Cross-Origin Office Host</title></head>` +
          `<body style="margin:0;padding:12px;">` +
          `<iframe id="office-frame" src="${iframeSrc}" style="width:420px;height:760px;border:1px solid #ccc;"></iframe>` +
          `</body></html>`,
      );
    });
    server.on("error", reject);
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}

async function main() {
  const iframeSrc = `${HTTPS_URL}/?host=word`;
  const parentServer = await startParentServer(PARENT_PORT, iframeSrc);
  const executablePath = findChromiumExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  try {
    // 1. Standalone top-level HTTPS page: zero external office.js requests
    const standaloneCtx = await browser.newContext({
      ignoreHTTPSErrors: true,
      viewport: { width: 1440, height: 900 },
    });
    const standalonePage = await standaloneCtx.newPage();
    let standaloneOfficeJsCalls = 0;
    const standaloneErrors = [];
    standalonePage.on("request", (req) => {
      if (req.url().includes("appsforoffice.microsoft.com")) {
        standaloneOfficeJsCalls += 1;
      }
    });
    standalonePage.on("console", (msg) => {
      if (msg.type() === "error") standaloneErrors.push(msg.text());
    });
    standalonePage.on("pageerror", (err) => standaloneErrors.push(String(err)));

    await standalonePage.goto(`${HTTPS_URL}/`, { waitUntil: "networkidle" });
    await standalonePage.waitForSelector('[data-testid="view-review"]');
    if (standaloneOfficeJsCalls !== 0) {
      throw new Error(`Standalone top-level browser unexpectedly requested office.js (${standaloneOfficeJsCalls})`);
    }
    if (standaloneErrors.length > 0) {
      throw new Error(`Standalone HTTPS errors: ${JSON.stringify(standaloneErrors)}`);
    }
    await standaloneCtx.close();

    // 2. Real Cross-Origin Iframe (http://127.0.0.1:<port> -> https://localhost:8790/?host=word)
    const iframeCtx = await browser.newContext({
      ignoreHTTPSErrors: true,
      viewport: { width: 1280, height: 900 },
    });
    const page = await iframeCtx.newPage();
    const consoleErrors = [];
    const pageErrors = [];
    const observedApiCalls = [];
    const headerPromises = [];
    let officeJsIntercepted = false;

    // Simulate offline Office.js response cleanly so test runs offline with 0 network flake
    // while verifying office.js is conditionally requested and Office.onReady degrades cleanly.
    await page.route("https://appsforoffice.microsoft.com/lib/1/hosted/office.js", async (route) => {
      officeJsIntercepted = true;
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: "window.Office={onReady:function(cb){if(typeof cb==='function'){cb({host:null,platform:null});}return Promise.resolve({host:null,platform:null});}};",
      });
    });

    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(String(err)));

    page.on("response", (resp) => {
      const req = resp.request();
      if (req.url().includes("/api/")) {
        headerPromises.push(
          req.allHeaders().then((hdrs) => {
            observedApiCalls.push({
              method: req.method(),
              path: new URL(req.url()).pathname,
              status: resp.status(),
              secFetchSite: hdrs["sec-fetch-site"] || null,
              origin: hdrs["origin"] || null,
              hasToken: Boolean(hdrs["x-workbench-token"]),
            });
          }),
        );
      }
    });

    await page.goto(`http://127.0.0.1:${PARENT_PORT}/`, { waitUntil: "networkidle" });
    const frame = page.frameLocator("#office-frame");
    await frame.locator('[data-testid="view-review"]').waitFor({ timeout: 10000 });

    // Run /api/precheck inside cross-origin HTTPS iframe
    await frame.locator('[data-testid="btn-quick-scan"]').click();
    await frame.locator('[data-testid="quick-scan-panel"]').waitFor({ timeout: 10000 });

    // Run /api/evaluate inside cross-origin HTTPS iframe
    await frame.locator('[data-testid="run-scenario-filing_verified_brief"]').click();
    await frame.locator('[data-testid="view-findings"]').waitFor({ timeout: 10000 });
    const verdict = (await frame.locator('[data-testid="verdict-badge"]').innerText()).trim();
    if (verdict !== "Ready for Review") {
      throw new Error(`Expected 'Ready for Review' inside HTTPS iframe, got '${verdict}'`);
    }

    if (!officeJsIntercepted) {
      throw new Error("Expected conditional office.js request inside framed ?host=word page");
    }

    await Promise.all(headerPromises);

    const precheckCall = observedApiCalls.find((c) => c.path === "/api/precheck");
    const evalCall = observedApiCalls.find((c) => c.path === "/api/evaluate");
    if (!precheckCall || precheckCall.status !== 200 || precheckCall.origin !== HTTPS_URL || !precheckCall.hasToken) {
      throw new Error(`Unexpected iframe /api/precheck call: ${JSON.stringify(precheckCall)}`);
    }
    if (!evalCall || evalCall.status !== 200 || evalCall.origin !== HTTPS_URL || !evalCall.hasToken) {
      throw new Error(`Unexpected iframe /api/evaluate call: ${JSON.stringify(evalCall)}`);
    }
    if (observedApiCalls.some((c) => c.status !== 200)) {
      throw new Error(`Non-200 API response inside iframe: ${JSON.stringify(observedApiCalls)}`);
    }
    if (consoleErrors.length > 0 || pageErrors.length > 0) {
      throw new Error(
        `Console/page errors inside HTTPS iframe: console=${JSON.stringify(consoleErrors)} page=${JSON.stringify(pageErrors)}`,
      );
    }

    // 3. Verify explicit wire-level Sec-Fetch-Site: cross-site + Office CORS + CSP over real HTTPS TLS
    const iframeToken = await page
      .frame({ url: /localhost:8790/ })
      .evaluate(() => window.__WORKBENCH_BOOT__ && window.__WORKBENCH_BOOT__.token);
    if (!iframeToken) {
      throw new Error("Missing injected workbench token inside HTTPS iframe");
    }

    const reqApi = iframeCtx.request;
    const crossSiteAllowed = await reqApi.post(`${HTTPS_URL}/api/precheck`, {
      data: { text: "cross-site framed check" },
      headers: {
        "X-Workbench-Token": iframeToken,
        Origin: HTTPS_URL,
        "Sec-Fetch-Site": "cross-site",
      },
    });
    if (crossSiteAllowed.status() !== 200) {
      throw new Error(`Expected 200 on cross-site loopback+token, got ${crossSiteAllowed.status()}`);
    }

    const crossSiteNoToken = await reqApi.post(`${HTTPS_URL}/api/precheck`, {
      data: { text: "missing token" },
      headers: {
        Origin: HTTPS_URL,
        "Sec-Fetch-Site": "cross-site",
      },
    });
    if (crossSiteNoToken.status() !== 403) {
      throw new Error(`Expected 403 on cross-site missing token, got ${crossSiteNoToken.status()}`);
    }

    const crossSiteBadOrigin = await reqApi.post(`${HTTPS_URL}/api/precheck`, {
      data: { text: "bad origin" },
      headers: {
        "X-Workbench-Token": iframeToken,
        Origin: "https://outlook.office.com",
        "Sec-Fetch-Site": "cross-site",
      },
    });
    if (crossSiteBadOrigin.status() !== 403) {
      throw new Error(`Expected 403 on cross-site non-loopback Origin, got ${crossSiteBadOrigin.status()}`);
    }

    const officeIcon = await reqApi.get(`${HTTPS_URL}/word-addin/assets/icon-32.png`, {
      headers: { Origin: "https://word-edit.officeapps.live.com" },
    });
    if (
      officeIcon.status() !== 200 ||
      officeIcon.headers()["access-control-allow-origin"] !== "https://word-edit.officeapps.live.com"
    ) {
      throw new Error(`Unexpected Office static icon CORS response: ${officeIcon.status()}`);
    }

    const rootResp = await reqApi.get(`${HTTPS_URL}/`);
    const csp = rootResp.headers()["content-security-policy"] || "";
    if (!csp.includes("frame-ancestors") || !csp.includes("https://*.officeapps.live.com")) {
      throw new Error(`Missing Office frame-ancestors CSP on HTTPS root: ${csp}`);
    }

    console.log(
      JSON.stringify(
        {
          ok: true,
          standalone_office_js_calls: standaloneOfficeJsCalls,
          iframe_office_js_loaded: officeJsIntercepted,
          iframe_api_calls: observedApiCalls.length,
          cross_site_loopback_token_status: crossSiteAllowed.status(),
          cross_site_missing_token_status: crossSiteNoToken.status(),
          cross_site_bad_origin_status: crossSiteBadOrigin.status(),
          office_static_cors_status: officeIcon.status(),
          csp_frame_ancestors_ok: true,
          verdict,
          console_errors: consoleErrors.length,
          page_errors: pageErrors.length,
        },
        null,
        2,
      ),
    );
    await iframeCtx.close();
  } finally {
    await browser.close();
    parentServer.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
