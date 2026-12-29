/**
 * Hosted Clerk Core 3 sign-in loader (in-page modal for browsers, Office Dialog API for
 * Word/Outlook Task Panes, and first-party /auth/dialog popup fallback when Clerk keys are unset).
 *
 * Security guarantees:
 * - Zero Clerk script loads in --mode local (strictly lazy in --mode hosted only).
 * - Uses Clerk Core 3 (@clerk/ui@1 + @clerk/clerk-js@6) loaded strictly from CLERK_FRONTEND_API_URL.
 * - Application code holds JWTs strictly in memory and NEVER writes them to browser storage or cookies.
 */

import type { ClerkRuntimeLike } from "../types/workbench";

const TOKEN_MESSAGE_TYPE = "ramen_auth_token";
export const CLERK_CORE3_UI_PATH = "/npm/@clerk/ui@1/dist/ui.browser.js";
export const CLERK_CORE3_JS_PATH = "/npm/@clerk/clerk-js@6/dist/clerk.browser.js";

export interface HostedClerkConfig {
  publishableKey?: string;
  frontendApiUrl?: string;
}

let clerkLoadPromise: Promise<ClerkRuntimeLike> | null = null;
let unsubscribeClerkListener: (() => void) | null = null;

function parseTokenPayload(raw: unknown): string | null {
  let obj: unknown = raw;
  if (typeof raw === "string") {
    try {
      obj = JSON.parse(raw);
    } catch {
      return null;
    }
  }
  if (
    obj &&
    typeof obj === "object" &&
    "type" in obj &&
    (obj as { type?: unknown }).type === TOKEN_MESSAGE_TYPE &&
    "token" in obj &&
    typeof (obj as { token?: unknown }).token === "string"
  ) {
    const token = (obj as { token: string }).token.trim();
    return token.length > 0 ? token : null;
  }
  return null;
}

function loadScriptOnce(
  src: string,
  attributes: Record<string, string> = {},
  timeoutMs = 15000,
): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    if (typeof document === "undefined") {
      reject(new Error("Browser document is required for sign-in."));
      return;
    }
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded === "true") {
        resolve();
        return;
      }
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener(
        "error",
        () => reject(new Error("Unable to load authentication service.")),
        { once: true },
      );
      return;
    }

    let settled = false;
    const finish = (err?: Error) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      if (err) {
        reject(err);
      } else {
        resolve();
      }
    };

    const timer = window.setTimeout(() => {
      finish(new Error("Authentication service took too long to load. Please retry."));
    }, timeoutMs);

    const script = document.createElement("script");
    script.async = true;
    script.crossOrigin = "anonymous";
    for (const [k, v] of Object.entries(attributes)) {
      script.setAttribute(k, v);
    }
    script.src = src;
    script.onload = () => {
      script.dataset.loaded = "true";
      finish();
    };
    script.onerror = () => {
      script.remove();
      finish(new Error("Unable to load authentication service. Check network connectivity."));
    };
    document.head.appendChild(script);
  });
}

export function canUseOfficeDialog(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.Office?.context?.ui?.displayDialogAsync === "function"
  );
}

export function hasHostedClerkConfig(config: HostedClerkConfig): boolean {
  return Boolean(config.publishableKey?.trim() && config.frontendApiUrl?.trim());
}

export function hasClerkRedirectCallbackParams(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  const search = new URLSearchParams(window.location.search);
  const callbackKeys = [
    "__clerk_handshake",
    "__clerk_status",
    "__clerk_created_session",
    "__clerk_ticket",
    "__clerk_db_jwt",
  ];
  if (callbackKeys.some((key) => search.has(key))) {
    return true;
  }
  return window.location.hash.includes("sso-callback");
}

