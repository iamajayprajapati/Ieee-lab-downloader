// ============================================================
// IEEE Lab-to-Drive Paper Downloader — Google Apps Script
// backend/Code.gs
// Deploy as: Web App > Execute as: Me > Access: Anyone
// ============================================================

// ── Configuration ──────────────────────────────────────────
var FOLDER_ID         = "YOUR_GOOGLE_DRIVE_FOLDER_ID";
var SECRET_PIN        = "YOUR_SECRET_PIN";
var STALE_TIMEOUT_MS  = 5 * 60 * 1000;   // 5 minutes
var MAX_QUEUE_DISPLAY = 15;

// ── Utility: CORS-friendly JSON response ───────────────────
function jsonResponse(data) {
  return ContentService
    .createTextOutput(JSON.stringify(data))
    .setMimeType(ContentService.MimeType.JSON);
}

// ── Utility: Get or create queue.json inside FOLDER_ID ─────
function getQueueFile() {
  var folder = DriveApp.getFolderById(FOLDER_ID);
  var files  = folder.getFilesByName("queue.json");
  if (files.hasNext()) {
    return files.next();
  }
  var newFile = folder.createFile("queue.json", "[]", MimeType.PLAIN_TEXT);
  return newFile;
}

function readQueue() {
  var file = getQueueFile();
  var raw  = file.getBlob().getDataAsString();
  try {
    return JSON.parse(raw);
  } catch (e) {
    return [];
  }
}

function writeQueue(queue) {
  var file = getQueueFile();
  file.setContent(JSON.stringify(queue));
}

// ── Utility: Generate a UUID-style job id ──────────────────
function generateId() {
  var chars = "abcdefghijklmnopqrstuvwxyz0123456789";
  var id = "";
  for (var i = 0; i < 16; i++) {
    id += chars[Math.floor(Math.random() * chars.length)];
  }
  return id;
}

// ── Utility: Collect PDF files from FOLDER_ID ──────────────
function getDriveFiles() {
  var folder = DriveApp.getFolderById(FOLDER_ID);
  var files  = folder.getFilesByType(MimeType.PDF);
  var list   = [];
  while (files.hasNext()) {
    var f = files.next();
    list.push({
      id:          f.getId(),
      name:        f.getName(),
      sizeKB:      Math.round(f.getSize() / 1024),
      viewUrl:     "https://drive.google.com/file/d/" + f.getId() + "/view",
      downloadUrl: "https://drive.google.com/uc?export=download&id=" + f.getId(),
      updatedAt:   f.getLastUpdated().toISOString()
    });
  }
  // Sort by newest first
  list.sort(function(a, b) {
    return new Date(b.updatedAt) - new Date(a.updatedAt);
  });
  return list;
}

// ── Authentication helper ──────────────────────────────────
function checkPin(params) {
  if (!params || params.pin !== SECRET_PIN) {
    return false;
  }
  return true;
}

// ── doGet ──────────────────────────────────────────────────
function doGet(e) {
  var params = e.parameter;

  if (!checkPin(params)) {
    return jsonResponse({ ok: false, error: "Unauthorized: Invalid PIN" });
  }

  var action = params.action || "list";

  // ── action=list ──────────────────────────────────────────
  if (action === "list") {
    var queue = readQueue();
    var now   = Date.now();

    // Reset stale "downloading" jobs back to "pending"
    queue = queue.map(function(job) {
      if (job.status === "downloading") {
        var updatedAt = new Date(job.updatedAt).getTime();
        if (now - updatedAt > STALE_TIMEOUT_MS) {
          job.status    = "pending";
          job.note      = "Reset from stale downloading state";
          job.updatedAt = new Date().toISOString();
        }
      }
      return job;
    });
    writeQueue(queue);

    // Return 15 most recent jobs
    var recent = queue.slice(-MAX_QUEUE_DISPLAY).reverse();
    var files  = getDriveFiles();

    return jsonResponse({ ok: true, queue: recent, files: files });
  }

  // ── action=next ──────────────────────────────────────────
  if (action === "next") {
    var queue = readQueue();
    var item  = null;

    for (var i = 0; i < queue.length; i++) {
      if (queue[i].status === "pending") {
        queue[i].status    = "downloading";
        queue[i].updatedAt = new Date().toISOString();
        item = queue[i];
        break;
      }
    }

    if (item) {
      writeQueue(queue);
    }

    return jsonResponse({ ok: true, item: item });
  }

  return jsonResponse({ ok: false, error: "Unknown action: " + action });
}

// ── doPost ─────────────────────────────────────────────────
function doPost(e) {
  var body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return jsonResponse({ ok: false, error: "Invalid JSON body" });
  }

  if (!body || body.pin !== SECRET_PIN) {
    return jsonResponse({ ok: false, error: "Unauthorized: Invalid PIN" });
  }

  var action = body.action;

  // ── action=enqueue ───────────────────────────────────────
  if (action === "enqueue") {
    var url = body.url;
    if (!url || typeof url !== "string" || url.trim() === "") {
      return jsonResponse({ ok: false, error: "Missing or empty url field" });
    }

    var queue = readQueue();
    var job   = {
      id:        generateId(),
      url:       url.trim(),
      status:    "pending",
      title:     "",
      filename:  "",
      note:      "",
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString()
    };
    queue.push(job);
    writeQueue(queue);

    return jsonResponse({ ok: true, job: job });
  }

  // ── action=upload ────────────────────────────────────────
  if (action === "upload") {
    var data = body.data;
    if (!data || !data.base64 || !data.filename || !data.jobId) {
      return jsonResponse({ ok: false, error: "Missing data.base64, data.filename, or data.jobId" });
    }

    var pdfBytes = Utilities.base64Decode(data.base64);
    var blob     = Utilities.newBlob(pdfBytes, MimeType.PDF, data.filename);
    var folder   = DriveApp.getFolderById(FOLDER_ID);
    var file     = folder.createFile(blob);
    var fileId   = file.getId();

    // Update job status to done
    var queue = readQueue();
    queue = queue.map(function(job) {
      if (job.id === data.jobId) {
        job.status    = "done";
        job.title     = data.title   || data.filename;
        job.filename  = data.filename;
        job.note      = "Uploaded to Drive: " + fileId;
        job.updatedAt = new Date().toISOString();
      }
      return job;
    });
    writeQueue(queue);

    return jsonResponse({ ok: true, fileId: fileId });
  }

  // ── action=fail ──────────────────────────────────────────
  if (action === "fail") {
    var data  = body.data;
    var queue = readQueue();
    queue = queue.map(function(job) {
      if (job.id === data.jobId) {
        job.status    = "error";
        job.note      = data.error || "Unknown error";
        job.updatedAt = new Date().toISOString();
      }
      return job;
    });
    writeQueue(queue);
    return jsonResponse({ ok: true });
  }

  // ── action=retry ─────────────────────────────────────────
  if (action === "retry") {
    var data  = body.data;
    var queue = readQueue();
    queue = queue.map(function(job) {
      if (job.id === data.id && job.status === "error") {
        job.status    = "pending";
        job.note      = "Queued for retry";
        job.updatedAt = new Date().toISOString();
      }
      return job;
    });
    writeQueue(queue);
    return jsonResponse({ ok: true });
  }

  return jsonResponse({ ok: false, error: "Unknown action: " + action });
}
