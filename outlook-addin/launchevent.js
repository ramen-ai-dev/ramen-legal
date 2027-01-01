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

  var STRICT_DOMAIN_RE =
    /^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,}$/;

  function extractDomain(email) {
    if (typeof email !== "string") {
      return null;
    }
    var raw = email.trim();
    if (!raw) {
      return null;
    }
    // Extract the final angle-bracketed addr-spec if present so display-name strings like
    // '"colleague@firm.example" <attacker@external.invalid>' resolve to external.invalid.
    var candidate = raw;
    var angleMatches = raw.match(/<([^<>]+)>/g);
    if (angleMatches && angleMatches.length > 0) {
      var lastBracket = angleMatches[angleMatches.length - 1];
      candidate = lastBracket.slice(1, -1).trim();
    } else {
      candidate = raw.replace(/"[^"]*"/g, " ").trim();
    }
    var atIdx = candidate.lastIndexOf("@");
    if (atIdx !== -1) {
      var domain = candidate
        .slice(atIdx + 1)
        .trim()
        .replace(/\.+$/, "")
        .toLowerCase();
      if (STRICT_DOMAIN_RE.test(domain)) {
        return domain;
      }
    }
    // Final fallback: last @domain token in raw string.
    var allMatches = raw.match(/@([A-Za-z0-9.-]+\.[A-Za-z]{2,})/g);
    if (!allMatches || allMatches.length === 0) {
      return null;
    }
    var tail = allMatches[allMatches.length - 1]
      .slice(1)
      .replace(/\.+$/, "")
      .toLowerCase();
    return STRICT_DOMAIN_RE.test(tail) ? tail : null;
  }

  function recipientAddress(entry) {
    if (!entry) return "";
    if (typeof entry === "string") return entry;
    if (typeof entry === "object" && typeof entry.emailAddress === "string") {
      return entry.emailAddress;
    }
    return "";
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

  function evaluateLocally(toList, ccList, bccList, subject, body, attachmentNames) {
    var internalSet = {};
    for (var i = 0; i < DEFAULT_INTERNAL_DOMAINS.length; i += 1) {
      internalSet[DEFAULT_INTERNAL_DOMAINS[i]] = true;
    }

    var toArr = Array.isArray(toList) ? toList : [];
    var ccArr = Array.isArray(ccList) ? ccList : [];
    var bccArr = Array.isArray(bccList) ? bccList : [];
    var externalCount = 0;
    var toInternalCount = 0;

    for (var t = 0; t < toArr.length; t += 1) {
      var toAddr = recipientAddress(toArr[t]);
      var toDomain = extractDomain(toAddr);
      if (!toDomain) continue;
      if (internalSet[toDomain]) {
        toInternalCount += 1;
      } else {
        externalCount += 1;
      }
    }

    var secondaryArr = ccArr.concat(bccArr);
    for (var c = 0; c < secondaryArr.length; c += 1) {
      var ccAddr = recipientAddress(secondaryArr[c]);
      var ccDomain = extractDomain(ccAddr);
      if (!ccDomain) continue;
      if (!internalSet[ccDomain]) {
        externalCount += 1;
      }
    }

    var hasExternal = externalCount > 0;
    // Align with api/email_presend.py: flag mixed recipients when To: includes an internal
    // colleague alongside any external recipient in To/CC/BCC.
    var mixed = hasExternal && toInternalCount > 0;

    var hasPrivText =
      EXPLICIT_PRIV_RE.test(subject || "") ||
      EXPLICIT_PRIV_RE.test(body || "") ||
      IMPLIED_PRIV_RE.test(subject || "") ||
      IMPLIED_PRIV_RE.test(body || "");

    var privAttachments = 0;
    var attArr = Array.isArray(attachmentNames) ? attachmentNames : [];
    for (var a = 0; a < attArr.length; a += 1) {
      var attName = typeof attArr[a] === "string" ? attArr[a] : "";
      if (attName && PRIV_ATTACHMENT_RE.test(attName)) {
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
        getAsyncValue(item.bcc),
        getAsyncValue(item.subject),
        getAsyncValue(item.body, textCoercion),
        getAttachmentNamesAsync(item),
      ])
        .then(function (values) {
          var toList = Array.isArray(values[0]) ? values[0] : [];
          var ccList = Array.isArray(values[1]) ? values[1] : [];
          var bccList = Array.isArray(values[2]) ? values[2] : [];
          var subject = typeof values[3] === "string" ? values[3] : "";
          var body = typeof values[4] === "string" ? values[4] : "";
          var attachmentNames = Array.isArray(values[5]) ? values[5] : [];

          var decision = evaluateLocally(toList, ccList, bccList, subject, body, attachmentNames);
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
