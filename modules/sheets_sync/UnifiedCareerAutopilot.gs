/**
 * Career Autopilot — Unified Google Apps Script (UnifiedCareerAutopilot.gs)
 *
 * Single Master Google Sheet: "Career Autopilot Tracker"
 * Clean Row-1 / Column-A tabs:
 *   1. Action_Queue         (A..M): active PENDING jobs only
 *   2. All_Jobs_History     (A..N): APPLIED, REJECTED, SKIP/SKIPPED, INTERVIEW, ASSESSMENT, OFFER archive
 *   3. Applications_Tracker (A..I): 24/7 Gmail status tracking (NO Job_Alerts_Inbox / NO Daily_Job_Digest)
 *   4. Resumes_Vault               : left untouched by automation
 *
 * One-click trigger setup: run setupAllTriggers() once to register:
 *   - 15-min time-based trigger  -> syncCareerEmails()
 *   - Hourly time-based trigger  -> syncDailyRadarFromDrive()
 *   - Installable onEdit trigger -> handleRadarEdit(e) (required for DriveApp write access)
 *
 * STRICT SAFETY GUARANTEE:
 *   - Read-only on email bodies; ONLY adds CareerAutopilot/* labels.
 *   - NEVER deletes, trashes, archives, or sends any email.
 *   - NEVER creates or writes to Job_Alerts_Inbox or Daily_Job_Digest tabs.
 */

var CONFIG = {
  USER_EMAIL: (function () {
    try {
      return (typeof Session !== "undefined" && Session.getActiveUser && Session.getActiveUser().getEmail()) || "";
    } catch (_) {
      return "";
    }
  })(),
  ACTION_QUEUE_SHEET_NAME: "Action_Queue",
  HISTORY_SHEET_NAME: "All_Jobs_History",
  APPLICATIONS_TRACKER_NAME: "Applications_Tracker",
  RESUMES_VAULT_NAME: "Resumes_Vault",
  RADAR_ROOT_FOLDER: "Career_Autopilot_Resumes",
  RADAR_SYNC_FOLDER: "Sync",
  RADAR_FEED_FILENAME: "daily_jobs_feed.json",
  RADAR_DECISIONS_FILENAME: "sheet_decisions.json",
  LABEL_PROCESSED: "CareerAutopilot/Processed"
};

var ACTION_QUEUE_HEADERS = [
  "Date Found",
  "Status",
  "Priority",
  "Match Score",
  "Lane",
  "Role Title",
  "Company",
  "Remote Scope",
  "Key Specs",
  "Direct Apply URL",
  "Readable Resume File",
  "Google Drive Resume Link",
  "Job ID"
];

var HISTORY_HEADERS = [
  "Date Found",
  "Decision Date",
  "Status",
  "Priority",
  "Match Score",
  "Lane",
  "Role Title",
  "Company",
  "Remote Scope",
  "Key Specs",
  "Direct Apply URL",
  "Readable Resume File",
  "Google Drive Resume Link",
  "Job ID"
];

var APPLICATIONS_HEADERS = [
  "thread_id",
  "message_id",
  "received_at",
  "sender",
  "subject",
  "detected_status",
  "confidence",
  "reason",
  "snippet"
];

var ACTION_STATUS_OPTIONS = ["PENDING", "APPLIED", "REJECTED"];

var HEADER_ALIASES = {
  "date found": "date_found",
  "decision date": "decision_date",
  "status": "status",
  "priority": "priority",
  "match score": "score",
  "score": "score",
  "lane": "lane",
  "role title": "role_title",
  "company": "company",
  "remote scope": "remote_scope",
  "key specs": "key_specs",
  "direct apply url": "apply_url",
  "apply url": "apply_url",
  "recommended resume": "readable_resume_file",
  "readable resume file": "readable_resume_file",
  "resume file": "readable_resume_file",
  "google drive resume link": "drive_resume_url",
  "drive resume link": "drive_resume_url",
  "job id": "job_id",
  "thread_id": "thread_id",
  "message_id": "message_id",
  "received_at": "received_at",
  "sender": "sender",
  "subject": "subject",
  "detected_status": "detected_status",
  "confidence": "confidence",
  "reason": "reason",
  "snippet": "snippet"
};

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("Career Autopilot")
    .addItem("Sync Daily Radar Now", "syncDailyRadarFromDrive")
    .addItem("Sync Career Emails Now", "syncCareerEmails")
    .addItem("Setup All Triggers (1-Click)", "setupAllTriggers")
    .addItem("Export Decisions to Drive", "exportDecisionsNow")
    .addToUi();
}

