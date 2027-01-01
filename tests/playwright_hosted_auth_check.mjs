import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("../web/node_modules/playwright-core");

const REPO_ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const TEST_ISSUER = "https://clerk.legal.example";
const TEST_KID = "hosted-smoke-kid-1";

function b64url(buf) {
  return Buffer.from(buf)
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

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

function createRsaSigner() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync("rsa", {
    modulusLength: 2048,
  });
  const pubJwk = publicKey.export({ format: "jwk" });
  const jwks = {
    keys: [
      {
        ...pubJwk,
        kid: TEST_KID,
        alg: "RS256",
        use: "sig",
      },
    ],
  };

  function signJwt({ sub, iss = TEST_ISSUER, expOffsetSec = 300 }) {
    const now = Math.floor(Date.now() / 1000);
    const header = { alg: "RS256", typ: "JWT", kid: TEST_KID };
    const payload = {
      sub,
      iss,
      iat: now - 5,
      exp: now + expOffsetSec,
    };
    const headSeg = b64url(JSON.stringify(header));
    const bodySeg = b64url(JSON.stringify(payload));
    const signer = crypto.createSign("RSA-SHA256");
    signer.update(`${headSeg}.${bodySeg}`);
    signer.end();
    const sig = signer.sign(privateKey);
    return `${headSeg}.${bodySeg}.${b64url(sig)}`;
  }

  return { jwks, signJwt };
}

function startMockJwksServer(jwks) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      if (req.url === "/.well-known/jwks.json") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(jwks));
        return;
      }
      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "not_found" }));
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = http.createServer();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

async function waitForHealth(baseUrl, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${baseUrl}/health`);
      if (res.status === 200) {
        return await res.json();
      }
    } catch {
      // retry until listening
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for ${baseUrl}/health`);
}

