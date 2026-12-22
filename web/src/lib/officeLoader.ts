const OFFICE_JS_URL = "https://appsforoffice.microsoft.com/lib/1/hosted/office.js";

export function isFramedOrOfficeHostQuery(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  let framed = false;
  try {
    framed = window.self !== window.top;
  } catch {
    // Cross-origin parent frames can throw SecurityError when accessing window.top.
    framed = true;
  }
  const params = new URLSearchParams(window.location.search);
  const hostParam = (params.get("host") || "").trim().toLowerCase();
  return framed || hostParam === "word" || hostParam === "outlook";
}

function waitForOfficeReady(timeoutMs: number): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window === "undefined" || typeof window.Office?.onReady !== "function") {
      resolve();
      return;
    }
    let settled = false;
    const finish = () => {
      if (!settled) {
        settled = true;
        resolve();
      }
    };
    const timer = window.setTimeout(finish, timeoutMs);
    try {
      const maybePromise = window.Office.onReady(() => {
        window.clearTimeout(timer);
        finish();
      }) as unknown;
      if (
        maybePromise &&
        typeof maybePromise === "object" &&
        "then" in maybePromise &&
        typeof (maybePromise as Promise<unknown>).then === "function"
      ) {
        (maybePromise as Promise<unknown>).then(
          () => {
            window.clearTimeout(timer);
            finish();
          },
          () => {
            window.clearTimeout(timer);
            finish();
          },
        );
      }
    } catch {
      window.clearTimeout(timer);
      finish();
    }
  });
}

function loadScriptWithTimeout(src: string, timeoutMs: number): Promise<boolean> {
  return new Promise((resolve) => {
    if (typeof document === "undefined") {
      resolve(false);
      return;
    }
    let settled = false;
    const finish = (ok: boolean) => {
      if (!settled) {
        settled = true;
        resolve(ok);
      }
    };
    const timer = window.setTimeout(() => finish(false), timeoutMs);
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.onload = () => {
      window.clearTimeout(timer);
      finish(true);
    };
    script.onerror = () => {
      window.clearTimeout(timer);
      finish(false);
    };
    document.head.appendChild(script);
  });
}

/**
 * Conditionally load Microsoft Office.js only when embedded in an iframe or launched with
 * ?host=word / ?host=outlook. Standalone browser sessions make zero external requests.
 * Always resolves cleanly within timeoutMs so offline environments never stall or throw.
 */
export async function bootstrapOfficeRuntime(timeoutMs = 1800): Promise<void> {
  if (typeof window === "undefined") {
    return;
  }
  if (typeof window.Office !== "undefined") {
    await waitForOfficeReady(timeoutMs);
    return;
  }
  if (!isFramedOrOfficeHostQuery()) {
    return;
  }
  const loaded = await loadScriptWithTimeout(OFFICE_JS_URL, timeoutMs);
  if (loaded) {
    await waitForOfficeReady(timeoutMs);
  }
}
