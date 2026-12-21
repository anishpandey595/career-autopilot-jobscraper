/**
 * Pure-JS classification and job-alert parsing core for Career Autopilot Stage 4.
 * Mirrored in Code.gs and runnable directly under Node.js for automated verification.
 */

const CONFIG = {
  USER_EMAIL: "",
};

const STATUS_PRECEDENCE = {
  NEW: 1,
  SHORTLISTED: 2,
  APPLIED: 3,
  ASSESSMENT: 4,
  INTERVIEW: 5,
  OFFER: 6,
  REJECTED: 6,
  SKIPPED: 6,
};

const NOISE_URL_RE = /(?:unsubscribe|preferences|optout|privacy|terms|facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|play\.google\.com|apps\.apple\.com)/i;
const FOOTER_LINE_RE = /(?:unsubscribe|privacy policy|terms of service|all rights reserved|view in browser|download the app|manage preferences|copyright\s*©)/i;

function normalizeUrl(rawUrl) {
  const raw = String(rawUrl || "").trim();
  if (!raw) return "";
  try {
    const u = new URL(raw);
    const dropPrefixes = ["utm_"];
    const dropExact = new Set(["ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid", "trk", "source", "s"]);
    const kept = [];
    for (const [k, v] of u.searchParams.entries()) {
      const kl = k.toLowerCase();
      if (dropExact.has(kl)) continue;
      if (dropPrefixes.some((p) => kl.startsWith(p))) continue;
      kept.push([k, v]);
    }
    kept.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    u.search = kept.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
    u.hash = "";
    let out = u.toString();
    if (u.pathname !== "/" && out.endsWith("/")) {
      out = out.slice(0, -1);
    }
    return out;
  } catch (_) {
    return raw;
  }
}

function detectNoiseReason(subject, sender, body, userEmail = "") {
  const subj = String(subject || "");
  const from = String(sender || "");
  const rawBody = String(body || "");
  const fromLower = from.toLowerCase();
  const text = `${subj}\n${from}\n${rawBody}`.toLowerCase();
  const selfEmail = String(userEmail || CONFIG.USER_EMAIL || "").trim().toLowerCase();

  // 1. Self-sent emails
  if (selfEmail && fromLower.includes(selfEmail)) {
    return "self_sent_email";
  }

  // 1b. Job safety / scam-awareness advisories (e.g., Naukri "How to make your job search safer")
  if (
    /\b(?:make your job search safer|job search safer|fake job offer|fraudulent job offer|job scam|avoid job scams|beware of fake|stay safe from fraud|recruitment fraud|never pay money for a job)\b/i.test(text)
  ) {
    return "job_safety_advisory";
  }

  // 2. Financial / stock digests
  if (
    fromLower.includes("groww.in") ||
    /\b(?:groww\.in|sensex|nifty|repo rate|stoppage ratio|ipo listing|mutual fund|bse sensex|nifty 50)\b/i.test(text)
  ) {
    return "financial_digest";
  }

  // 3. Banking / phishing notices
  if (
    fromLower.includes("sbi.co.in") ||
    text.includes("report.phishing") ||
    /\b(?:sbi\.co\.in|report\.phishing|state bank of india|sbi yono|unauthorized transaction|kyc update)\b/i.test(text)
  ) {
    return "banking_security_notice";
  }

  // 4. Internshala Trainings course ads
  if (
    /\b(?:learn at your own pace|internshala trainings|certified online training)\b/i.test(text)
  ) {
    return "internshala_trainings_ad";
  }

  // 5. Unsolicited mass internship-program invites (e.g., Uptricks)
  if (
    fromLower.includes("uptricksservices.com") ||
    /\b(?:uptricksservices\.com|earn a certificate|invite you to join our internship program|certificate of completion)\b/i.test(text)
  ) {
    return "unsolicited_internship_spam";
  }

  // 6. General promotional / newsletter noise
  if (/\b(?:unsubscribe from newsletter|weekly digest|webinar invite|black friday|discount code)\b/i.test(text)) {
    return "promotional_noise";
  }

  return null;
}

function isPromotionalJobAlert(subject, sender, body) {
  const fromLower = String(sender || "").toLowerCase();
  const text = `${String(subject || "")}\n${fromLower}\n${String(body || "")}`.toLowerCase();
  if (fromLower.includes("student@internshala.com")) {
    return true;
  }
  return /(?:new opportunities for|matching your profile|perfect match for these|desired ctc|apply for free on internshala jobs|\bis hiring for\b|\bis promoting\b)/i.test(
    text
  );
}

