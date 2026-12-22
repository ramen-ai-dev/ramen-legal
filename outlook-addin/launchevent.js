/* ramen legal Outlook Smart Alerts (OnMessageSend) handler.
 * Compatible with Outlook Mailbox 1.12+ (PromptUser soft-block) and 1.13+ (SendModeOverride).
 * Registers inside Office.onReady and exports onMessageSendHandler globally for all Office JS runtimes.
 * Never logs or echoes raw privileged subject, body, or recipient text.
 */
(function (root) {
  var DEFAULT_INTERNAL_DOMAINS = ["firm.example"];

  var EXPLICIT_PRIV_RE =
    /\b(?:attorney[-\s]client\s+(?:privileged|communication|confidential)|privileged\s+(?:and|&)\s+confidential|attorney\s+work\s+product|prepared\s+in\s+anticipation\s+of\s+litigation|(?:fre|rule)\s*408\s+(?:settlement|protected|confidential))\b/i;

  var IMPLIED_PRIV_RE =
    /\b(?:litigation\s+exposure|adverse\s+verdict\s+risk|internal\s+defense\s+assessment|counsel(?:'s)?\s+(?:assessment|evaluation)|bottom[-\s]line\s+settlement|settlement\s+reserve(?:\s+authority)?|walk[-\s]away\s+(?:figure|number))\b/i;

  var PRIV_ATTACHMENT_RE =
    /(?:privileg|confidential|work[-_ ]?product|attorney[-_ ]?client|litigation[-_ ]?strategy|settlement[-_ ]?(?:authority|reserve)|internal[-_ ]?(?:memo|assessment))/i;

  var BINDING_RISK_RE =
    /\b(?:accept(?:s|ing)?\s+(?:the\s+)?(?:binding\s+)?settlement|waive(?:s|r|ing)?\s+(?:all\s+)?(?:legal\s+)?(?:rights|claims)|without\s+(?:prior\s+)?(?:client|signatory)\s+(?:approval|authority|consent|authorization)|binding\s+release\s+of\s+all\s+claims)\b/i;

  function extractDomain(email) {
    var m = /@([A-Za-z0-9.-]+\.[A-Za-z]{2,})/.exec(email || "");
    return m ? m[1].toLowerCase() : null;
  }

  function getAsyncValue(target, arg) {
    return new Promise(function (resolve) {
      if (!target || typeof target.getAsync !== "function") {
        resolve(null);
        return;
      }
      try {
        var cb = function (res) {
          var ok =
            res &&
            ((typeof Office !== "undefined" &&
              Office.AsyncResultStatus &&
              res.status === Office.AsyncResultStatus.Succeeded) ||
              String(res.status || "").toLowerCase() === "succeeded");
          resolve(ok ? res.value : null);
        };
        if (arg !== undefined) {
          target.getAsync(arg, cb);
        } else {
          target.getAsync(cb);
        }
      } catch (_err) {
        resolve(null);
      }
    });
  }

  function getAttachmentNamesAsync(item) {
    return new Promise(function (resolve) {
      if (item && typeof item.getAttachmentsAsync === "function") {
        try {
          item.getAttachmentsAsync(function (res) {
            var ok =
              res &&
              ((typeof Office !== "undefined" &&
                Office.AsyncResultStatus &&
                res.status === Office.AsyncResultStatus.Succeeded) ||
                String(res.status || "").toLowerCase() === "succeeded");
            if (ok && Array.isArray(res.value)) {
              resolve(
                res.value.map(function (att) {
                  return (att && att.name) || "";
                }),
              );
              return;
            }
            resolve([]);
          });
          return;
        } catch (_err) {
          // Fall through to synchronous item.attachments when supported.
        }
      }
      if (item && Array.isArray(item.attachments)) {
        resolve(
          item.attachments.map(function (att) {
            return (att && att.name) || "";
          }),
        );
        return;
      }
      resolve([]);
    });
  }

  function evaluateLocally(toList, ccList, subject, body, attachmentNames) {
    var internalSet = {};
    for (var i = 0; i < DEFAULT_INTERNAL_DOMAINS.length; i += 1) {
      internalSet[DEFAULT_INTERNAL_DOMAINS[i]] = true;
    }

    var toArr = Array.isArray(toList) ? toList : [];
    var ccArr = Array.isArray(ccList) ? ccList : [];
    var externalCount = 0;
    var toInternalCount = 0;

    for (var t = 0; t < toArr.length; t += 1) {
      var toAddr = typeof toArr[t] === "string" ? toArr[t] : toArr[t].emailAddress;
      var toDomain = extractDomain(toAddr);
      if (!toDomain) continue;
      if (internalSet[toDomain]) {
        toInternalCount += 1;
      } else {
        externalCount += 1;
      }
    }

    for (var c = 0; c < ccArr.length; c += 1) {
      var ccAddr = typeof ccArr[c] === "string" ? ccArr[c] : ccArr[c].emailAddress;
      var ccDomain = extractDomain(ccAddr);
      if (!ccDomain) continue;
      if (!internalSet[ccDomain]) {
        externalCount += 1;
      }
    }

    var hasExternal = externalCount > 0;
    // Align with api/email_presend.py: flag mixed recipients when To: mixes internal and external
    // addresses, while allowing a supervising partner in CC on an approved external email.
    var mixed = hasExternal && toInternalCount > 0;

    var hasPrivText =
      EXPLICIT_PRIV_RE.test(subject || "") ||
      EXPLICIT_PRIV_RE.test(body || "") ||
      IMPLIED_PRIV_RE.test(subject || "") ||
      IMPLIED_PRIV_RE.test(body || "");

    var privAttachments = 0;
    for (var a = 0; a < (attachmentNames || []).length; a += 1) {
      if (PRIV_ATTACHMENT_RE.test(attachmentNames[a] || "")) {
        privAttachments += 1;
      }
    }

    var hasBinding = BINDING_RISK_RE.test(subject || "") || BINDING_RISK_RE.test(body || "");

    if (hasExternal && (hasPrivText || privAttachments > 0)) {
      return {
        allowEvent: false,
        hardBlock: true,
        message:
          "Blocked: Action Needed. Confidential or litigation-strategy content is addressed to " +
          externalCount +
          " external recipient(s). Open the ramen legal Pre-Send Check pane to review before sending.",
      };
    }

    if (hasBinding) {
      return {
        allowEvent: false,
        hardBlock: false,
        message:
          "Supervising Attorney Approval Required. This draft proposes a binding settlement or waiver. " +
          "Confirm client signatory authority in the ramen legal pane before sending.",
      };
    }

    if (mixed) {
      return {
        allowEvent: false,
        hardBlock: false,
        message:
          "Review Recipient. To: mixes internal and external recipients. " +
          "Verify To and CC addresses before sending.",
      };
    }

    return { allowEvent: true, hardBlock: false, message: "" };
  }

  function completeSmartAlert(event, decision) {
    if (decision.allowEvent) {
      event.completed({ allowEvent: true });
      return;
    }

    var payload = {
      allowEvent: false,
      errorMessage: decision.message,
    };

    if (
      !decision.hardBlock &&
      typeof Office !== "undefined" &&
      Office.MailboxEnums &&
      Office.MailboxEnums.SendModeOverride
    ) {
      payload.sendModeOverride = Office.MailboxEnums.SendModeOverride.PromptUser;
    }

    event.completed(payload);
  }

  function onMessageSendHandler(event) {
    try {
      var item =
        typeof Office !== "undefined" &&
        Office.context &&
        Office.context.mailbox &&
        Office.context.mailbox.item;
      if (!item) {
        completeSmartAlert(event, {
          allowEvent: false,
          hardBlock: false,
          message:
            "ramen legal could not inspect this draft automatically. Open Pre-Send Check or confirm manually.",
        });
        return;
      }

      var textCoercion =
        typeof Office !== "undefined" && Office.CoercionType ? Office.CoercionType.Text : "text";

      Promise.all([
        getAsyncValue(item.to),
        getAsyncValue(item.cc),
        getAsyncValue(item.subject),
        getAsyncValue(item.body, textCoercion),
        getAttachmentNamesAsync(item),
      ])
        .then(function (values) {
          var toList = Array.isArray(values[0]) ? values[0] : [];
          var ccList = Array.isArray(values[1]) ? values[1] : [];
          var subject = typeof values[2] === "string" ? values[2] : "";
          var body = typeof values[3] === "string" ? values[3] : "";
          var attachmentNames = Array.isArray(values[4]) ? values[4] : [];

          var decision = evaluateLocally(toList, ccList, subject, body, attachmentNames);
          completeSmartAlert(event, decision);
        })
        .catch(function () {
          completeSmartAlert(event, {
            allowEvent: false,
            hardBlock: false,
            message:
              "ramen legal local check was unavailable. Review recipients and confidentiality before sending.",
          });
        });
    } catch (_err) {
      completeSmartAlert(event, {
        allowEvent: false,
        hardBlock: false,
        message:
          "ramen legal local check could not complete. Review recipients and confidentiality before sending.",
      });
    }
  }

  // Export globally for Windows/Mac/Web JS runtimes.
  if (root) {
    root.onMessageSendHandler = onMessageSendHandler;
  }

  function registerHandler() {
    if (
      typeof Office !== "undefined" &&
      Office.actions &&
      typeof Office.actions.associate === "function"
    ) {
      Office.actions.associate("onMessageSendHandler", onMessageSendHandler);
    }
  }

  if (typeof Office !== "undefined" && typeof Office.onReady === "function") {
    Office.onReady(registerHandler);
  }
  registerHandler();
})(typeof globalThis !== "undefined" ? globalThis : window);