function normalizeHeaderKey_(raw) {
  var k = String(raw || "").trim().toLowerCase().replace(/\s+/g, " ");
  return HEADER_ALIASES[k] || k;
}

/**
 * Dynamically detects header row and starting column (prefers Row 1 / Col A,
 * cleanly falls back if the table is shifted down/right e.g. Row 6 / Col B).
 */
function detectTableLayout_(sheet, expectedHeaders) {
  var maxScanRows = Math.min(Math.max(sheet.getLastRow(), 1), 10);
  var maxScanCols = Math.min(Math.max(sheet.getLastColumn(), expectedHeaders.length), 25);
  if (maxScanRows <= 0 || maxScanCols <= 0) {
    return buildDefaultLayout_(expectedHeaders, 1, 1);
  }

  var expectedKeys = {};
  for (var e = 0; e < expectedHeaders.length; e++) {
    expectedKeys[normalizeHeaderKey_(expectedHeaders[e])] = true;
  }

  var grid = sheet.getRange(1, 1, maxScanRows, maxScanCols).getValues();
  var bestScore = 0;
  var bestRow = 1;
  var bestStartCol = 1;
  var bestColMap = {};

  for (var r = 0; r < grid.length; r++) {
    var rowHits = 0;
    var firstCol = -1;
    var colMap = {};
    for (var c = 0; c < grid[r].length; c++) {
      var key = normalizeHeaderKey_(grid[r][c]);
      if (key && expectedKeys[key] && !colMap[key]) {
        colMap[key] = c + 1; // 1-based sheet column
        rowHits++;
        if (firstCol === -1) {
          firstCol = c + 1;
        }
      }
    }
    if (rowHits > bestScore) {
      bestScore = rowHits;
      bestRow = r + 1;
      bestStartCol = firstCol === -1 ? 1 : firstCol;
      bestColMap = colMap;
    }
  }

  if (bestScore < 3) {
    return buildDefaultLayout_(expectedHeaders, 1, 1);
  }

  return {
    headerRow: bestRow,
    startCol: bestStartCol,
    dataStartRow: bestRow + 1,
    totalCols: expectedHeaders.length,
    colMap: bestColMap
  };
}

function buildDefaultLayout_(expectedHeaders, headerRow, startCol) {
  var colMap = {};
  for (var i = 0; i < expectedHeaders.length; i++) {
    colMap[normalizeHeaderKey_(expectedHeaders[i])] = startCol + i;
  }
  return {
    headerRow: headerRow,
    startCol: startCol,
    dataStartRow: headerRow + 1,
    totalCols: expectedHeaders.length,
    colMap: colMap
  };
}

function normalizeStatus_(rawStatus) {
  var s = String(rawStatus || "").trim().toUpperCase();
  if (!s || s === "NEW" || s === "PENDING" || s === "SHORTLISTED") {
    return "PENDING";
  }
  if (s === "SKIP" || s === "SKIPPED") {
    return "SKIPPED";
  }
  if (s === "REJECTED" || s === "IGNORED") {
    return "REJECTED";
  }
  return s;
}

function isHistoryStatus_(normStatus) {
  return (
    normStatus === "APPLIED" ||
    normStatus === "REJECTED" ||
    normStatus === "SKIPPED" ||
    normStatus === "INTERVIEW" ||
    normStatus === "ASSESSMENT" ||
    normStatus === "OFFER"
  );
}

function computePriority_(score, explicitPriority, status) {
  if (normalizeStatus_(status) === "SKIPPED") {
    return "Filtered";
  }
  var p = String(explicitPriority || "").trim().toUpperCase();
  if (p === "TOP PICK" || p === "HIGH" || p === "NORMAL" || p === "LOW") return p;
  if (p === "FILTERED") return "Filtered";
  var n = Number(score || 0);
  if (n >= 80) return "TOP PICK";
  if (n >= 70) return "HIGH";
  if (n >= 65) return "NORMAL";
  return "LOW";
}