function classifyStatusEmail(subject, sender, body, userEmail = "") {
  const noiseReason = detectNoiseReason(subject, sender, body, userEmail);
  if (noiseReason) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: noiseReason };
  }

  if (isPromotionalJobAlert(subject, sender, body)) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: "promotional_job_alert" };
  }

  const subj = String(subject || "");
  const from = String(sender || "");
  const text = `${subj}\n${from}\n${String(body || "")}`.toLowerCase();

  // Offer
  if (/\b(offer letter|pleased to offer|formal offer|compensation package|welcome aboard|job offer)\b/i.test(text)) {
    return { status: "OFFER", confidence: 0.95, reason: "offer_signal" };
  }

  // Interview
  if (/\b(interview invitation|schedule an interview|interview slot|calendly\.com|technical round|hr round|hiring manager call|meet the team|zoom interview|google meet)\b/i.test(text)) {
    return { status: "INTERVIEW", confidence: 0.92, reason: "interview_signal" };
  }

  // Assessment / Coding Challenge / AI Evaluation Screening (Alignerr, micro1, Turing, Mercor, HackerRank, etc.)
  if (/\b(coding challenge|take-home|take home assignment|online assessment|hackerrank|codility|testgorilla|mercor|alignerr|micro1|turing|skills assessment|technical evaluation|complete your assessment)\b/i.test(text)) {
    return { status: "ASSESSMENT", confidence: 0.9, reason: "assessment_signal" };
  }

  // Rejection
  if (/\b(unfortunately|not moving forward|regret to inform|decided not to proceed|other candidates|position has been filled|not selected|application was unsuccessful)\b/i.test(text)) {
    return { status: "REJECTED", confidence: 0.92, reason: "rejection_signal" };
  }

  // Application confirmation (Greenhouse, Lever, Ashby, Wellfound, Internshala, LinkedIn, etc.)
  if (/\b(thank you for applying|application received|we received your application|successfully applied|application submitted|application\s+(?:to\s+.+?\s+)?(?:was\s+|has\s+been\s+)?successfully\s+submitted|thanks for your interest in)\b/i.test(text)) {
    return { status: "APPLIED", confidence: 0.88, reason: "applied_confirmation" };
  }

  return { status: "IRRELEVANT", confidence: 0.2, reason: "no_career_signal" };
}

function detectPortal(sender, subject, body) {
  const blob = `${sender || ""}\n${subject || ""}\n${body || ""}`.toLowerCase();
  if (blob.includes("wellfound") || blob.includes("angel.co")) return "wellfound";
  if (blob.includes("internshala")) return "internshala";
  if (blob.includes("linkedin")) return "linkedin_alert";
  if (blob.includes("cutshort")) return "cutshort";
  if (blob.includes("instahyre")) return "instahyre";
  if (blob.includes("himalayas")) return "himalayas";
  return "email_alert";
}

function extractSubjectRoleAndCompany(subject, portal) {
  const cleanSubj = String(subject || "")
    .replace(/^(?:new job alert|job alert|internshala|wellfound|cutshort|instahyre|himalayas|linkedin):\s*/i, "")
    .trim();

  // "<Company> is hiring for [a/an] <Role>"
  const hiringMatch = cleanSubj.match(/^(.+?)\s+is\s+(?:hiring|promoting)\s+(?:for\s+)?(?:an?\s+)?(.+?)(?:\s*[!|].*)?$/i);
  if (hiringMatch) {
    return {
      company: hiringMatch[1].trim(),
      title: hiringMatch[2].replace(/^['"]|['"]$/g, "").trim(),
    };
  }

  // "[N new] opportunities for '<Role>'"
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

function parseJobAlertEmail(subject, sender, body, userEmail = "") {
  if (detectNoiseReason(subject, sender, body, userEmail)) {
    return [];
  }

  const portal = detectPortal(sender, subject, body);
  const rawBody = String(body || "");
  const lines = rawBody
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !FOOTER_LINE_RE.test(l) && !/^</.test(l));
  const allUrls = rawBody.match(/https?:\/\/[^\s<>"')]+/g) || [];
  const urls = allUrls.filter((u) => !NOISE_URL_RE.test(u));

  const items = [];
  const seenUrls = new Set();

  // For Internshala promotional blasts, prefer clean subject extraction over noisy HTML body fragments
  const isInternshalaBlast = portal === "internshala" && isPromotionalJobAlert(subject, sender, body);

  if (!isInternshalaBlast) {
    // Extract structured lines like "Role @ Company - https://..." or "Role at Company | https://..."
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const urlMatch = line.match(/https?:\/\/[^\s<>"')]+/);
      const atMatch = line.match(/^(.+?)\s+(?:@|at)\s+([^|\-–]+?)(?:\s*[|\-–]\s*(.+))?$/i);
      if (atMatch) {
        const title = atMatch[1].trim();
        const company = atMatch[2].trim();
        let applyUrl = urlMatch && !NOISE_URL_RE.test(urlMatch[0]) ? urlMatch[0] : "";
        if (!applyUrl && i + 1 < lines.length) {
          const nextUrl = lines[i + 1].match(/https?:\/\/[^\s<>"')]+/);
          if (nextUrl && !NOISE_URL_RE.test(nextUrl[0])) applyUrl = nextUrl[0];
        }
        if (!applyUrl && urls.length > 0) {
          applyUrl = urls[0];
        }
        const canon = normalizeUrl(applyUrl);
        if (title && company && canon && !seenUrls.has(canon)) {
          seenUrls.add(canon);
          items.push({
            title,
            company,
            portal,
            apply_url: applyUrl,
            canonical_url: canon,
            snippet: line.slice(0, 240),
          });
        }
      }
    }
  }

  // Fallback (and primary path for Internshala subject-based alerts): subject + first clean URL
  if (items.length === 0 && urls.length > 0) {
    const extracted = extractSubjectRoleAndCompany(subject, portal);
    const applyUrl = urls[0];
    const canon = normalizeUrl(applyUrl);
    if (canon) {
      items.push({
        title: extracted.title,
        company: extracted.company,
        portal,
        apply_url: applyUrl,
        canonical_url: canon,
        snippet: String(subject || rawBody).slice(0, 240).replace(/\s+/g, " ").trim(),
      });
    }
  }

  return items;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    CONFIG,
    STATUS_PRECEDENCE,
    normalizeUrl,
    detectNoiseReason,
    isPromotionalJobAlert,
    classifyStatusEmail,
    detectPortal,
    extractSubjectRoleAndCompany,
    parseJobAlertEmail,
  };
}
