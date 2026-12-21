/* ramen legal Outlook Smart Alerts (OnMessageSend) handler.
 * Compatible with Outlook Mailbox 1.12+ (PromptUser soft-block) and 1.13+ (SendModeOverride).
 * Never logs or echoes raw privileged subject, body, or recipient text.
 */
(function () {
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
          if (res && res.status === Office.AsyncResultStatus.Succeeded) {
            resolve(res.value);
          } else {
            resolve(null);
          }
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

  function evaluateLocally(toList, ccList, subject, body, attachmentNames) {
    var internalSet = {};
    for (var i = 0; i < DEFAULT_INTERNAL_DOMAINS.length; i += 1) {
      internalSet[DEFAULT_INTERNAL_DOMAINS[i]] = true;
    }

    var allRecipients = (toList || []).concat(ccList || []);
    var externalCount = 0;
    var internalCount = 0;
    for (var r = 0; r < allRecipients.length; r += 1) {
      var addr = typeof allRecipients[r] === "string" ? allRecipients[r] : allRecipients[r].emailAddress;
      var domain = extractDomain(addr);
      if (!domain) continue;
      if (internalSet[domain]) {
        internalCount += 1;
      } else {
        externalCount += 1;
      }
    }

    var hasExternal = externalCount > 0;
    var mixed = hasExternal && internalCount > 0;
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
          "Review Recipient. This message mixes internal and external recipients. " +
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
      var item = Office.context && Office.context.mailbox && Office.context.mailbox.item;
      if (!item) {
        completeSmartAlert(event, {
          allowEvent: false,
          hardBlock: false,
          message:
            "ramen legal could not inspect this draft automatically. Open Pre-Send Check or confirm manually.",
        });
        return;
      }

      Promise.all([
        getAsyncValue(item.to),
        getAsyncValue(item.cc),
        getAsyncValue(item.subject),
        getAsyncValue(item.body, Office.CoercionType ? Office.CoercionType.Text : "text"),
      ])
        .then(function (values) {
          var toList = Array.isArray(values[0]) ? values[0] : [];
          var ccList = Array.isArray(values[1]) ? values[1] : [];
          var subject = typeof values[2] === "string" ? values[2] : "";
          var body = typeof values[3] === "string" ? values[3] : "";
          var rawAttachments = Array.isArray(item.attachments) ? item.attachments : [];
          var attachmentNames = rawAttachments.map(function (att) {
            return (att && att.name) || "";
          });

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

  if (typeof Office !== "undefined" && Office.actions && typeof Office.actions.associate === "function") {
    Office.actions.associate("onMessageSendHandler", onMessageSendHandler);
  }
})();