function formatTableRow_(sheet, rowIndex, numCols, isHistory, layout) {
  var startCol = layout && layout.startCol ? layout.startCol : 1;
  var range = sheet.getRange(rowIndex, startCol, 1, numCols);
  if (typeof range.setBorder === "function") {
    var borderStyle = (typeof SpreadsheetApp !== "undefined" && SpreadsheetApp.BorderStyle && SpreadsheetApp.BorderStyle.SOLID)
      ? SpreadsheetApp.BorderStyle.SOLID
      : "SOLID";
    range.setBorder(true, true, true, true, true, true, "#D1D5DB", borderStyle);
  }
  if (typeof range.setVerticalAlignment === "function") {
    range.setVerticalAlignment("middle");
  }
  if (typeof range.setFontFamily === "function") {
    range.setFontFamily("Roboto");
  }
  if (typeof range.setFontSize === "function") {
    range.setFontSize(10);
  }
  if (typeof range.setBackground === "function") {
    range.setBackground(rowIndex % 2 === 0 ? "#FFFFFF" : "#F8FAFC");
  }
  // Enforce YYYY-MM-DD text/date formatting so raw serial dates (like 46377) never appear
  if (layout && layout.colMap) {
    if (layout.colMap.date_found) {
      var dfRange = sheet.getRange(rowIndex, layout.colMap.date_found, 1, 1);
      if (typeof dfRange.setNumberFormat === "function") {
        dfRange.setNumberFormat("yyyy-mm-dd");
      }
    }
    if (isHistory && layout.colMap.decision_date) {
      var ddRange = sheet.getRange(rowIndex, layout.colMap.decision_date, 1, 1);
      if (typeof ddRange.setNumberFormat === "function") {
        ddRange.setNumberFormat("yyyy-mm-dd");
      }
    }
    if (!isHistory && layout.colMap.status && typeof SpreadsheetApp !== "undefined" && SpreadsheetApp.newDataValidation) {
      var rule = SpreadsheetApp.newDataValidation()
        .requireValueInList(ACTION_STATUS_OPTIONS, true)
        .setAllowInvalid(false)
        .build();
      var stRange = sheet.getRange(rowIndex, layout.colMap.status, 1, 1);
      if (typeof stRange.setDataValidation === "function") {
        stRange.setDataValidation(rule);
      }
    }
  }
}

function todayDateStr_() {
  return new Date().toISOString().slice(0, 10);
}

function getOrCreateSheet_(ss, sheetName, headers, applyStatusValidation) {
  var sheet = ss.getSheetByName(sheetName);
  if (!sheet) {
    sheet = ss.insertSheet(sheetName);
  }
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    if (typeof sheet.setFrozenRows === "function") {
      sheet.setFrozenRows(1);
    }
  }
  var layout = detectTableLayout_(sheet, headers);
  if (applyStatusValidation && layout.colMap.status && typeof SpreadsheetApp !== "undefined" && SpreadsheetApp.newDataValidation) {
    var rule = SpreadsheetApp.newDataValidation()
      .requireValueInList(ACTION_STATUS_OPTIONS, true)
      .setAllowInvalid(false)
      .build();
    var maxRows = Math.max(sheet.getMaxRows() - layout.headerRow, 1);
    sheet.getRange(layout.dataStartRow, layout.colMap.status, maxRows, 1).setDataValidation(rule);
  }
  return { sheet: sheet, layout: layout };
}

function rowToRecord_(rowValues, startCol, colMap) {
  var rec = {};
  for (var key in colMap) {
    if (Object.prototype.hasOwnProperty.call(colMap, key)) {
      var idx = colMap[key] - startCol;
      rec[key] = idx >= 0 && idx < rowValues.length ? rowValues[idx] : "";
    }
  }
  return rec;
}

function buildRowFromRecord_(record, headers, layout) {
  var out = new Array(layout.totalCols);
  for (var i = 0; i < out.length; i++) out[i] = "";
  for (var h = 0; h < headers.length; h++) {
    var key = normalizeHeaderKey_(headers[h]);
    var col = layout.colMap[key];
    if (col) {
      var idx = col - layout.startCol;
      if (idx >= 0 && idx < out.length && Object.prototype.hasOwnProperty.call(record, key)) {
        out[idx] = record[key];
      }
    }
  }
  return out;
}

function recordFromFeedItem_(item, statusOverride, decisionDate) {
  var normStatus = statusOverride || normalizeStatus_(item.status);
  var score = Number(item.score || 0);
  var matchScore = item.match_score !== undefined && item.match_score !== null && item.match_score !== ""
    ? Number(item.match_score)
    : score;
  return {
    date_found: String(item.date_found || todayDateStr_()).trim(),
    decision_date: decisionDate || (isHistoryStatus_(normStatus) ? todayDateStr_() : ""),
    status: normStatus,
    priority: computePriority_(matchScore, item.priority, normStatus),
    score: score,
    lane: String(item.lane || ""),
    role_title: String(item.role_title || ""),
    company: String(item.company || ""),
    remote_scope: String(item.remote_scope || ""),
    key_specs: String(item.key_specs || ""),
    apply_url: String(item.apply_url || ""),
    readable_resume_file: String(item.recommended_resume || item.readable_resume_file || ""),
    drive_resume_url: String(item.drive_resume_url || ""),
    job_id: String(item.job_id || "").trim()
  };
}