async function main() {
  const { jwks, signJwt } = createRsaSigner();
  const { server: jwksServer, port: jwksPort } = await startMockJwksServer(jwks);
  const appPort = await getFreePort();
  const baseUrl = `http://127.0.0.1:${appPort}`;
  const tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "ramen-hosted-e2e-"));

  const serverProc = spawn(
    path.join(REPO_ROOT, ".venv", "bin", "python"),
    [
      "-m",
      "api.server",
      "--mode",
      "hosted",
      "--local",
      "--host",
      "127.0.0.1",
      "--port",
      String(appPort),
      "--public-origin",
      baseUrl,
      "--allow-missing-forwarded-proto-for-tests",
      "--data-dir",
      tmpDataDir,
    ],
    {
      cwd: REPO_ROOT,
      env: {
        ...process.env,
        CLERK_JWKS_URL: `http://127.0.0.1:${jwksPort}/.well-known/jwks.json`,
        CLERK_ISSUER: TEST_ISSUER,
        CLERK_PUBLISHABLE_KEY: "pk_test_local_hosted_smoke",
        CLERK_FRONTEND_API_URL: "https://clerk.legal.example",
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );

  let serverLogs = "";
  serverProc.stdout.on("data", (d) => {
    serverLogs += d.toString();
  });
  serverProc.stderr.on("data", (d) => {
    serverLogs += d.toString();
  });

  const executablePath = findChromiumExecutable();
  let browser = null;

  try {
    const health = await waitForHealth(baseUrl);
    if (health.status !== "ok" || health.mode !== "hosted") {
      throw new Error(`Unexpected /health payload: ${JSON.stringify(health)}`);
    }

    // 1. Live HTTP hosted auth & quota checks against real uvicorn --mode hosted
    const unauthUsage = await fetch(`${baseUrl}/api/usage`, {
      headers: { "X-Forwarded-Proto": "https" },
    });
    if (unauthUsage.status !== 401) {
      throw new Error(`Expected 401 on unauth /api/usage, got ${unauthUsage.status}`);
    }

    const expiredJwt = signJwt({ sub: "user_expired", expOffsetSec: -120 });
    const expiredRes = await fetch(`${baseUrl}/api/usage`, {
      headers: {
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${expiredJwt}`,
      },
    });
    if (expiredRes.status !== 401) {
      throw new Error(`Expected 401 on expired JWT, got ${expiredRes.status}`);
    }

    const wrongIssJwt = signJwt({ sub: "user_wrong_iss", iss: "https://other.clerk.example" });
    const wrongIssRes = await fetch(`${baseUrl}/api/usage`, {
      headers: {
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${wrongIssJwt}`,
      },
    });
    if (wrongIssRes.status !== 401) {
      throw new Error(`Expected 401 on wrong issuer JWT, got ${wrongIssRes.status}`);
    }

    const userAJwt = signJwt({ sub: "user_hosted_smoke_a" });
    const httpProtoRes = await fetch(`${baseUrl}/api/usage`, {
      headers: {
        "X-Forwarded-Proto": "http",
        Authorization: `Bearer ${userAJwt}`,
      },
    });
    if (httpProtoRes.status !== 403) {
      throw new Error(`Expected 403 on X-Forwarded-Proto: http, got ${httpProtoRes.status}`);
    }

    const validUsage = await fetch(`${baseUrl}/api/usage`, {
      headers: {
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userAJwt}`,
      },
    });
    if (validUsage.status !== 200) {
      throw new Error(`Expected 200 on valid JWT /api/usage, got ${validUsage.status}`);
    }
    const usageJson = await validUsage.json();
    if (usageJson.used !== 0 || usageJson.limit !== 20) {
      throw new Error(`Unexpected initial usage: ${JSON.stringify(usageJson)}`);
    }

    const validPrecheck = await fetch(`${baseUrl}/api/precheck`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: baseUrl,
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userAJwt}`,
      },
      body: JSON.stringify({ text: "Section 1. Draft motion with [CITE] placeholder." }),
    });
    if (validPrecheck.status !== 200) {
      throw new Error(`Expected 200 on valid JWT /api/precheck, got ${validPrecheck.status}`);
    }

    // Exercise 20/20 -> 429 per-user quota boundary on User A
    for (let i = 0; i < 20; i += 1) {
      const evalRes = await fetch(`${baseUrl}/api/evaluate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: baseUrl,
          "X-Forwarded-Proto": "https",
          Authorization: `Bearer ${userAJwt}`,
        },
        body: JSON.stringify({ scenario_id: "filing_verified_brief" }),
      });
      if (evalRes.status !== 200) {
        throw new Error(`Expected 200 on eval #${i + 1}, got ${evalRes.status}`);
      }
    }
    const overQuotaRes = await fetch(`${baseUrl}/api/evaluate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: baseUrl,
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userAJwt}`,
      },
      body: JSON.stringify({ scenario_id: "filing_verified_brief" }),
    });
    if (overQuotaRes.status !== 429) {
      throw new Error(`Expected 429 on 21st eval, got ${overQuotaRes.status}`);
    }

    // Isolated User B still gets 200 and sees 0 of User A's shadow findings or audit counts
    const userBJwt = signJwt({ sub: "user_hosted_smoke_b" });
    const userBShadowBefore = await fetch(`${baseUrl}/api/shadow-report`, {
      headers: {
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userBJwt}`,
      },
    });
    const userBShadowJson = await userBShadowBefore.json();
    if (
      userBShadowBefore.status !== 200 ||
      userBShadowJson.report.totals.occurrences !== 0 ||
      userBShadowJson.cards.length !== 0
    ) {
      throw new Error(`Cross-tenant shadow-report leak for User B: ${JSON.stringify(userBShadowJson)}`);
    }
    const userBAuditBefore = await fetch(`${baseUrl}/api/audit`, {
      headers: {
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userBJwt}`,
      },
    });
    const userBAuditJson = await userBAuditBefore.json();
    if (userBAuditBefore.status !== 200 || userBAuditJson.chain.entry_count !== 0) {
      throw new Error(`Cross-tenant audit chain leak for User B: ${JSON.stringify(userBAuditJson)}`);
    }
    const userBEval = await fetch(`${baseUrl}/api/evaluate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: baseUrl,
        "X-Forwarded-Proto": "https",
        Authorization: `Bearer ${userBJwt}`,
      },
      body: JSON.stringify({ scenario_id: "filing_verified_brief" }),
    });
    if (userBEval.status !== 200) {
      throw new Error(`Expected 200 for isolated User B, got ${userBEval.status}`);
    }

    // 2. Playwright verification of /auth/dialog + Office.context.ui.messageParent + Task Pane sign-in
    browser = await chromium.launch({
      headless: true,
      ...(executablePath ? { executablePath } : {}),
    });

    const userCJwt = signJwt({ sub: "user_hosted_playwright_c" });

    // 2a. Verify /auth/dialog messageParent handoff and zero browser storage writes
    const dialogCtx = await browser.newContext({ viewport: { width: 480, height: 640 } });
    const dialogPage = await dialogCtx.newPage();
    const dialogConsoleErrors = [];
    const dialogPageErrors = [];
    dialogPage.on("console", (msg) => {
      if (msg.type() === "error") dialogConsoleErrors.push(msg.text());
    });
    dialogPage.on("pageerror", (err) => dialogPageErrors.push(String(err)));

    await dialogPage.addInitScript((tok) => {
      window.__parentMessages = [];
      window.__HOSTED_DIALOG_TEST_TOKEN__ = tok;
      window.Office = {
        onReady: (cb) => {
          if (typeof cb === "function") cb();
        },
        context: {
          ui: {
            messageParent: (msg) => {
              window.__parentMessages.push(msg);
            },
          },
        },
      };
    }, userCJwt);

    await dialogPage.goto(`${baseUrl}/auth/dialog`, { waitUntil: "networkidle" });
    await dialogPage.waitForSelector('[data-testid="auth-dialog-complete"]');
    await dialogPage.click('[data-testid="auth-dialog-complete"]');

    const dialogCheck = await dialogPage.evaluate(() => ({
      messages: window.__parentMessages || [],
      localStorageLen: window.localStorage.length,
      sessionStorageLen: window.sessionStorage.length,
      cookies: document.cookie,
    }));
    if (dialogCheck.messages.length !== 1) {
      throw new Error(`Expected 1 messageParent call, got ${JSON.stringify(dialogCheck)}`);
    }
    const parsedMsg = JSON.parse(dialogCheck.messages[0]);
    if (parsedMsg.type !== "ramen_auth_token" || parsedMsg.token !== userCJwt) {
      throw new Error(`Unexpected messageParent payload: ${JSON.stringify(parsedMsg)}`);
    }
    if (
      dialogCheck.localStorageLen !== 0 ||
      dialogCheck.sessionStorageLen !== 0 ||
      dialogCheck.cookies !== ""
    ) {
      throw new Error(`Unexpected browser storage/cookie write in /auth/dialog: ${JSON.stringify(dialogCheck)}`);
    }
    if (dialogConsoleErrors.length > 0 || dialogPageErrors.length > 0) {
      throw new Error(
        `/auth/dialog errors: console=${JSON.stringify(dialogConsoleErrors)} page=${JSON.stringify(dialogPageErrors)}`,
      );
    }
    await dialogCtx.close();

    // 2b. Verify hosted Task Pane (320px) Sign In via displayDialogAsync -> in-memory Bearer -> Quick Scan
    const paneCtx = await browser.newContext({ viewport: { width: 320, height: 720 } });
    const panePage = await paneCtx.newPage();
    const paneConsoleErrors = [];
    const panePageErrors = [];
    const observedHeaders = [];
    const headerPromises = [];
    let preSignInApiCalls = 0;
    let signedIn = false;

    panePage.on("console", (msg) => {
      if (msg.type() === "error") paneConsoleErrors.push(msg.text());
    });
    panePage.on("pageerror", (err) => panePageErrors.push(String(err)));
    panePage.on("response", (resp) => {
      const req = resp.request();
      if (req.url().includes("/api/")) {
        if (!signedIn) {
          preSignInApiCalls += 1;
        }
        headerPromises.push(
          req.allHeaders().then((hdrs) => {
            observedHeaders.push({
              path: new URL(req.url()).pathname,
              status: resp.status(),
              hasBearer: Boolean(hdrs.authorization && hdrs.authorization.startsWith("Bearer ")),
              hasLocalToken: Boolean(hdrs["x-workbench-token"]),
            });
          }),
        );
      }
    });

    await panePage.addInitScript((tok) => {
      window.Office = {
        AsyncResultStatus: { Succeeded: "succeeded" },
        EventType: {
          DialogMessageReceived: "dialogMessageReceived",
          DialogEventReceived: "dialogEventReceived",
        },
        onReady: (cb) => {
          if (typeof cb === "function") cb();
        },
        context: {
          host: "Word",
          ui: {
            displayDialogAsync: (url, _opts, cb) => {
              window.__openedDialogUrl = url;
              const handlers = {};
              const dialog = {
                addEventHandler: (evt, fn) => {
                  handlers[evt] = fn;
                  if (evt === "dialogMessageReceived") {
                    setTimeout(() => {
                      fn({ message: JSON.stringify({ type: "ramen_auth_token", token: tok }) });
                    }, 30);
                  }
                },
                close: () => {
                  window.__dialogClosed = true;
                },
              };
              cb({ status: "succeeded", value: dialog });
            },
          },
        },
      };
      window.Word = { run: async () => {} };
    }, userCJwt);

    await panePage.goto(`${baseUrl}/?host=word`, { waitUntil: "networkidle" });
    await panePage.waitForSelector('[data-testid="hosted-signin-card"]');
    if (preSignInApiCalls !== 0) {
      throw new Error(`Expected 0 /api/* calls before hosted sign-in, saw ${preSignInApiCalls}`);
    }

    signedIn = true;
    await panePage.click('[data-testid="btn-hosted-signin"]');
    await panePage.waitForSelector('[data-testid="view-review"]');
    await panePage.click('[data-testid="btn-quick-scan"]');
    await panePage.waitForSelector('[data-testid="quick-scan-panel"]');

    const paneCheck = await panePage.evaluate(() => ({
      openedDialogUrl: window.__openedDialogUrl || "",
      dialogClosed: Boolean(window.__dialogClosed),
      overflow: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
      localStorageLen: window.localStorage.length,
      sessionStorageLen: window.sessionStorage.length,
      cookies: document.cookie,
    }));

    if (!paneCheck.openedDialogUrl.endsWith("/auth/dialog?office=1") || !paneCheck.dialogClosed) {
      throw new Error(`Unexpected Office dialog flow: ${JSON.stringify(paneCheck)}`);
    }
    if (paneCheck.overflow !== 0) {
      throw new Error(`Hosted 320px pane horizontal overflow: ${paneCheck.overflow}px`);
    }
    if (
      paneCheck.localStorageLen !== 0 ||
      paneCheck.sessionStorageLen !== 0 ||
      paneCheck.cookies !== ""
    ) {
      throw new Error(`JWT leaked to browser storage or cookies: ${JSON.stringify(paneCheck)}`);
    }

    // Sign out clears in-memory JWT and returns to Sign-In card
    await panePage.click('[data-testid="btn-hosted-signout"]');
    await panePage.waitForSelector('[data-testid="hosted-signin-card"]');

    await Promise.all(headerPromises);
    if (observedHeaders.length < 4) {
      throw new Error(`Expected >= 4 authenticated hosted API calls, saw ${observedHeaders.length}`);
    }
    for (const call of observedHeaders) {
      if (call.status !== 200 || !call.hasBearer || call.hasLocalToken) {
        throw new Error(`Invalid hosted API call headers/status: ${JSON.stringify(call)}`);
      }
    }
    if (paneConsoleErrors.length > 0 || panePageErrors.length > 0) {
      throw new Error(
        `Hosted pane errors: console=${JSON.stringify(paneConsoleErrors)} page=${JSON.stringify(panePageErrors)}`,
      );
    }

    await paneCtx.close();

    // 2c. Verify Microsoft OAuth redirect auto-resume (zero second click!) + fresh per-request token
    //     + automatic 1-time 401 refresh retry (skipCache=true) on Quick Scan.
    const oauthCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    // Simulate Clerk Production's first-party __client_uat session indicator cookie set during Microsoft OAuth.
    await oauthCtx.addCookies([
      {
        name: "__client_uat",
        value: String(Math.floor(Date.now() / 1000)),
        url: baseUrl,
      },
    ]);
    const oauthPage = await oauthCtx.newPage();
    const oauthConsoleErrors = [];
    const oauthPageErrors = [];
    const precheckStatuses = [];
    oauthPage.on("console", (msg) => {
      if (msg.type() === "error") oauthConsoleErrors.push(msg.text());
    });
    oauthPage.on("pageerror", (err) => oauthPageErrors.push(String(err)));
    oauthPage.on("response", (resp) => {
      if (new URL(resp.request().url()).pathname === "/api/precheck") {
        precheckStatuses.push(resp.status());
      }
    });

    const userDOAuthInitialJwt = signJwt({ sub: "user_oauth_resume_d" });
    const userDOAuthExpiredJwt = signJwt({ sub: "user_oauth_resume_d", expOffsetSec: -120 });
    const userDOAuthRefreshedJwt = signJwt({ sub: "user_oauth_resume_d", expOffsetSec: 600 });

    await oauthPage.route("https://clerk.legal.example/npm/@clerk/ui@1/dist/ui.browser.js", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: "window.__internal_ClerkUICtor = class MockClerkUI { static version = '1.48.0'; };",
      });
    });
    await oauthPage.route("https://clerk.legal.example/npm/@clerk/clerk-js@6/dist/clerk.browser.js", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: `
          (function () {
            var initialJwt = ${JSON.stringify(userDOAuthInitialJwt)};
            var expiredJwt = ${JSON.stringify(userDOAuthExpiredJwt)};
            var refreshedJwt = ${JSON.stringify(userDOAuthRefreshedJwt)};
            window.__clerkGetTokenCalls = [];
            window.__forceNextTokenExpired = false;
            window.Clerk = {
              loaded: false,
              version: "6.50.6",
              session: null,
              load: function (opts) {
                window.__clerkLoadedWithUi = Boolean(opts && opts.ui && opts.ui.ClerkUI);
                this.loaded = true;
                this.session = {
                  getToken: function (tokenOpts) {
                    var skipCache = Boolean(tokenOpts && tokenOpts.skipCache);
                    window.__clerkGetTokenCalls.push({ skipCache: skipCache });
                    if (skipCache) {
                      window.__forceNextTokenExpired = false;
                      return Promise.resolve(refreshedJwt);
                    }
                    if (window.__forceNextTokenExpired) {
                      return Promise.resolve(expiredJwt);
                    }
                    return Promise.resolve(initialJwt);
                  },
                };
                return Promise.resolve();
              },
              addListener: function () { return function () {}; },
              openSignIn: function () { throw new Error("openSignIn must not be called on OAuth auto-resume"); },
              signOut: function () {
                this.session = null;
                return Promise.resolve();
              },
            };
          })();
        `,
      });
    });

    // Clean URL with zero query params: must auto-resume directly into workbench without clicking Sign In!
    await oauthPage.goto(`${baseUrl}/`, { waitUntil: "networkidle" });
    await oauthPage.waitForSelector('[data-testid="view-review"]', { timeout: 10000 });

    // Force Clerk's cached token to be expired (>60s) on the next Quick Scan, proving 401 -> skipCache refresh -> 200!
    await oauthPage.evaluate(() => {
      window.__forceNextTokenExpired = true;
    });
    await oauthPage.click('[data-testid="btn-quick-scan"]');
    await oauthPage.waitForSelector('[data-testid="quick-scan-panel"]', { timeout: 10000 });

    const oauthCheck = await oauthPage.evaluate(() => ({
      loadedWithUi: Boolean(window.__clerkLoadedWithUi),
      getTokenCalls: window.__clerkGetTokenCalls || [],
      localStorageLen: window.localStorage.length,
      sessionStorageLen: window.sessionStorage.length,
    }));

    if (!oauthCheck.loadedWithUi) {
      throw new Error("Expected Clerk Core 3 load() to receive { ui: { ClerkUI } }");
    }
    if (!oauthCheck.getTokenCalls.some((c) => c.skipCache === true)) {
      throw new Error(`Expected 401 retry to call getToken({ skipCache: true }), saw ${JSON.stringify(oauthCheck.getTokenCalls)}`);
    }
    if (precheckStatuses.length !== 2 || precheckStatuses[0] !== 401 || precheckStatuses[1] !== 200) {
      throw new Error(`Expected /api/precheck [401, 200] refresh retry sequence, got ${JSON.stringify(precheckStatuses)}`);
    }
    if (oauthCheck.localStorageLen !== 0 || oauthCheck.sessionStorageLen !== 0) {
      throw new Error(`Unexpected browser storage write during OAuth resume: ${JSON.stringify(oauthCheck)}`);
    }

    // Sign out must return to sign-in card and NOT bounce back in even before cookie clears.
    await oauthPage.click('[data-testid="btn-hosted-signout"]');
    await oauthPage.waitForSelector('[data-testid="hosted-signin-card"]', { timeout: 5000 });
    await oauthPage.waitForTimeout(200);
    const stillSignedOut = await oauthPage.locator('[data-testid="hosted-signin-card"]').isVisible();
    if (!stillSignedOut) {
      throw new Error("Expected hosted-signin-card to stay visible after Sign Out");
    }

    // Allow strictly the single expected 401 network log from our intentional expired-token retry test;
    // zero uncaught page errors or unexpected console errors!
    const unexpectedConsoleErrors = oauthConsoleErrors.filter((m) => !m.includes("401"));
    if (unexpectedConsoleErrors.length > 0 || oauthPageErrors.length > 0) {
      throw new Error(
        `OAuth resume errors: console=${JSON.stringify(unexpectedConsoleErrors)} page=${JSON.stringify(oauthPageErrors)}`,
      );
    }
    await oauthCtx.close();

    console.log(
      JSON.stringify(
        {
          ok: true,
          health_status: 200,
          unauth_status: unauthUsage.status,
          expired_jwt_status: expiredRes.status,
          wrong_issuer_status: wrongIssRes.status,
          http_proto_status: httpProtoRes.status,
          valid_usage_status: validUsage.status,
          valid_precheck_status: validPrecheck.status,
          quota_21st_status: overQuotaRes.status,
          isolated_user_b_status: userBEval.status,
          dialog_message_parent_ok: true,
          pane_320_overflow_px: paneCheck.overflow,
          pane_authenticated_calls: observedHeaders.length,
          oauth_auto_resume_ok: true,
          precheck_401_refresh_retry_statuses: precheckStatuses,
          signout_stays_signed_out: true,
          browser_storage_writes: 0,
          console_errors: 0,
          page_errors: 0,
        },
        null,
        2,
      ),
    );
  } catch (err) {
    console.error("Hosted E2E failed. Server logs:\n", serverLogs);
    throw err;
  } finally {
    if (browser) {
      await browser.close();
    }
    serverProc.kill("SIGTERM");
    jwksServer.close();
    fs.rmSync(tmpDataDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
