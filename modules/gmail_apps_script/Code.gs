/**
 * Career Autopilot Stage 4 — Zero-RAM Google Apps Script (Code.gs)
 *
 * STRICT SAFETY GUARANTEE:
 * - Read-only on email bodies.
 * - ONLY adds CareerAutopilot/* labels and appends/updates rows in your Google Sheet.
 * - NEVER deletes, trashes, archives, or sends any email.
 */

const CONFIG = {
  USER_EMAIL: (function () {
    try {
      return Session.getActiveUser().getEmail() || "";
    } catch (_) {
      return "";
    }
  })(),
  SHEET_APPLICATIONS_TAB: "Applications_Tracker",
  SHEET_ALERTS_TAB: "Job_Alerts_Inbox",
  LABEL_PROCESSED: "CareerAutopilot/Processed",
};

const SHEET_APPLICATIONS_TAB = CONFIG.SHEET_APPLICATIONS_TAB;
const SHEET_ALERTS_TAB = CONFIG.SHEET_ALERTS_TAB;
const LABEL_PROCESSED = CONFIG.LABEL_PROCESSED;

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("Career Autopilot")
    .addItem("Sync Career Emails Now", "syncCareerEmails")
    .addItem("Setup 15-Min Trigger", "setupTriggers")
    .addItem("Export Tabs as JSON", "exportSheetAsJsonMenu")
    .addToUi();
}

function setupTriggers() {
  const existing = ScriptApp.getProjectTriggers();
  for (let i = 0; i < existing.length; i += 1) {
    if (existing[i].getHandlerFunction() === "syncCareerEmails") {
      ScriptApp.deleteTrigger(existing[i]);
    }
  }
  ScriptApp.newTrigger("syncCareerEmails").timeBased().everyMinutes(15).create();
}

function getOrCreateLabel_(name) {
  let label = GmailApp.getUserLabelByName(name);
  if (!label) {
    label = GmailApp.createLabel(name);
  }
  return label;
}

function getOrCreateSheetTab_(ss, tabName, headers) {
  let sheet = ss.getSheetByName(tabName);
  if (!sheet) {
    sheet = ss.insertSheet(tabName);
    sheet.appendRow(headers);
  } else if (sheet.getLastRow() === 0) {
    sheet.appendRow(headers);
  }
  return sheet;
}

function syncCareerEmails() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const appSheet = getOrCreateSheetTab_(ss, SHEET_APPLICATIONS_TAB, [
    "thread_id",
    "message_id",
    "received_at",
    "sender",
    "subject",
    "detected_status",
    "confidence",
    "reason",
    "snippet",
  ]);
  const alertSheet = getOrCreateSheetTab_(ss, SHEET_ALERTS_TAB, [
    "thread_id",
    "received_at",
    "portal",
    "title",
    "company",
    "apply_url",
    "canonical_url",
    "snippet",
  ]);

  const processedLabel = getOrCreateLabel_(LABEL_PROCESSED);
  const existingThreadIds = new Set(
    appSheet
      .getRange(2, 1, Math.max(1, appSheet.getLastRow() - 1), 1)
      .getValues()
      .map((r) => String(r[0] || "").trim())
      .filter(Boolean)
  );
  const existingAlertUrls = new Set(
    alertSheet
      .getRange(2, 7, Math.max(1, alertSheet.getLastRow() - 1), 1)
      .getValues()
      .map((r) => String(r[0] || "").trim())
      .filter(Boolean)
  );

  const query =
    'newer_than:14d -label:"CareerAutopilot/Processed" (interview OR assessment OR offer OR application OR wellfound OR internshala OR cutshort OR instahyre OR himalayas OR "job alert")';
  const threads = GmailApp.search(query, 0, 50);

  for (let i = 0; i < threads.length; i += 1) {
    const thread = threads[i];
    const threadId = thread.getId();
    const messages = thread.getMessages();
    const msg = messages[messages.length - 1];
    const msgId = msg.getId();
    const subject = msg.getSubject() || "";
    const sender = msg.getFrom() || "";
    const body = msg.getPlainBody() || "";
    const receivedAt = msg.getDate().toISOString();

    const statusRes = classifyStatusEmail(subject, sender, body);
    if (statusRes.status !== "IRRELEVANT" && statusRes.status !== "NOISE" && !existingThreadIds.has(threadId)) {
      appSheet.appendRow([
        threadId,
        msgId,
        receivedAt,
        sender,
        subject,
        statusRes.status,
        statusRes.confidence,
        statusRes.reason,
        body.slice(0, 240).replace(/\s+/g, " ").trim(),
      ]);
      existingThreadIds.add(threadId);
    }

    if (statusRes.status === "IRRELEVANT") {
      const alerts = parseJobAlertEmail(subject, sender, body);
      for (let j = 0; j < alerts.length; j += 1) {
        const a = alerts[j];
        if (!existingAlertUrls.has(a.canonical_url)) {
          alertSheet.appendRow([
            threadId,
            receivedAt,
            a.portal,
            a.title,
            a.company,
            a.apply_url,
            a.canonical_url,
            a.snippet,
          ]);
          existingAlertUrls.add(a.canonical_url);
        }
      }
    }

    thread.addLabel(processedLabel);
  }
}