function getLayoutWidth_(layout, headers) {
  var maxCol = layout.startCol + headers.length - 1;
  for (var key in layout.colMap) {
    if (Object.prototype.hasOwnProperty.call(layout.colMap, key) && layout.colMap[key] > maxCol) {
      maxCol = layout.colMap[key];
    }
  }
  return Math.max(maxCol - layout.startCol + 1, headers.length);
}

function indexSheetByJobId_(sheet, layout, headers) {
  var byJobId = {};
  var lastRow = sheet.getLastRow();
  if (lastRow < layout.dataStartRow) {
    return byJobId;
  }
  var numRows = lastRow - layout.dataStartRow + 1;
  var width = getLayoutWidth_(layout, headers);
  var values = sheet.getRange(layout.dataStartRow, layout.startCol, numRows, width).getValues();
  var jobIdOffset = (layout.colMap.job_id || (layout.startCol + headers.length - 1)) - layout.startCol;

  for (var i = 0; i < values.length; i++) {
    var jobId = String(values[i][jobIdOffset] || "").trim();
    if (jobId) {
      byJobId[jobId] = {
        rowIndex: layout.dataStartRow + i,
        values: values[i],
        record: rowToRecord_(values[i], layout.startCol, layout.colMap)
      };
    }
  }
  return byJobId;
}

function upsertRecordIntoHistory_(historySheet, historyLayout, historyIndex, record) {
  var jobId = String(record.job_id || "").trim();
  if (!jobId) return;

  var normStatus = normalizeStatus_(record.status);
  record.status = normStatus;
  if (!record.decision_date) {
    record.decision_date = todayDateStr_();
  }
  record.priority = computePriority_(record.score, record.priority, normStatus);

  if (historyIndex[jobId]) {
    var targetRow = historyIndex[jobId].rowIndex;
    var existingStatus = normalizeStatus_(historyIndex[jobId].record ? historyIndex[jobId].record.status : "");
    // NEVER overwrite user-decided APPLIED / REJECTED / INTERVIEW / ASSESSMENT / OFFER with SKIPPED
    var protectedStatuses = { APPLIED: true, REJECTED: true, INTERVIEW: true, ASSESSMENT: true, OFFER: true };
    if (historyLayout.colMap.status && !(normStatus === "SKIPPED" && protectedStatuses[existingStatus])) {
      historySheet.getRange(targetRow, historyLayout.colMap.status).setValue(normStatus);
      if (historyLayout.colMap.priority && normStatus === "SKIPPED") {
        historySheet.getRange(targetRow, historyLayout.colMap.priority).setValue("Filtered");
      }
      if (historyIndex[jobId].record) {
        historyIndex[jobId].record.status = normStatus;
      }
    }
    if (historyLayout.colMap.readable_resume_file && record.readable_resume_file) {
      historySheet.getRange(targetRow, historyLayout.colMap.readable_resume_file).setValue(record.readable_resume_file);
    }
    if (historyLayout.colMap.drive_resume_url && record.drive_resume_url) {
      historySheet.getRange(targetRow, historyLayout.colMap.drive_resume_url).setValue(record.drive_resume_url);
    }
    formatTableRow_(historySheet, targetRow, historyLayout.totalCols, true, historyLayout);
  } else {
    var rowValues = buildRowFromRecord_(record, HISTORY_HEADERS, historyLayout);
    var writeRow = Math.max(historySheet.getLastRow() + 1, historyLayout.dataStartRow);
    historySheet.getRange(writeRow, historyLayout.startCol, 1, rowValues.length).setValues([rowValues]);
    formatTableRow_(historySheet, writeRow, rowValues.length, true, historyLayout);
    historyIndex[jobId] = {
      rowIndex: writeRow,
      values: rowValues,
      record: record
    };
  }
}

function findSyncFolder_() {
  var rootFolders = DriveApp.getFoldersByName(CONFIG.RADAR_ROOT_FOLDER);
  if (!rootFolders.hasNext()) {
    throw new Error("Drive folder not found: " + CONFIG.RADAR_ROOT_FOLDER);
  }
  var rootFolder = rootFolders.next();
  var syncFolders = rootFolder.getFoldersByName(CONFIG.RADAR_SYNC_FOLDER);
  if (!syncFolders.hasNext()) {
    throw new Error("Drive subfolder not found: " + CONFIG.RADAR_ROOT_FOLDER + "/" + CONFIG.RADAR_SYNC_FOLDER);
  }
  return syncFolders.next();
}

