/**
 * Career Autopilot - Daily Job Radar Google Sheets Two-Way Sync
 *
 * Maintains two tabs in "Career Autopilot - Daily Job Radar":
 *   1. "Action_Queue"     -> Only actionable PENDING jobs (carries forward untouched
 *                            PENDING rows from previous days without duplicates).
 *   2. "All_Jobs_History" -> Archive of APPLIED, REJECTED, SKIP, INTERVIEW, ASSESSMENT,
 *                            and OFFER rows.
 *
 * Installable Triggers (installed by setupRadarTrigger()):
 *   - Time-based daily 08:00 -> syncDailyRadarFromDrive()
 *   - Installable onEdit     -> handleRadarEdit(e) (required for DriveApp write access)
 *
 * Exports current APPLIED / REJECTED / SKIP job_ids to:
 *   Career_Autopilot_Resumes/Sync/sheet_decisions.json
 */

var CONFIG = {
  USER_EMAIL: (function () {
    try {
      return Session.getActiveUser().getEmail() || '';
    } catch (_) {
      return '';
    }
  })(),
  ACTION_QUEUE_SHEET_NAME: 'Action_Queue',
  HISTORY_SHEET_NAME: 'All_Jobs_History',
  RADAR_ROOT_FOLDER: 'Career_Autopilot_Resumes',
  RADAR_SYNC_FOLDER: 'Sync',
  RADAR_FEED_FILENAME: 'daily_jobs_feed.json',
  RADAR_DECISIONS_FILENAME: 'sheet_decisions.json'
};

var ACTION_QUEUE_SHEET_NAME = CONFIG.ACTION_QUEUE_SHEET_NAME;
var HISTORY_SHEET_NAME = CONFIG.HISTORY_SHEET_NAME;
var RADAR_ROOT_FOLDER = CONFIG.RADAR_ROOT_FOLDER;
var RADAR_SYNC_FOLDER = CONFIG.RADAR_SYNC_FOLDER;
var RADAR_FEED_FILENAME = CONFIG.RADAR_FEED_FILENAME;
var RADAR_DECISIONS_FILENAME = CONFIG.RADAR_DECISIONS_FILENAME;

var RADAR_HEADERS = [
  'Date Found',
  'Status',
  'Score',
  'Lane',
  'Role Title',
  'Company',
  'Remote Scope',
  'Key Specs',
  'Apply URL',
  'Resume File',
  'Drive Resume Link',
  'Job ID'
];

var STATUS_COL = 2;  // Column B
var RESUME_FILE_COL = 10; // Column J
var DRIVE_LINK_COL = 11;  // Column K
var JOB_ID_COL = 12; // Column L

var ACTION_STATUS_OPTIONS = ['PENDING', 'APPLIED', 'REJECTED', 'SKIP'];

function findSyncFolder_() {
  var rootFolders = DriveApp.getFoldersByName(RADAR_ROOT_FOLDER);
  if (!rootFolders.hasNext()) {
    throw new Error('Drive folder not found: ' + RADAR_ROOT_FOLDER);
  }
  var rootFolder = rootFolders.next();
  var syncFolders = rootFolder.getFoldersByName(RADAR_SYNC_FOLDER);
  if (!syncFolders.hasNext()) {
    throw new Error('Drive subfolder not found: ' + RADAR_ROOT_FOLDER + '/' + RADAR_SYNC_FOLDER);
  }
  return syncFolders.next();
}

function findRadarFeedFile_(syncFolder) {
  var files = syncFolder.getFilesByName(RADAR_FEED_FILENAME);
  if (!files.hasNext()) {
    throw new Error('Feed JSON not found: ' + RADAR_FEED_FILENAME);
  }
  return files.next();
}

function normalizeStatus_(rawStatus) {
  var s = String(rawStatus || '').trim().toUpperCase();
  if (!s || s === 'NEW' || s === 'PENDING' || s === 'SHORTLISTED') {
    return 'PENDING';
  }
  if (s === 'SKIP' || s === 'SKIPPED') {
    return 'SKIP';
  }
  if (s === 'REJECTED' || s === 'IGNORED') {
    return 'REJECTED';
  }
  return s;
}

function isHistoryStatus_(normStatus) {
  return (
    normStatus === 'APPLIED' ||
    normStatus === 'REJECTED' ||
    normStatus === 'SKIP' ||
    normStatus === 'INTERVIEW' ||
    normStatus === 'ASSESSMENT' ||
    normStatus === 'OFFER'
  );
}

function getOrCreateRadarSheet_(sheetName, applyStatusValidation) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(sheetName);
  if (!sheet) {
    sheet = ss.insertSheet(sheetName);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(RADAR_HEADERS);
    sheet.setFrozenRows(1);
  }
  if (applyStatusValidation) {
    var rule = SpreadsheetApp.newDataValidation()
      .requireValueInList(ACTION_STATUS_OPTIONS, true)
      .setAllowInvalid(false)
      .build();
    var maxRows = Math.max(sheet.getMaxRows() - 1, 1);
    sheet.getRange(2, STATUS_COL, maxRows, 1).setDataValidation(rule);
  }
  return sheet;
}