function exportSheetAsJsonMenu() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const payload = {};
  const tabs = [SHEET_APPLICATIONS_TAB, SHEET_ALERTS_TAB];
  for (let t = 0; t < tabs.length; t += 1) {
    const sheet = ss.getSheetByName(tabs[t]);
    if (!sheet || sheet.getLastRow() < 2) {
      payload[tabs[t]] = [];
      continue;
    }
    const values = sheet.getDataRange().getValues();
    const headers = values[0];
    const rows = [];
    for (let r = 1; r < values.length; r += 1) {
      const obj = {};
      for (let c = 0; c < headers.length; c += 1) {
        obj[headers[c]] = values[r][c];
      }
      rows.push(obj);
    }
    payload[tabs[t]] = rows;
  }
  const html = HtmlService.createHtmlOutput(
    "<textarea style='width:100%;height:340px'>" +
      JSON.stringify(payload, null, 2).replace(/</g, "&lt;") +
      "</textarea>"
  )
    .setWidth(620)
    .setHeight(380);
  SpreadsheetApp.getUi().showModalDialog(html, "Career Autopilot JSON Export");
}

const NOISE_URL_RE = /(?:unsubscribe|preferences|optout|privacy|terms|facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|play\.google\.com|apps\.apple\.com)/i;
const FOOTER_LINE_RE = /(?:unsubscribe|privacy policy|terms of service|all rights reserved|view in browser|download the app|manage preferences|copyright\s*©)/i;

function normalizeUrl(rawUrl) {
  const raw = String(rawUrl || "").trim();
  if (!raw) return "";
  return raw.split("#")[0].replace(/[?&](utm_[^=&]+|ref|ref_src|fbclid|gclid|mc_cid|mc_eid|trk)=[^&]*/gi, "").replace(/[?&]$/, "");
}

function detectNoiseReason(subject, sender, body, userEmail) {
  const subj = String(subject || "");
  const from = String(sender || "");
  const rawBody = String(body || "");
  const fromLower = from.toLowerCase();
  const text = (subj + "\n" + from + "\n" + rawBody).toLowerCase();
  const selfEmail = String(userEmail || CONFIG.USER_EMAIL || "").trim().toLowerCase();

  if (selfEmail && fromLower.indexOf(selfEmail) !== -1) {
    return "self_sent_email";
  }
  if (
    /\b(?:make your job search safer|job search safer|fake job offer|fraudulent job offer|job scam|avoid job scams|beware of fake|stay safe from fraud|recruitment fraud|never pay money for a job)\b/i.test(text)
  ) {
    return "job_safety_advisory";
  }
  if (
    fromLower.indexOf("groww.in") !== -1 ||
    /\b(?:groww\.in|sensex|nifty|repo rate|stoppage ratio|ipo listing|mutual fund|bse sensex|nifty 50)\b/i.test(text)
  ) {
    return "financial_digest";
  }
  if (
    fromLower.indexOf("sbi.co.in") !== -1 ||
    text.indexOf("report.phishing") !== -1 ||
    /\b(?:sbi\.co\.in|report\.phishing|state bank of india|sbi yono|unauthorized transaction|kyc update)\b/i.test(text)
  ) {
    return "banking_security_notice";
  }
  if (/\b(?:learn at your own pace|internshala trainings|certified online training)\b/i.test(text)) {
    return "internshala_trainings_ad";
  }
  if (
    fromLower.indexOf("uptricksservices.com") !== -1 ||
    /\b(?:uptricksservices\.com|earn a certificate|invite you to join our internship program|certificate of completion)\b/i.test(text)
  ) {
    return "unsolicited_internship_spam";
  }
  if (/\b(?:unsubscribe from newsletter|weekly digest|webinar invite|black friday|discount code)\b/i.test(text)) {
    return "promotional_noise";
  }
  return null;
}

function isPromotionalJobAlert(subject, sender, body) {
  const fromLower = String(sender || "").toLowerCase();
  const text = (String(subject || "") + "\n" + fromLower + "\n" + String(body || "")).toLowerCase();
  if (fromLower.indexOf("student@internshala.com") !== -1) {
    return true;
  }
  return /(?:new opportunities for|matching your profile|perfect match for these|desired ctc|apply for free on internshala jobs|\bis hiring for\b|\bis promoting\b)/i.test(
    text
  );
}