function findRadarFeedFile_(syncFolder) {
  var files = syncFolder.getFilesByName(CONFIG.RADAR_FEED_FILENAME);
  if (!files.hasNext()) {
    throw new Error("Feed JSON not found: " + CONFIG.RADAR_FEED_FILENAME);
  }
  return files.next();
}

function exportDecisionsToDrive_(syncFolder, historySheet, historyLayout) {
  var lastRow = historySheet.getLastRow();
  var decisions = [];
  var nowIso = new Date().toISOString();

  if (lastRow >= historyLayout.dataStartRow) {
    var numRows = lastRow - historyLayout.dataStartRow + 1;
    var width = getLayoutWidth_(historyLayout, HISTORY_HEADERS);
    var values = historySheet.getRange(historyLayout.dataStartRow, historyLayout.startCol, numRows, width).getValues();
    for (var i = 0; i < values.length; i++) {
      var rec = rowToRecord_(values[i], historyLayout.startCol, historyLayout.colMap);
      var status = normalizeStatus_(rec.status);
      var jobId = String(rec.job_id || "").trim();
      if (!jobId) continue;
      if (status === "APPLIED" || status === "REJECTED" || status === "SKIPPED") {
        decisions.push({
          job_id: jobId,
          status: status,
          updated_at: nowIso
        });
      }
    }
  }

  var payload = {
    updated_at: nowIso,
    count: decisions.length,
    decisions: decisions
  };
  var content = JSON.stringify(payload, null, 2);
  var files = syncFolder.getFilesByName(CONFIG.RADAR_DECISIONS_FILENAME);
  if (files.hasNext()) {
    files.next().setContent(content);
  } else {
    syncFolder.createFile(CONFIG.RADAR_DECISIONS_FILENAME, content, "text/plain");
  }
  return decisions.length;
}

function exportDecisionsNow() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var hist = getOrCreateSheet_(ss, CONFIG.HISTORY_SHEET_NAME, HISTORY_HEADERS, false);
  var syncFolder = findSyncFolder_();
  return exportDecisionsToDrive_(syncFolder, hist.sheet, hist.layout);
}

function sweepDecidedRowsFromActionQueue_(actionSheet, actionLayout, historySheet, historyLayout, historyIndex) {
  var lastRow = actionSheet.getLastRow();
  if (lastRow < actionLayout.dataStartRow) {
    return 0;
  }
  var numRows = lastRow - actionLayout.dataStartRow + 1;
  var width = getLayoutWidth_(actionLayout, ACTION_QUEUE_HEADERS);
  var values = actionSheet.getRange(actionLayout.dataStartRow, actionLayout.startCol, numRows, width).getValues();
  var moved = 0;

  for (var i = values.length - 1; i >= 0; i--) {
    var rec = rowToRecord_(values[i], actionLayout.startCol, actionLayout.colMap);
    var normStatus = normalizeStatus_(rec.status);
    if (isHistoryStatus_(normStatus)) {
      rec.status = normStatus;
      rec.decision_date = todayDateStr_();
      upsertRecordIntoHistory_(historySheet, historyLayout, historyIndex, rec);
      actionSheet.deleteRow(actionLayout.dataStartRow + i);
      moved++;
    }
  }
  return moved;
}

/**
 * Installable onEdit trigger handler.
 * Moves Action_Queue rows marked APPLIED, REJECTED, or SKIP to All_Jobs_History
 * and immediately exports sheet_decisions.json to Google Drive.
 */