function indexSheetByJobId_(sheet) {
  var byJobId = {};
  var lastRow = sheet.getLastRow();
  if (lastRow <= 1) {
    return byJobId;
  }
  var values = sheet.getRange(2, 1, lastRow - 1, RADAR_HEADERS.length).getValues();
  for (var i = 0; i < values.length; i++) {
    var jobId = String(values[i][JOB_ID_COL - 1] || '').trim();
    if (jobId) {
      byJobId[jobId] = {
        rowIndex: i + 2,
        values: values[i]
      };
    }
  }
  return byJobId;
}

function buildRowFromFeedItem_(item, statusOverride) {
  return [
    String(item.date_found || '').trim(),
    statusOverride || normalizeStatus_(item.status),
    Number(item.score || 0),
    String(item.lane || ''),
    String(item.role_title || ''),
    String(item.company || ''),
    String(item.remote_scope || ''),
    String(item.key_specs || ''),
    String(item.apply_url || ''),
    String(item.readable_resume_file || ''),
    String(item.drive_resume_url || ''),
    String(item.job_id || '').trim()
  ];
}

function upsertRowIntoHistory_(historySheet, historyIndex, rowValues) {
  var jobId = String(rowValues[JOB_ID_COL - 1] || '').trim();
  if (!jobId) {
    return;
  }
  var normStatus = normalizeStatus_(rowValues[STATUS_COL - 1]);
  rowValues[STATUS_COL - 1] = normStatus;

  if (historyIndex[jobId]) {
    var targetRow = historyIndex[jobId].rowIndex;
    historySheet.getRange(targetRow, STATUS_COL).setValue(normStatus);
    if (rowValues[RESUME_FILE_COL - 1]) {
      historySheet.getRange(targetRow, RESUME_FILE_COL).setValue(rowValues[RESUME_FILE_COL - 1]);
    }
    if (rowValues[DRIVE_LINK_COL - 1]) {
      historySheet.getRange(targetRow, DRIVE_LINK_COL).setValue(rowValues[DRIVE_LINK_COL - 1]);
    }
  } else {
    historySheet.appendRow(rowValues);
    historyIndex[jobId] = {
      rowIndex: historySheet.getLastRow(),
      values: rowValues
    };
  }
}