export async function loadHostedClerkCore3(
  config: HostedClerkConfig,
): Promise<ClerkRuntimeLike> {
  if (typeof window === "undefined") {
    throw new Error("Sign-in requires an interactive browser or Office pane.");
  }
  const publishableKey = (config.publishableKey || "").trim();
  const frontendApi = (config.frontendApiUrl || "").trim().replace(/\/+$/, "");
  if (!publishableKey || !frontendApi) {
    throw new Error("Hosted authentication is not configured on this instance.");
  }

  if (window.Clerk?.loaded) {
    return window.Clerk;
  }

  if (!clerkLoadPromise) {
    clerkLoadPromise = (async () => {
      const uiUrl = `${frontendApi}${CLERK_CORE3_UI_PATH}`;
      const jsUrl = `${frontendApi}${CLERK_CORE3_JS_PATH}`;

      // Load Clerk Core 3 UI bundle first so window.__internal_ClerkUICtor is available.
      await loadScriptOnce(uiUrl);
      await loadScriptOnce(jsUrl, { "data-clerk-publishable-key": publishableKey });

      const clerk = window.Clerk;
      if (!clerk || typeof clerk.load !== "function") {
        throw new Error("Clerk Core 3 runtime failed to initialize.");
      }

      if (!clerk.loaded) {
        const uiCtor = window.__internal_ClerkUICtor;
        await clerk.load(uiCtor ? { ui: { ClerkUI: uiCtor } } : {});
      }
      return clerk;
    })().catch((err) => {
      clerkLoadPromise = null;
      throw err;
    });
  }

  return clerkLoadPromise;
}

export async function resumeHostedClerkSession(
  config: HostedClerkConfig,
): Promise<string | null> {
  if (!hasHostedClerkConfig(config)) {
    return null;
  }
  const clerk = await loadHostedClerkCore3(config);
  if (clerk.session) {
    const token = await clerk.session.getToken();
    return token && token.trim() ? token.trim() : null;
  }
  return null;
}

export async function signOutHostedClerk(): Promise<void> {
  if (unsubscribeClerkListener) {
    try {
      unsubscribeClerkListener();
    } catch {
      // Ignore cleanup errors.
    }
    unsubscribeClerkListener = null;
  }
  if (typeof window !== "undefined" && window.Clerk && typeof window.Clerk.signOut === "function") {
    try {
      await window.Clerk.signOut();
    } catch {
      // Always allow local in-memory sign-out to succeed cleanly.
    }
  }
}