function handleRadarEdit(e) {
  if (!e || !e.range) return false;
  var sheet = e.range.getSheet();
  if (!sheet || sheet.getName() !== CONFIG.ACTION_QUEUE_SHEET_NAME) return false;

  var actionLayout = detectTableLayout_(sheet, ACTION_QUEUE_HEADERS);
  var statusCol = actionLayout.colMap.status;
  if (!statusCol) return false;

  var startCol = e.range.getColumn();
  var endCol = startCol + e.range.getNumColumns() - 1;
  if (statusCol < startCol || statusCol > endCol) return false;

  var startRow = e.range.getRow();
  var numRows = e.range.getNumRows();
  if (startRow + numRows - 1 < actionLayout.dataStartRow) return false;

  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var hist = getOrCreateSheet_(ss, CONFIG.HISTORY_SHEET_NAME, HISTORY_HEADERS, false);
  var historyIndex = indexSheetByJobId_(hist.sheet, hist.layout, HISTORY_HEADERS);
  var width = getLayoutWidth_(actionLayout, ACTION_QUEUE_HEADERS);
  var movedAny = false;

  for (var offset = numRows - 1; offset >= 0; offset--) {
    var rowIndex = startRow + offset;
    if (rowIndex < actionLayout.dataStartRow || rowIndex > sheet.getLastRow()) {
      continue;
    }
    var rowValues = sheet.getRange(rowIndex, actionLayout.startCol, 1, width).getValues()[0];
    var rec = rowToRecord_(rowValues, actionLayout.startCol, actionLayout.colMap);
    var normStatus = normalizeStatus_(rec.status);
    if (normStatus === "APPLIED" || normStatus === "REJECTED" || normStatus === "SKIPPED") {
      rec.status = normStatus;
      rec.decision_date = todayDateStr_();
      if (normStatus === "SKIPPED") {
        rec.priority = "Filtered";
      }
      upsertRecordIntoHistory_(hist.sheet, hist.layout, historyIndex, rec);
      sheet.deleteRow(rowIndex);
      movedAny = true;
    }
  }

  if (movedAny) {
    var syncFolder = findSyncFolder_();
    exportDecisionsToDrive_(syncFolder, hist.sheet, hist.layout);
  }
  return movedAny;
}

/**
 * Hourly Radar sync: pulls Sync/daily_jobs_feed.json, sweeps decided Action_Queue rows,
 * routes SKIPPED/APPLIED/REJECTED rows directly to All_Jobs_History, appends ONLY new
 * PENDING jobs to Action_Queue without duplicates, and exports sheet_decisions.json.
 */
function syncDailyRadarFromDrive() {
  var syncFolder = findSyncFolder_();
  var file = findRadarFeedFile_(syncFolder);
  var rawText = file.getBlob().getDataAsString("UTF-8");
  var parsed = JSON.parse(rawText);
  var jobs = Array.isArray(parsed) ? parsed : (parsed.jobs || []);

  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var action = getOrCreateSheet_(ss, CONFIG.ACTION_QUEUE_SHEET_NAME, ACTION_QUEUE_HEADERS, true);
  var hist = getOrCreateSheet_(ss, CONFIG.HISTORY_SHEET_NAME, HISTORY_HEADERS, false);
  var historyIndex = indexSheetByJobId_(hist.sheet, hist.layout, HISTORY_HEADERS);

  var swept = sweepDecidedRowsFromActionQueue_(action.sheet, action.layout, hist.sheet, hist.layout, historyIndex);
  var actionIndex = indexSheetByJobId_(action.sheet, action.layout, ACTION_QUEUE_HEADERS);

  var appendedAction = 0;
  var updatedAction = 0;
  var routedHistory = 0;

  for (var j = 0; j < jobs.length; j++) {
    var item = jobs[j];
    var dateFound = String(item.date_found || "").trim();
    var jobId = String(item.job_id || "").trim();
    if (!dateFound || !jobId) continue;

    var normStatus = normalizeStatus_(item.status);
    var resumeFile = String(item.recommended_resume || item.readable_resume_file || "");
    var driveUrl = String(item.drive_resume_url || "");

    // Never re-surface jobs already in All_Jobs_History back into Action_Queue.
    if (historyIndex[jobId]) {
      var histRow = historyIndex[jobId].rowIndex;
      if (hist.layout.colMap.readable_resume_file && resumeFile) {
        hist.sheet.getRange(histRow, hist.layout.colMap.readable_resume_file).setValue(resumeFile);
      }
      if (hist.layout.colMap.drive_resume_url && driveUrl) {
        hist.sheet.getRange(histRow, hist.layout.colMap.drive_resume_url).setValue(driveUrl);
      }
      continue;
    }

    // Route APPLIED / REJECTED / SKIP / SKIPPED / INTERVIEW / ASSESSMENT / OFFER directly to history.
    // If the row is currently PENDING in Action_Queue, auto-archive it to All_Jobs_History with today's Decision Date.
    // NEVER touch user-marked APPLIED or REJECTED rows already in Action_Queue.
    if (isHistoryStatus_(normStatus)) {
      if (actionIndex[jobId]) {
        var existingActionStatus = normalizeStatus_(
          actionIndex[jobId].record ? actionIndex[jobId].record.status : ""
        );
        if (existingActionStatus === "APPLIED" || existingActionStatus === "REJECTED") {
          // Preserve user decision (safety guard even if sweep didn't run)
          continue;
        }
        action.sheet.deleteRow(actionIndex[jobId].rowIndex);
        actionIndex = indexSheetByJobId_(action.sheet, action.layout, ACTION_QUEUE_HEADERS);
      }
      upsertRecordIntoHistory_(hist.sheet, hist.layout, historyIndex, recordFromFeedItem_(item, normStatus, todayDateStr_()));
      routedHistory++;
      continue;
    }

    // Actionable PENDING job: carry forward untouched PENDING rows without duplicates and refresh Priority/links.
    if (actionIndex[jobId]) {
      var targetRow = actionIndex[jobId].rowIndex;
      if (action.layout.colMap.priority) {
        var refreshedPriority = computePriority_(
          item.match_score !== undefined && item.match_score !== null && item.match_score !== ""
            ? item.match_score
            : item.score,
          item.priority,
          "PENDING"
        );
        action.sheet.getRange(targetRow, action.layout.colMap.priority).setValue(refreshedPriority);
      }
      if (action.layout.colMap.readable_resume_file && resumeFile) {
        action.sheet.getRange(targetRow, action.layout.colMap.readable_resume_file).setValue(resumeFile);
      }
      if (action.layout.colMap.drive_resume_url && driveUrl) {
        action.sheet.getRange(targetRow, action.layout.colMap.drive_resume_url).setValue(driveUrl);
      }
      formatTableRow_(action.sheet, targetRow, action.layout.totalCols, false, action.layout);
      updatedAction++;
    } else {
      var rec = recordFromFeedItem_(item, "PENDING", "");
      var rowValues = buildRowFromRecord_(rec, ACTION_QUEUE_HEADERS, action.layout);
      var writeRow = Math.max(action.sheet.getLastRow() + 1, action.layout.dataStartRow);
      action.sheet.getRange(writeRow, action.layout.startCol, 1, rowValues.length).setValues([rowValues]);
      formatTableRow_(action.sheet, writeRow, rowValues.length, false, action.layout);
      actionIndex[jobId] = { rowIndex: writeRow, values: rowValues, record: rec };
      appendedAction++;
    }
  }

  var exportedDecisions = exportDecisionsToDrive_(syncFolder, hist.sheet, hist.layout);
  return {
    appendedAction: appendedAction,
    updatedAction: updatedAction,
    sweptToHistory: swept,
    routedToHistory: routedHistory,
    exportedDecisions: exportedDecisions
  };
}