function classifyStatusEmail(subject, sender, body) {
  const noiseReason = detectNoiseReason(subject, sender, body);
  if (noiseReason) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: noiseReason };
  }
  if (isPromotionalJobAlert(subject, sender, body)) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: "promotional_job_alert" };
  }

  const text = (String(subject || "") + "\n" + String(sender || "") + "\n" + String(body || "")).toLowerCase();
  if (/\b(offer letter|pleased to offer|formal offer|compensation package|welcome aboard|job offer)\b/i.test(text)) {
    return { status: "OFFER", confidence: 0.95, reason: "offer_signal" };
  }
  if (/\b(interview invitation|schedule an interview|interview slot|calendly\.com|technical round|hr round|hiring manager call|meet the team|zoom interview|google meet)\b/i.test(text)) {
    return { status: "INTERVIEW", confidence: 0.92, reason: "interview_signal" };
  }
  if (/\b(coding challenge|take-home|take home assignment|online assessment|hackerrank|codility|testgorilla|mercor|alignerr|micro1|turing|skills assessment|technical evaluation|complete your assessment)\b/i.test(text)) {
    return { status: "ASSESSMENT", confidence: 0.9, reason: "assessment_signal" };
  }
  if (/\b(unfortunately|not moving forward|regret to inform|decided not to proceed|other candidates|position has been filled|not selected|application was unsuccessful)\b/i.test(text)) {
    return { status: "REJECTED", confidence: 0.92, reason: "rejection_signal" };
  }
  if (/\b(thank you for applying|application received|we received your application|successfully applied|application submitted|application\s+(?:to\s+.+?\s+)?(?:was\s+|has\s+been\s+)?successfully\s+submitted|thanks for your interest in)\b/i.test(text)) {
    return { status: "APPLIED", confidence: 0.88, reason: "applied_confirmation" };
  }
  return { status: "IRRELEVANT", confidence: 0.2, reason: "no_career_signal" };
}

function detectPortal(sender, subject, body) {
  const blob = (String(sender || "") + "\n" + String(subject || "") + "\n" + String(body || "")).toLowerCase();
  if (blob.indexOf("wellfound") !== -1 || blob.indexOf("angel.co") !== -1) return "wellfound";
  if (blob.indexOf("internshala") !== -1) return "internshala";
  if (blob.indexOf("linkedin") !== -1) return "linkedin_alert";
  if (blob.indexOf("cutshort") !== -1) return "cutshort";
  if (blob.indexOf("instahyre") !== -1) return "instahyre";
  if (blob.indexOf("himalayas") !== -1) return "himalayas";
  return "email_alert";
}

function extractSubjectRoleAndCompany(subject, portal) {
  const cleanSubj = String(subject || "")
    .replace(/^(?:new job alert|job alert|internshala|wellfound|cutshort|instahyre|himalayas|linkedin):\s*/i, "")
    .trim();

  const hiringMatch = cleanSubj.match(/^(.+?)\s+is\s+(?:hiring|promoting)\s+(?:for\s+)?(?:an?\s+)?(.+?)(?:\s*[!|].*)?$/i);
  if (hiringMatch) {
    return {
      company: hiringMatch[1].trim(),
      title: hiringMatch[2].replace(/^['"]|['"]$/g, "").trim(),
    };
  }

  const oppMatch = cleanSubj.match(/opportunities\s+for\s+['"]?([^'"]+)['"]?/i);
  if (oppMatch) {
    return {
      title: oppMatch[1].trim(),
      company: portal === "internshala" ? "Internshala" : portal,
    };
  }

  const parts = cleanSubj.split(/\s+(?:at|@|-)\s+/i);
  return {
    title: (parts[0] || "Remote Opportunity").trim(),
    company: (parts[1] || portal).trim(),
  };
}

function parseJobAlertEmail(subject, sender, body) {
  if (detectNoiseReason(subject, sender, body)) {
    return [];
  }

  const portal = detectPortal(sender, subject, body);
  const rawBody = String(body || "");
  const lines = rawBody
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !FOOTER_LINE_RE.test(l) && l.charAt(0) !== "<");
  const allUrls = rawBody.match(/https?:\/\/[^\s<>"')]+/g) || [];
  const urls = allUrls.filter((u) => !NOISE_URL_RE.test(u));
  const items = [];
  const seenUrls = {};
  const isInternshalaBlast = portal === "internshala" && isPromotionalJobAlert(subject, sender, body);

  if (!isInternshalaBlast) {
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const urlMatch = line.match(/https?:\/\/[^\s<>"')]+/);
      const atMatch = line.match(/^(.+?)\s+(?:@|at)\s+([^|\-–]+?)(?:\s*[|\-–]\s*(.+))?$/i);
      if (atMatch) {
        const title = atMatch[1].trim();
        const company = atMatch[2].trim();
        let applyUrl = urlMatch && !NOISE_URL_RE.test(urlMatch[0]) ? urlMatch[0] : (urls[0] || "");
        const canon = normalizeUrl(applyUrl);
        if (title && company && canon && !seenUrls[canon]) {
          seenUrls[canon] = true;
          items.push({
            title: title,
            company: company,
            portal: portal,
            apply_url: applyUrl,
            canonical_url: canon,
            snippet: line.slice(0, 240),
          });
        }
      }
    }
  }

  if (items.length === 0 && urls.length > 0) {
    const extracted = extractSubjectRoleAndCompany(subject, portal);
    const applyUrl = urls[0];
    const canon = normalizeUrl(applyUrl);
    if (canon) {
      items.push({
        title: extracted.title,
        company: extracted.company,
        portal: portal,
        apply_url: applyUrl,
        canonical_url: canon,
        snippet: String(subject || rawBody).slice(0, 240).replace(/\s+/g, " ").trim(),
      });
    }
  }
  return items;
}