function exportDecisionsToDrive_(syncFolder, historySheet) {
  var lastRow = historySheet.getLastRow();
  var decisions = [];
  var nowIso = new Date().toISOString();

  if (lastRow > 1) {
    var values = historySheet.getRange(2, 1, lastRow - 1, RADAR_HEADERS.length).getValues();
    for (var i = 0; i < values.length; i++) {
      var status = normalizeStatus_(values[i][STATUS_COL - 1]);
      var jobId = String(values[i][JOB_ID_COL - 1] || '').trim();
      if (!jobId) {
        continue;
      }
      if (status === 'APPLIED' || status === 'REJECTED' || status === 'SKIP') {
        decisions.push({
          job_id: jobId,
          status: status === 'SKIP' ? 'SKIPPED' : status,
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
  var files = syncFolder.getFilesByName(RADAR_DECISIONS_FILENAME);
  if (files.hasNext()) {
    files.next().setContent(content);
  } else {
    syncFolder.createFile(RADAR_DECISIONS_FILENAME, content, MimeType.PLAIN_TEXT);
  }
  return decisions.length;
}

function sweepDecidedRowsFromActionQueue_(actionSheet, historySheet, historyIndex) {
  var lastRow = actionSheet.getLastRow();
  if (lastRow <= 1) {
    return 0;
  }
  var values = actionSheet.getRange(2, 1, lastRow - 1, RADAR_HEADERS.length).getValues();
  var moved = 0;
  for (var i = values.length - 1; i >= 0; i--) {
    var normStatus = normalizeStatus_(values[i][STATUS_COL - 1]);
    if (isHistoryStatus_(normStatus)) {
      upsertRowIntoHistory_(historySheet, historyIndex, values[i]);
      actionSheet.deleteRow(i + 2);
      moved++;
    }
  }
  return moved;
}

/**
 * Installable onEdit trigger handler.
 * Moves any Action_Queue row marked APPLIED, REJECTED, or SKIP to All_Jobs_History
 * and immediately exports sheet_decisions.json to Google Drive.
 */
function handleRadarEdit(e) {
  if (!e || !e.range) {
    return;
  }
  var sheet = e.range.getSheet();
  if (!sheet || sheet.getName() !== ACTION_QUEUE_SHEET_NAME) {
    return;
  }

  var startCol = e.range.getColumn();
  var endCol = startCol + e.range.getNumColumns() - 1;
  if (STATUS_COL < startCol || STATUS_COL > endCol) {
    return;
  }

  var startRow = e.range.getRow();
  var numRows = e.range.getNumRows();
  if (startRow + numRows - 1 < 2) {
    return;
  }

  var historySheet = getOrCreateRadarSheet_(HISTORY_SHEET_NAME, false);
  var historyIndex = indexSheetByJobId_(historySheet);
  var movedAny = false;

  for (var offset = numRows - 1; offset >= 0; offset--) {
    var rowIndex = startRow + offset;
    if (rowIndex < 2 || rowIndex > sheet.getLastRow()) {
      continue;
    }
    var rowValues = sheet.getRange(rowIndex, 1, 1, RADAR_HEADERS.length).getValues()[0];
    var normStatus = normalizeStatus_(rowValues[STATUS_COL - 1]);
    if (normStatus === 'APPLIED' || normStatus === 'REJECTED' || normStatus === 'SKIP') {
      upsertRowIntoHistory_(historySheet, historyIndex, rowValues);
      sheet.deleteRow(rowIndex);
      movedAny = true;
    }
  }

  if (movedAny) {
    var syncFolder = findSyncFolder_();
    exportDecisionsToDrive_(syncFolder, historySheet);
  }
}

function syncDailyRadarFromDrive() {
  var syncFolder = findSyncFolder_();
  var file = findRadarFeedFile_(syncFolder);
  var rawText = file.getBlob().getDataAsString('UTF-8');
  var parsed = JSON.parse(rawText);
  var jobs = Array.isArray(parsed) ? parsed : (parsed.jobs || []);

  var actionSheet = getOrCreateRadarSheet_(ACTION_QUEUE_SHEET_NAME, true);
  var historySheet = getOrCreateRadarSheet_(HISTORY_SHEET_NAME, false);
  var historyIndex = indexSheetByJobId_(historySheet);

  var swept = sweepDecidedRowsFromActionQueue_(actionSheet, historySheet, historyIndex);
  var actionIndex = indexSheetByJobId_(actionSheet);

  var appendedAction = 0;
  var updatedAction = 0;
  var routedHistory = 0;

  for (var j = 0; j < jobs.length; j++) {
    var item = jobs[j];
    var dateFound = String(item.date_found || '').trim();
    var jobId = String(item.job_id || '').trim();
    if (!dateFound || !jobId) {
      continue;
    }

    var normStatus = normalizeStatus_(item.status);
    var resumeFile = String(item.readable_resume_file || '');
    var driveUrl = String(item.drive_resume_url || '');

    // Never re-surface jobs already in All_Jobs_History into Action_Queue.
    if (historyIndex[jobId]) {
      var histRow = historyIndex[jobId].rowIndex;
      if (resumeFile) {
        historySheet.getRange(histRow, RESUME_FILE_COL).setValue(resumeFile);
      }
      if (driveUrl) {
        historySheet.getRange(histRow, DRIVE_LINK_COL).setValue(driveUrl);
      }
      continue;
    }

    // Route APPLIED / REJECTED / SKIP (and INTERVIEW/ASSESSMENT/OFFER) directly to history.
    if (isHistoryStatus_(normStatus)) {
      if (actionIndex[jobId]) {
        actionSheet.deleteRow(actionIndex[jobId].rowIndex);
        actionIndex = indexSheetByJobId_(actionSheet);
      }
      upsertRowIntoHistory_(historySheet, historyIndex, buildRowFromFeedItem_(item, normStatus));
      routedHistory++;
      continue;
    }

    // Actionable PENDING job: carry forward untouched PENDING rows without duplicates.
    if (actionIndex[jobId]) {
      var targetRow = actionIndex[jobId].rowIndex;
      actionSheet.getRange(targetRow, RESUME_FILE_COL).setValue(resumeFile);
      actionSheet.getRange(targetRow, DRIVE_LINK_COL).setValue(driveUrl);
      updatedAction++;
    } else {
      actionSheet.appendRow(buildRowFromFeedItem_(item, 'PENDING'));
      actionIndex[jobId] = {
        rowIndex: actionSheet.getLastRow(),
        values: []
      };
      appendedAction++;
    }
  }

  var exportedDecisions = exportDecisionsToDrive_(syncFolder, historySheet);

  Logger.log(
    'Two-way Radar sync complete. Action appended: ' + appendedAction +
    ', Action updated: ' + updatedAction +
    ', Swept to history: ' + swept +
    ', Routed to history: ' + routedHistory +
    ', Decisions exported: ' + exportedDecisions
  );
  return {
    appendedAction: appendedAction,
    updatedAction: updatedAction,
    sweptToHistory: swept,
    routedToHistory: routedHistory,
    exportedDecisions: exportedDecisions
  };
}

function setupRadarTrigger() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var triggers = ScriptApp.getProjectTriggers();
  for (var i = 0; i < triggers.length; i++) {
    var fn = triggers[i].getHandlerFunction();
    if (fn === 'syncDailyRadarFromDrive' || fn === 'handleRadarEdit' || fn === 'onEdit') {
      ScriptApp.deleteTrigger(triggers[i]);
    }
  }

  ScriptApp.newTrigger('syncDailyRadarFromDrive')
    .timeBased()
    .everyDays(1)
    .atHour(8)
    .create();

  ScriptApp.newTrigger('handleRadarEdit')
    .forSpreadsheet(ss)
    .onEdit()
    .create();

  Logger.log('Installed daily 08:00 syncDailyRadarFromDrive trigger and installable handleRadarEdit onEdit trigger.');
}