// ---------- Gmail Classification (Applications_Tracker ONLY — NO Job_Alerts_Inbox) ----------

function detectNoiseReason(subject, sender, body, userEmail) {
  var subj = String(subject || "");
  var from = String(sender || "");
  var rawBody = String(body || "");
  var fromLower = from.toLowerCase();
  var text = (subj + "\n" + from + "\n" + rawBody).toLowerCase();
  var selfEmail = String(userEmail || CONFIG.USER_EMAIL || "").trim().toLowerCase();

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
  var fromLower = String(sender || "").toLowerCase();
  var text = (String(subject || "") + "\n" + fromLower + "\n" + String(body || "")).toLowerCase();
  if (fromLower.indexOf("student@internshala.com") !== -1) {
    return true;
  }
  return /(?:new opportunities for|matching your profile|perfect match for these|desired ctc|apply for free on internshala jobs|\bis hiring for\b|\bis promoting\b)/i.test(text);
}

function classifyStatusEmail(subject, sender, body, userEmail) {
  var noiseReason = detectNoiseReason(subject, sender, body, userEmail);
  if (noiseReason) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: noiseReason };
  }
  if (isPromotionalJobAlert(subject, sender, body)) {
    return { status: "IRRELEVANT", confidence: 0.95, reason: "promotional_job_alert" };
  }

  var text = (String(subject || "") + "\n" + String(sender || "") + "\n" + String(body || "")).toLowerCase();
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

function getOrCreateLabel_(name) {
  var label = GmailApp.getUserLabelByName(name);
  if (!label) {
    label = GmailApp.createLabel(name);
  }
  return label;
}

/**
 * 15-minute Gmail tracker: writes ONLY to Applications_Tracker (never creates
 * or populates Job_Alerts_Inbox or Daily_Job_Digest).
 */
