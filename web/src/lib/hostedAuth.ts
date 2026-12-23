/**
 * Hosted Clerk sign-in via Office Dialog API (Word/Outlook Task Panes) or first-party popup.
 *
 * Security guarantee: JWTs are held strictly in memory by the caller and are NEVER written
 * to localStorage, sessionStorage, or cookies.
 */

const TOKEN_MESSAGE_TYPE = "ramen_auth_token";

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

export function canUseOfficeDialog(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.Office?.context?.ui?.displayDialogAsync === "function"
  );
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

  // Standalone hosted browser: first-party same-origin popup + strict origin check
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