export function signInWithHostedDialog(timeoutMs = 120000): Promise<string> {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Sign-in requires an interactive browser or Office pane."));
  }

  const origin = window.location.origin;

  if (canUseOfficeDialog()) {
    const dialogUrl = `${origin}/auth/dialog?office=1`;
    return new Promise<string>((resolve, reject) => {
      let settled = false;
      const timer = window.setTimeout(() => {
        if (!settled) {
          settled = true;
          reject(new Error("Sign-in timed out. Please try again."));
        }
      }, timeoutMs);

      const finish = (err: Error | null, token?: string) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        if (err) {
          reject(err);
        } else if (token) {
          resolve(token);
        } else {
          reject(new Error("Sign-in did not return an authentication credential."));
        }
      };

      const okStatus = window.Office?.AsyncResultStatus?.Succeeded ?? "succeeded";
      const msgEvent = window.Office?.EventType?.DialogMessageReceived ?? "dialogMessageReceived";
      const errEvent = window.Office?.EventType?.DialogEventReceived ?? "dialogEventReceived";

      try {
        window.Office!.context!.ui!.displayDialogAsync!(
          dialogUrl,
          { height: 60, width: 45, displayInIframe: false },
          (asyncResult) => {
            if (
              !asyncResult ||
              (asyncResult.status !== okStatus &&
                String(asyncResult.status).toLowerCase() !== "succeeded") ||
              !asyncResult.value
            ) {
              finish(new Error("Unable to open the sign-in window. Please allow popups and retry."));
              return;
            }
            const dialog = asyncResult.value;
            dialog.addEventHandler(msgEvent, (arg) => {
              const token = parseTokenPayload(arg?.message);
              try {
                dialog.close();
              } catch {
                // Ignore close errors if host already closed the dialog.
              }
              if (token) {
                finish(null, token);
              } else {
                finish(new Error("Sign-in returned an unrecognized response."));
              }
            });
            dialog.addEventHandler(errEvent, () => {
              finish(new Error("Sign-in window was closed before completing."));
            });
          },
        );
      } catch {
        finish(new Error("Unable to start Office sign-in dialog."));
      }
    });
  }

  // Standalone hosted browser fallback when Clerk client config is omitted (e.g. local mock JWKS).
  const popupUrl = `${origin}/auth/dialog`;
  return new Promise<string>((resolve, reject) => {
    const popup = window.open(
      popupUrl,
      "ramen-legal-signin",
      "width=480,height=640,menubar=no,toolbar=no,location=yes,status=no",
    );
    if (!popup) {
      reject(new Error("Popup was blocked by your browser. Please allow popups for this site and retry."));
      return;
    }

    let settled = false;
    const cleanup = () => {
      window.removeEventListener("message", onMessage);
      window.clearInterval(closedPoll);
      window.clearTimeout(timer);
    };

    const finish = (err: Error | null, token?: string) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (err) {
        reject(err);
      } else if (token) {
        resolve(token);
      } else {
        reject(new Error("Sign-in did not complete."));
      }
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== origin) {
        return;
      }
      const token = parseTokenPayload(event.data);
      if (token) {
        try {
          popup.close();
        } catch {
          // Ignore if already closed.
        }
        finish(null, token);
      }
    };

    const closedPoll = window.setInterval(() => {
      if (popup.closed) {
        finish(new Error("Sign-in window was closed before completing."));
      }
    }, 350);

    const timer = window.setTimeout(() => {
      try {
        popup.close();
      } catch {
        // Ignore if already closed.
      }
      finish(new Error("Sign-in timed out. Please try again."));
    }, timeoutMs);

    window.addEventListener("message", onMessage);
  });
}

export async function startHostedSignIn(params: {
  publishableKey?: string;
  frontendApiUrl?: string;
  onToken: (jwt: string) => void;
}): Promise<void> {
  const { publishableKey, frontendApiUrl, onToken } = params;

  // Inside Word / Outlook Task Panes, always use Office Dialog API -> /auth/dialog?office=1 -> messageParent(jwt).
  if (canUseOfficeDialog()) {
    const jwt = await signInWithHostedDialog();
    onToken(jwt);
    return;
  }

  // Regular browser with Clerk Core 3 configured: open the live Clerk Core 3 modal directly in-page.
  if (hasHostedClerkConfig({ publishableKey, frontendApiUrl })) {
    const clerk = await loadHostedClerkCore3({ publishableKey, frontendApiUrl });
    if (clerk.session) {
      const existingToken = await clerk.session.getToken();
      if (existingToken && existingToken.trim()) {
        onToken(existingToken.trim());
        return;
      }
    }

    if (unsubscribeClerkListener) {
      unsubscribeClerkListener();
      unsubscribeClerkListener = null;
    }

    let delivered = false;
    unsubscribeClerkListener = clerk.addListener((state) => {
      if (delivered || !state?.session) {
        return;
      }
      void state.session.getToken().then((tok) => {
        if (!delivered && tok && tok.trim()) {
          delivered = true;
          if (unsubscribeClerkListener) {
            unsubscribeClerkListener();
            unsubscribeClerkListener = null;
          }
          onToken(tok.trim());
        }
      });
    });

    clerk.openSignIn({
      fallbackRedirectUrl: window.location.href,
    });
    return;
  }

  // Hosted fallback when Clerk client keys are unset (mock-JWKS local smoke testing).
  const jwt = await signInWithHostedDialog();
  onToken(jwt);
}