function syncCareerEmails() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var app = getOrCreateSheet_(ss, CONFIG.APPLICATIONS_TRACKER_NAME, APPLICATIONS_HEADERS, false);
  var appSheet = app.sheet;
  var appLayout = app.layout;
  var processedLabel = getOrCreateLabel_(CONFIG.LABEL_PROCESSED);

  var existingThreadIds = {};
  var lastRow = appSheet.getLastRow();
  if (lastRow >= appLayout.dataStartRow && appLayout.colMap.thread_id) {
    var ids = appSheet
      .getRange(appLayout.dataStartRow, appLayout.colMap.thread_id, lastRow - appLayout.dataStartRow + 1, 1)
      .getValues();
    for (var k = 0; k < ids.length; k++) {
      var existingId = String(ids[k][0] || "").trim();
      if (existingId) existingThreadIds[existingId] = true;
    }
  }

  var query =
    'newer_than:14d -label:"CareerAutopilot/Processed" (interview OR assessment OR offer OR application OR wellfound OR internshala OR cutshort OR instahyre OR himalayas OR naukri)';
  var threads = GmailApp.search(query, 0, 50);
  var logged = 0;

  for (var i = 0; i < threads.length; i++) {
    var thread = threads[i];
    var threadId = thread.getId();
    var messages = thread.getMessages();
    var msg = messages[messages.length - 1];
    var msgId = msg.getId();
    var subject = msg.getSubject() || "";
    var sender = msg.getFrom() || "";
    var body = msg.getPlainBody() || "";
    var receivedAt = msg.getDate().toISOString();

    var statusRes = classifyStatusEmail(subject, sender, body);
    if (statusRes.status !== "IRRELEVANT" && statusRes.status !== "NOISE" && !existingThreadIds[threadId]) {
      var rec = {
        thread_id: threadId,
        message_id: msgId,
        received_at: receivedAt,
        sender: sender,
        subject: subject,
        detected_status: statusRes.status,
        confidence: statusRes.confidence,
        reason: statusRes.reason,
        snippet: body.slice(0, 240).replace(/\s+/g, " ").trim()
      };
      var rowValues = buildRowFromRecord_(rec, APPLICATIONS_HEADERS, appLayout);
      var writeRow = Math.max(appSheet.getLastRow() + 1, appLayout.dataStartRow);
      appSheet.getRange(writeRow, appLayout.startCol, 1, rowValues.length).setValues([rowValues]);
      formatTableRow_(appSheet, writeRow, rowValues.length, false, appLayout);
      existingThreadIds[threadId] = true;
      logged++;
    }

    thread.addLabel(processedLabel);
  }
  return { scanned: threads.length, logged: logged };
}

/**
 * One-click trigger installer:
 *   1. Every 15 minutes  -> syncCareerEmails
 *   2. Every 1 hour      -> syncDailyRadarFromDrive
 *   3. Installable edit  -> handleRadarEdit
 */
function setupAllTriggers() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var triggers = ScriptApp.getProjectTriggers();
  for (var i = 0; i < triggers.length; i++) {
    var fn = triggers[i].getHandlerFunction();
    if (
      fn === "syncCareerEmails" ||
      fn === "syncDailyRadarFromDrive" ||
      fn === "handleRadarEdit" ||
      fn === "onEdit"
    ) {
      ScriptApp.deleteTrigger(triggers[i]);
    }
  }

  ScriptApp.newTrigger("syncCareerEmails").timeBased().everyMinutes(15).create();
  ScriptApp.newTrigger("syncDailyRadarFromDrive").timeBased().everyHours(1).create();
  ScriptApp.newTrigger("handleRadarEdit").forSpreadsheet(ss).onEdit().create();

  if (typeof Logger !== "undefined" && Logger.log) {
    Logger.log("Installed 15-min syncCareerEmails, hourly syncDailyRadarFromDrive, and installable handleRadarEdit triggers.");
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    CONFIG: CONFIG,
    ACTION_QUEUE_HEADERS: ACTION_QUEUE_HEADERS,
    HISTORY_HEADERS: HISTORY_HEADERS,
    APPLICATIONS_HEADERS: APPLICATIONS_HEADERS,
    detectTableLayout_: detectTableLayout_,
    normalizeStatus_: normalizeStatus_,
    isHistoryStatus_: isHistoryStatus_,
    computePriority_: computePriority_,
    formatTableRow_: formatTableRow_,
    detectNoiseReason: detectNoiseReason,
    isPromotionalJobAlert: isPromotionalJobAlert,
    classifyStatusEmail: classifyStatusEmail,
    handleRadarEdit: handleRadarEdit,
    syncDailyRadarFromDrive: syncDailyRadarFromDrive,
    syncCareerEmails: syncCareerEmails,
    setupAllTriggers: setupAllTriggers
  };
}
