/**
 * Tarspay -> Google Sheets limit sync (deploy once, runs as you).
 *
 * Setup:
 * 1. Go to script.google.com -> New project. Paste this whole file.
 * 2. Change SYNC_TOKEN below to your own long random password.
 * 3. Deploy -> New deployment -> type: Web app
 *    Execute as: Me   |   Who has access: Anyone
 * 4. Copy the Web App URL and paste it (with the same token) into the
 *    dashboard's "Google Sheets sync" section, together with your
 *    client sheet links. Done - backend pushes live limits every 60s.
 *
 * What it does per sheet/tab that has an "Account Number" header:
 * - Ensures "Limit Remaining" and "% Used" columns exist right after
 *   "Used Limit" (inserts them if missing).
 * - For each live wallet number, finds matching rows and updates ONLY
 *   the Online row (or the latest matching row if none is Online).
 */

var SYNC_TOKEN = "CHANGE_ME_TO_A_LONG_RANDOM_PASSWORD";

function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);
    if (body.token !== SYNC_TOKEN) return json({ error: "wrong token" });

    var wallets = {};
    (body.wallets || []).forEach(function (w) {
      wallets[normalizeNumber(w.wallet_number)] = w;
    });

    var report = [];
    (body.spreadsheet_ids || []).forEach(function (id) {
      var ss = SpreadsheetApp.openById(id);
      var updated = 0, matched = 0, matchedWallets = [], matchedDetails = [];
      ss.getSheets().forEach(function (sheet) {
        var r = syncSheet(sheet, wallets);
        updated += r.updated; matched += r.matched;
        (r.wallets || []).forEach(function (n) {
          if (matchedWallets.indexOf(n) === -1) matchedWallets.push(n);
        });
        (r.details || []).forEach(function (d) { matchedDetails.push(d); });
      });
      report.push({ sheet: ss.getName(), matched: matched, updated_rows: updated, wallets: matchedWallets, details: matchedDetails });
    });
    return json({ ok: true, report: report });
  } catch (err) {
    return json({ error: String(err) });
  }
}

function syncSheet(sheet, wallets) {
  var lastRow = sheet.getLastRow(), lastCol = sheet.getLastColumn();
  if (lastRow < 2 || lastCol < 1) return { matched: 0, updated: 0 };
  var headers = sheet.getRange(1, 1, 1, lastCol).getValues()[0]
    .map(function (h) { return String(h).trim(); });

  var colAccount = headers.indexOf("Account Number");
  if (colAccount === -1) return { matched: 0, updated: 0 };
  var colStatus = headers.indexOf("Status");
  var colUsed = headers.indexOf("Total Limit");
  if (colUsed === -1) colUsed = headers.indexOf("Used Limit");

  // Ensure Limit Remaining + % Used right after Used Limit
  var colRemaining = headers.indexOf("Limit Remaining");
  var colPct = headers.indexOf("% Used");
  if (colRemaining === -1 || colPct === -1) {
    var at = (colUsed === -1 ? lastCol : colUsed + 1); // 1-based Used Limit column
    sheet.insertColumnsAfter(at, 2);
    sheet.getRange(1, at + 1).setValue("Limit Remaining");
    sheet.getRange(1, at + 2).setValue("% Used");
    return syncSheet(sheet, wallets); // re-read with new columns
  }

  var data = sheet.getRange(2, 1, lastRow - 1, lastCol).getValues();
  var rowsByNumber = {};
  data.forEach(function (row, i) {
    var num = normalizeNumber(row[colAccount]);
    if (num && wallets[num]) {
      (rowsByNumber[num] = rowsByNumber[num] || []).push(i);
    }
  });

  var matched = 0, updated = 0, matchedWallets = [], matchedDetails = [];
  Object.keys(rowsByNumber).forEach(function (num) {
    var idxs = rowsByNumber[num];
    // Zain's rule: ONLY Online status rows are updated. No Online row = skip.
    var chosen = -1;
    if (colStatus !== -1) {
      for (var k = idxs.length - 1; k >= 0; k--) {
        if (String(data[idxs[k]][colStatus]).trim().toLowerCase() === "online") {
          chosen = idxs[k]; break;
        }
      }
    }
    if (chosen === -1) return;
    matched++;
    matchedWallets.push(String(wallets[num].wallet_number));
    var w = wallets[num];
    // Real total limit comes from the sheet's "Total Limit" column,
    // NOT from Tarspay (its 2,000,000 is not the real card limit).
    var sheetTotalLimit = colUsed !== -1
      ? Number(String(data[chosen][colUsed]).replace(/[^0-9.]/g, "")) : 0;
    var limit = sheetTotalLimit > 0 ? sheetTotalLimit : (Number(w.monthly_limit) || 2000000);
    var received = Number(w.received_this_month) || 0;
    var remaining = limit - received;
    var pct = limit > 0 ? received / limit : 0;
    matchedDetails.push({ wallet_number: String(w.wallet_number), total_limit: limit });
    var sheetRow = chosen + 2;
    sheet.getRange(sheetRow, colRemaining + 1).setValue(remaining).setNumberFormat("#,##0");
    sheet.getRange(sheetRow, colPct + 1).setValue(pct).setNumberFormat("0.0%");
    updated++;
  });
  return { matched: matched, updated: updated, wallets: matchedWallets, details: matchedDetails };
}

function normalizeNumber(v) {
  var d = String(v == null ? "" : v).replace(/\D/g, "");
  if (d.indexOf("92") === 0 && d.length === 12) d = "0" + d.slice(2);
  // Zain's rule: 01 and 03 prefixes are the same number
  // (Tarspay shows 01..., sheet may show 03...). Match the rest in full.
  if (d.indexOf("01") === 0) d = "03" + d.slice(2);
  return d;
}

function json(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
