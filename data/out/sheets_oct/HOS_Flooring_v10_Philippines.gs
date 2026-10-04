/**
 * HOS Flooring v10 (Philippines) — 14-column layout, priority-scored
 *
 * Column map (unchanged from v4):
 *   A Tier   B Company   C Reviews   D City    E AreaCode  F ST
 *   G Owner  H Phone     I STATUS    J CallDate(IST)       K Notes
 *   L CallAt M Callback  N Website
 *
 * Changed from v8:
 *   • TZ_PRESETS — IST / WAT / PHT in one table. Point CALLER_TZ at the right
 *     one and run HOS Tools > Relabel call windows. This copy is preset to PHT
 *     for Manila; the Nigeria copy is the same file with TZ_PRESETS.WAT, so
 *     there is one script to maintain rather than three.
 *   • CALLER_TZ — set it once per sheet and HOS Tools > Relabel call windows
 *     rewrites column L into that caller's local clock. A dialler in Lagos
 *     reads "1:30 PM WAT", not "6:00 PM IST". The schedule does not move.
 *   • HOS Tools > Tonight's shift plan — what is left in each window, in the
 *     caller's own time, without them opening a filter.
 *   • Call Date still stamps IST on every sheet regardless of CALLER_TZ, so
 *     outcomes from different callers stay mergeable.
 *
 * Changed from v6/v7:
 *   • Knows about the "Landline - Parked" bench and styles it. Parked leads
 *     that still score P1/P2 are chipped, and anything a carrier check confirms
 *     as mobile turns green.
 *   • HOS Tools > Promote parked leads — select rows on the bench, one click
 *     puts them back in the dial list with a blank status.
 *   • FIXED: cullLeads deleted rows one API call at a time, which times out
 *     well before 3,000 rows. Now batched into contiguous runs.
 *
 * Changed in v6 — the lead list is now scored and ranked:
 *   • Column A carries P1 / P2 / P3 / Low instead of Tier A/B. The rows arrive
 *     sorted by Outreach Priority, so the top of the sheet is the next call.
 *   • Three data sheets ship with the file: Lead Scoring (every raw variable and
 *     component score, auditable), Market Table (geography score per state, set
 *     from HOS outcomes) and Scoring Rules (all thresholds in one place).
 *   • Dashboard gains APPOINTMENT RATE BY BUCKET — the test of whether the score
 *     earns its place. If P1 does not out-book P2, the model is not working.
 *   • HOS Tools > Rescore geography re-reads the Market Table and updates the
 *     geography component, Fit, Priority and bucket without touching anything
 *     else, so a market can be reweighted without a rebuild.
 *
 * Carried over from v4 — three additions, nothing removed:
 *   • ABR (Appointment Booking Rate) added to the dashboard: appointments
 *     divided by owners actually reached. Contact rate tells you how good the
 *     dialling is; ABR tells you how good the conversation is.
 *   • New "Appointments" sheet. Every Owner - Appointment Set row lands here
 *     automatically with Showed Up / Outcome / Job Value columns you fill in.
 *     Those three columns SURVIVE every refresh — the rebuild reads them back
 *     by phone number before it rewrites the block. Show-up and close rate
 *     feed back onto the dashboard.
 *   • HOS Tools > Cull off-target leads. Deletes cleaning/janitorial, handyman,
 *     concrete and landscaping rows in place, on the live sheet, after showing
 *     you the counts. A company name that also signals flooring installation is
 *     protected — "Concrete Floor Solutions" stays, "Bakers Carpet Cleaning" goes.
 */

// ─── Column map ────────────────────────────────────────────────────────
var COL = {
  TIER:1, COMPANY:2, REVIEWS:3, CITY:4, AREACODE:5, ST:6,
  OWNER:7, PHONE:8, STATUS:9, CALLDATE:10, NOTES:11,
  CALLAT:12, CALLBACK:13, WEBSITE:14
};
var LAST_COL = COL.WEBSITE;

var TZ = 'Asia/Kolkata';
var STAMP_FORMAT = 'd mmm  h:mm am/pm';

// ─── HOS Brand v4 ──────────────────────────────────────────────────────
var BRAND = {
  K:'#111111', W:'#F3F1EC', G2:'#2A2A2A', SL:'#727272',
  HAIR:'#EFEDE7', GREY:'#E7E5DF',
  BZ:'#8B6B3E', BZ_SOFT:'#F6ECD8', BZ_TINT:'#FDFAF5',
  STEEL:'#355C7D', SAGE:'#5A9B6B', SAGE_SOFT:'#E6EFE9',
  RED:'#C0514A', NOFIT:'#EFE7DC'
};

var FONT = {
  HEAD:'Cormorant Garamond', DISP:'Space Grotesk',
  BODY:'DM Sans', MONO:'DM Mono'
};

var ALN  = 'Active Leads';
var DASH = 'Dashboard';
var CB   = 'Callbacks';
var APPT = 'Appointments';

// status -> [row tint, chip bg, chip text]
var STATUS_STYLE = {
  'Owner - Appointment Set': ['#EAF2EC','#D4E7DA','#3E7E54'],
  'Warm Lead Callback':      ['#F6ECD8','#EEDFC0','#8B6B3E'],
  'Owner - Not Interested':  ['#F0E2E2','#E5CDCD','#9B4A4A'],
  'Gatekeeper Block':        ['#EFE7DF','#E3D5C7','#8A5A3E'],
  'No Answer':               ['#F1EFEA','#E6E3DB','#727272'],
  'Owner not reachable':     ['#F1EFEA','#E6E3DB','#727272'],
  'Wrong Number':            ['#EAE7E0','#DBD7CE','#8A8A8A'],
  'Outside TA':              ['#EAE7E0','#DBD7CE','#8A8A8A']
};
var STATUS_LIST = Object.keys(STATUS_STYLE);

var NOTE_TEMPLATES = [
  'Hung up - clocked it as a cold call',
  'Hung up - once he heard advertising / marketing',
  'Hung up - booked out, no capacity',
  'No longer trading - retired or closed',
  'Heard the full pitch - not interested',
  'Already working with another agency'
];

// priority bucket -> [chip bg, chip text]. Column A is a bucket now, not a tier.
var BUCKET_STYLE = {
  'P1':  ['#8B6B3E', '#F3F1EC'],
  'P2':  ['#C6A86F', '#2A2A2A'],
  'P3':  ['#E3D5C7', '#6B5A44'],
  'Low': ['#EFEDE7', '#9A9A9A']
};

var PARKED  = 'Landline - Parked';
var SCORING = 'Lead Scoring';
var MARKET  = 'Market Table';
var RULES   = 'Scoring Rules';

var CALLBACK_STATUSES = ['Warm Lead Callback', 'Owner - Appointment Set'];
var APPT_STATUS = 'Owner - Appointment Set';

var SHOWED_LIST  = ['Showed', 'No show', 'Rescheduled', 'Cancelled'];
var OUTCOME_LIST = ['Closed - won', 'Closed - lost', 'Follow-up booked', 'Ghosted'];

var LEGACY_STATUS = {
  'Owner - Callback': 'Warm Lead Callback',
  'Owner - Send Info': 'Owner - Not Interested',
  'Gatekeeper - Callback': 'Gatekeeper Block',
  'Voicemail Left': 'No Answer'
};

// ─── Cull rules (HOS Tools > Cull off-target leads) ────────────────────
var CULL_RULES = [
  ['Cleaning / janitorial', /janitor|cleaning|\bcleaners?\b|\bclean\b|\bmaids?\b|custodial|housekeep|pressure wash|power wash|washing/i],
  ['Handyman',              /handyman|handy ?man|handymen|handiwork|\bhandy\b/i],
  ['Concrete',              /concrete/i],
  ['Landscaping',           /landscap|\blawn\b|\btree (service|care|removal)|arborist|\bmowing\b|\bsod\b|irrigation/i]
];
// a name that installs or finishes floors is kept...
var CULL_PROTECT = /floor|hardwood|\btile|vinyl|\blvp\b|\blvt\b|laminate|refinish|\bcarpet/i;
// ...unless it is plainly a cleaning service
var CULL_CLEANING = /(carpet|floor|tile|grout|upholster|steam|duct|window|rug|air ?duct)\w*\s*(and|&|\+|,)?\s*\w*\s*(clean|care\b.*janitor|wash)|clean\w*\s*(and|&)?\s*\w*\s*(carpet|rug|upholster|duct)|floor\s*(care|maintenance)|janitor/i;

function cullLabel(name) {
  name = name || '';
  for (var i = 0; i < CULL_RULES.length; i++) {
    if (CULL_RULES[i][1].test(name)) {
      if (CULL_PROTECT.test(name) && !CULL_CLEANING.test(name)) return '';
      return CULL_RULES[i][0];
    }
  }
  return '';
}

// ═══════════════════════════════════════════════════════════════════════
function onOpen() {
  SpreadsheetApp.getUi().createMenu('HOS Tools')
    .addItem('① Set up dashboard system', 'setupHOS')
    .addItem('Refresh callbacks + dashboard', 'refreshDerived')
    .addSeparator()
    .addItem('Next uncalled lead', 'jumpToNextLead')
    .addSeparator()
    .addItem('Rescore geography', 'rescoreGeography')
    .addItem('Cull off-target leads', 'cullLeads')
    .addSeparator()
    .addItem("Tonight's shift plan", 'showShiftPlan')
    .addItem('Relabel call windows', 'relabelCallWindows')
    .addSeparator()
    .addItem('Promote parked leads', 'promoteParked')
    .addToUi();
}

function setupHOS() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var al = ss.getSheetByName(ALN);
  if (!al) { SpreadsheetApp.getUi().alert('No "Active Leads" sheet.'); return; }

  if (ss.getSpreadsheetTimeZone() !== TZ) ss.setSpreadsheetTimeZone(TZ);

  trimEmptyRows(al);
  var n = al.getLastRow() - 1;
  if (n < 1) { SpreadsheetApp.getUi().alert('Empty Active Leads.'); return; }

  var t0 = new Date();
  ss.toast('1/8 migrating old statuses', 'HOS', -1);
  migrateLegacyStatuses(al, n);

  ss.toast('2/8 headers', 'HOS', -1);
  styleActiveLeadsHeaders(al);

  ss.toast('3/8 fonts', 'HOS', -1);
  applyRowFonts(al, n);

  ss.toast('4/8 dropdowns', 'HOS', -1);
  applyDataValidations(al, n);

  ss.toast('5/8 colour rules', 'HOS', -1);
  applyConditionalFormatting(al, n);

  ss.toast('6/8 dashboard + callbacks', 'HOS', -1);
  buildDashboard(ss);
  styleCallbacks(ss);

  ss.toast('7/8 appointments', 'HOS', -1);
  styleAppointments(ss);

  ss.toast('8/8 scoring sheets', 'HOS', -1);
  styleScoringSheets(ss);
  styleParked(ss);

  refreshDerived();

  var secs = Math.round((new Date() - t0) / 1000);
  ss.toast('HOS Flooring v10 live · ' + n + ' leads · ' + secs + 's', 'HOS', 8);
}

function trimEmptyRows(sh) {
  var last = sh.getLastRow();
  if (sh.getMaxRows() > last && last > 0) {
    sh.deleteRows(last + 1, sh.getMaxRows() - last);
  }
  if (sh.getMaxColumns() > LAST_COL) {
    sh.deleteColumns(LAST_COL + 1, sh.getMaxColumns() - LAST_COL);
  }
}

function styleActiveLeadsHeaders(sh) {
  sh.getRange(1, 1, 1, LAST_COL)
    .setBackground(BRAND.K).setFontColor(BRAND.W)
    .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10)
    .setHorizontalAlignment('left').setVerticalAlignment('middle');
  sh.setRowHeight(1, 32);
  sh.setFrozenRows(1);
  sh.setFrozenColumns(2);
  sh.setHiddenGridlines(true);
  sh.setTabColor(BRAND.K);
}

function applyDataValidations(sh, n) {
  sh.getRange(2, COL.STATUS, n, 1).setDataValidation(
    SpreadsheetApp.newDataValidation()
      .requireValueInList(STATUS_LIST, true)
      .setAllowInvalid(false)
      .setHelpText('One of the eight call outcomes.')
      .build());

  sh.getRange(2, COL.NOTES, n, 1).setDataValidation(
    SpreadsheetApp.newDataValidation()
      .requireValueInList(NOTE_TEMPLATES, true)
      .setAllowInvalid(true)
      .setHelpText('Pick a template or type your own.')
      .build());

  sh.getRange(2, COL.CALLDATE, n, 1).setNumberFormat(STAMP_FORMAT);
  sh.getRange(2, COL.CALLBACK, n, 1).setNumberFormat('d mmm yyyy');
}

function applyRowFonts(sh, n) {
  sh.getRange(2, 1, n, LAST_COL)
    .setFontFamily(FONT.BODY).setFontColor(BRAND.G2).setFontSize(10)
    .setVerticalAlignment('middle');

  [COL.TIER, COL.REVIEWS, COL.AREACODE, COL.ST, COL.CALLAT].forEach(function(c){
    sh.getRange(2, c, n, 1).setFontFamily(FONT.MONO).setHorizontalAlignment('center');
  });
  sh.getRange(2, COL.PHONE, n, 1).setFontFamily(FONT.MONO);
  sh.getRange(2, COL.CALLDATE, n, 1).setFontFamily(FONT.MONO);
  sh.getRange(2, COL.CALLBACK, n, 1).setFontFamily(FONT.MONO);
  sh.getRange(2, COL.TIER, n, 1).setFontWeight('bold');
}

// ═══════════════════════════════════════════════════════════════════════
function applyConditionalFormatting(sh, n) {
  sh.clearConditionalFormatRules();
  var rules = [];

  function rule(rng, formula, bg, fc, bold) {
    var b = SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied(formula).setRanges([rng]);
    if (bg) b.setBackground(bg);
    if (fc) b.setFontColor(fc);
    if (bold) b.setBold(true);
    rules.push(b.build());
  }

  var rowRange     = sh.getRange(2, 1, n, LAST_COL);
  var tierCell     = sh.getRange(2, COL.TIER, n, 1);
  var reviewsCell  = sh.getRange(2, COL.REVIEWS, n, 1);
  var statusCell   = sh.getRange(2, COL.STATUS, n, 1);
  var callbackCell = sh.getRange(2, COL.CALLBACK, n, 1);

  Object.keys(STATUS_STYLE).forEach(function(st) {
    rule(rowRange, '=$I2="' + st + '"', STATUS_STYLE[st][0]);
  });

  rule(rowRange, '=AND($A2="P1",$I2="")', BRAND.BZ_TINT);

  Object.keys(BUCKET_STYLE).forEach(function(b) {
    rule(tierCell, '=$A2="' + b + '"', BUCKET_STYLE[b][0], BUCKET_STYLE[b][1], true);
  });

  rule(reviewsCell, '=AND(ISNUMBER($C2),$C2>=15,$C2<=50)', null, BRAND.SAGE, true);
  rule(reviewsCell, '=AND(ISNUMBER($C2),$C2>=51,$C2<=150)', null, BRAND.BZ);
  rule(reviewsCell, '=AND(ISNUMBER($C2),$C2>150)', null, BRAND.RED);

  Object.keys(STATUS_STYLE).forEach(function(st) {
    rule(statusCell, '=$I2="' + st + '"', STATUS_STYLE[st][1], STATUS_STYLE[st][2], true);
  });

  rule(callbackCell, '=AND($M2<>"",$M2<TODAY())', BRAND.NOFIT, BRAND.RED, true);
  rule(callbackCell, '=$M2=TODAY()', BRAND.BZ_SOFT, BRAND.BZ, true);

  sh.setConditionalFormatRules(rules);
}

// ═══════════════════════════════════════════════════════════════════════
function buildDashboard(ss) {
  var d = ss.getSheetByName(DASH);
  if (!d) d = ss.insertSheet(DASH, 0);
  d.clear();
  d.clearConditionalFormatRules();

  var al = ss.getSheetByName(ALN);
  var lastRow = al.getLastRow();
  var R = function(c) { return "'" + ALN + "'!$" + c + "$2:$" + c + "$" + lastRow; };
  var A = function(c) { return "'" + APPT + "'!$" + c + "$6:$" + c + "$1000"; };

  d.getRange("A1").setValue("HOS · Flooring")
    .setFontFamily(FONT.HEAD).setFontSize(36).setFontColor(BRAND.K);
  d.getRange("A2").setValue(ss.getName() + " · dial scoreboard · all timestamps IST")
    .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.SL).setFontStyle('italic');
  d.getRange("A3:K3").setBackground(BRAND.BZ).setFontSize(1);
  d.setRowHeight(3, 2);

  // ─── BLOCK 1 · the only five numbers that matter ──────────────────
  // ABR = appointments / owners reached. Contact rate grades the dialling,
  // ABR grades the conversation. They move independently.
  var kpi = [
    ['CALLED',       "=COUNTA(" + R("I") + ")", '0'],
    ['OWNERS',       "=COUNTIF(" + R("I") + ',"Owner - *")', '0'],
    ['APPOINTMENTS', "=COUNTIF(" + R("I") + ',"Owner - Appointment Set")', '0'],
    ['CONTACT RATE', "=IFERROR(COUNTIF(" + R("I") + ',"Owner - *")/COUNTA(' + R("I") + "),0)", '0%'],
    ['ABR',          "=IFERROR(COUNTIF(" + R("I") + ',"Owner - Appointment Set")/COUNTIF(' + R("I") + ',"Owner - *"),0)', '0.0%']
  ];
  for (var i = 0; i < kpi.length; i++) {
    var c = i * 2 + 1;
    d.getRange(5, c).setValue(kpi[i][0])
      .setFontFamily(FONT.MONO).setFontSize(9).setFontColor(BRAND.W)
      .setBackground(BRAND.K).setFontWeight('bold').setVerticalAlignment('middle');
    d.getRange(6, c).setFormula(kpi[i][1]).setNumberFormat(kpi[i][2])
      .setFontFamily(FONT.DISP).setFontSize(34).setFontColor(BRAND.K)
      .setVerticalAlignment('middle');
  }
  // ABR is the one number worth staring at — give it the bronze
  d.getRange(6, 9).setFontColor(BRAND.BZ);
  d.getRange("I7").setValue("appointments per owner reached")
    .setFontFamily(FONT.BODY).setFontSize(8).setFontColor(BRAND.SL).setFontStyle('italic');
  d.setRowHeight(5, 22);
  d.setRowHeight(6, 62);

  // ─── BLOCK 2 · today ──────────────────────────────────────────────
  var LD = _localDayBounds();
  d.getRange("A8").setValue("TODAY  (" + CALLER_TZ.label + ")")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.SAGE).setFontWeight('bold');
  // bounded by the CALLER's midnight, not India's -- see _localDayBounds
  var DAY = R("J") + ',">="&' + LD.lo + ',' + R("J") + ',"<"&' + LD.hi;
  var today = [
    ['Calls',        "=COUNTIFS(" + DAY + ")", '0'],
    ['Owners',       "=COUNTIFS(" + DAY + "," + R("I") + ',"Owner - *")', '0'],
    ['Appointments', "=COUNTIFS(" + DAY + "," + R("I") + ',"Owner - Appointment Set")', '0'],
    ['Contact rate', "=IFERROR(COUNTIFS(" + DAY + "," + R("I") + ',"Owner - *")/COUNTIFS(' + DAY + "),0)", '0%'],
    ['ABR',          "=IFERROR(COUNTIFS(" + DAY + "," + R("I") + ',"Owner - Appointment Set")/COUNTIFS(' + DAY + "," + R("I") + ',"Owner - *"),0)', '0.0%']
  ];
  for (var i = 0; i < today.length; i++) {
    var c = i * 2 + 1;
    d.getRange(9, c).setValue(today[i][0])
      .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.SL);
    d.getRange(10, c).setFormula(today[i][1]).setNumberFormat(today[i][2])
      .setFontFamily(FONT.DISP).setFontSize(22).setFontColor(BRAND.K);
  }

  d.getRange("A12:K12").setBackground(BRAND.HAIR).setFontSize(1);
  d.setRowHeight(12, 1);

  // ─── BLOCK 3 · outcomes ───────────────────────────────────────────
  d.getRange("A14").setValue("OUTCOMES")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.BZ).setFontWeight('bold');
  d.getRange("A15:C15").setValues([['Bucket','Count','% called']])
    .setFontFamily(FONT.MONO).setFontSize(9).setFontColor(BRAND.SL).setFontWeight('bold');

  var buckets = [
    ['Reached owner', "=COUNTIF(" + R("I") + ',"Owner - *")', BRAND.SAGE],
    ['Warm callback', "=COUNTIF(" + R("I") + ',"Warm Lead Callback")', BRAND.BZ],
    ['Gatekeeper',    "=COUNTIF(" + R("I") + ',"Gatekeeper Block")', BRAND.BZ],
    ['No contact',    "=COUNTIF(" + R("I") + ',"No Answer")+COUNTIF(' + R("I") + ',"Owner not reachable")', BRAND.SL],
    ['Dead',          "=COUNTIF(" + R("I") + ',"Wrong Number")+COUNTIF(' + R("I") + ',"Outside TA")', BRAND.RED]
  ];
  for (var i = 0; i < buckets.length; i++) {
    var rw = 16 + i;
    d.getRange(rw, 1).setValue(buckets[i][0])
      .setFontFamily(FONT.BODY).setFontSize(11).setFontColor(buckets[i][2]).setFontWeight('bold');
    d.getRange(rw, 2).setFormula(buckets[i][1])
      .setFontFamily(FONT.DISP).setFontSize(14).setFontColor(BRAND.K);
    d.getRange(rw, 3).setFormula("=IFERROR(B" + rw + "/COUNTA(" + R("I") + "),0)")
      .setNumberFormat('0%').setFontFamily(FONT.BODY).setFontSize(11).setFontColor(BRAND.SL);
  }

  // ─── BLOCK 4 · what needs action ──────────────────────────────────
  d.getRange("E14").setValue("NEEDS ACTION")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.BZ).setFontWeight('bold');
  var act = [
    ['Callbacks due today', "=COUNTIF(" + R("M") + "," + LD.date + ")"],
    ['Callbacks overdue',   "=COUNTIFS(" + R("M") + ',"<"&' + LD.date + ',' + R("M") + ',">0")'],
    ['Appointments booked', "=COUNTIF(" + R("I") + ',"Owner - Appointment Set")']
  ];
  for (var i = 0; i < act.length; i++) {
    var rw = 16 + i;
    d.getRange(rw, 5).setValue(act[i][0]).setFontFamily(FONT.BODY).setFontSize(11).setFontColor(BRAND.G2);
    d.getRange(rw, 7).setFormula(act[i][1]).setNumberFormat('0')
      .setFontFamily(FONT.DISP).setFontSize(14).setFontColor(BRAND.K);
  }

  // ─── BLOCK 4b · what happens after the appointment ────────────────
  d.getRange("I14").setValue("AFTER THE APPOINTMENT")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.BZ).setFontWeight('bold');
  var after = [
    ['Showed up',  '=COUNTIF(' + A("G") + ',"Showed")', '0'],
    ['Show rate',  '=IFERROR(COUNTIF(' + A("G") + ',"Showed")/COUNTA(' + A("B") + '),0)', '0%'],
    ['Closed won', '=COUNTIF(' + A("H") + ',"Closed - won")', '0'],
    ['Close rate', '=IFERROR(COUNTIF(' + A("H") + ',"Closed - won")/COUNTIF(' + A("G") + ',"Showed"),0)', '0%'],
    ['Revenue',    '=SUMIF(' + A("H") + ',"Closed - won",' + A("I") + ')', '$#,##0']
  ];
  for (var i = 0; i < after.length; i++) {
    var rw = 16 + i;
    d.getRange(rw, 9).setValue(after[i][0]).setFontFamily(FONT.BODY).setFontSize(11).setFontColor(BRAND.G2);
    d.getRange(rw, 10).setFormula(after[i][1]).setNumberFormat(after[i][2])
      .setFontFamily(FONT.DISP).setFontSize(14).setFontColor(BRAND.K);
  }
  d.getRange("J20").setFontColor(BRAND.SAGE).setFontWeight('bold');

  // ─── BLOCK 4c · does the score actually rank? (playbook 10 + 17) ──
  // If P1 does not out-book P2, the model is not earning its place. This is the
  // one view that can kill the scoring model, which is why it sits on the front page.
  d.getRange("E21").setValue("APPOINTMENT RATE BY BUCKET")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.BZ).setFontWeight('bold');
  var bh = ['Bucket', 'Dialled', 'Owners', 'Appts', 'Contact', 'Appt/100'];
  d.getRange(22, 5, 1, bh.length).setValues([bh])
    .setFontFamily(FONT.MONO).setFontSize(9).setFontColor(BRAND.SL).setFontWeight('bold');
  var BK = ['P1', 'P2', 'P3', 'Low'];
  for (var i = 0; i < BK.length; i++) {
    var rw = 23 + i, b = BK[i];
    d.getRange(rw, 5).setValue(b)
      .setFontFamily(FONT.MONO).setFontWeight('bold')
      .setBackground(BUCKET_STYLE[b][0]).setFontColor(BUCKET_STYLE[b][1])
      .setHorizontalAlignment('center');
    d.getRange(rw, 6).setFormula('=COUNTIFS(' + R("A") + ',"' + b + '",' + R("I") + ',"<>")');
    d.getRange(rw, 7).setFormula('=COUNTIFS(' + R("A") + ',"' + b + '",' + R("I") + ',"Owner - *")');
    d.getRange(rw, 8).setFormula('=COUNTIFS(' + R("A") + ',"' + b + '",' + R("I") + ',"Owner - Appointment Set")');
    d.getRange(rw, 9).setFormula('=IFERROR(G' + rw + '/F' + rw + ',0)').setNumberFormat('0.0%');
    d.getRange(rw, 10).setFormula('=IFERROR(H' + rw + '/F' + rw + '*100,0)').setNumberFormat('0.00');
    d.getRange(rw, 6, 1, 3).setFontFamily(FONT.DISP).setFontSize(11).setFontColor(BRAND.K);
    d.getRange(rw, 9, 1, 2).setFontFamily(FONT.DISP).setFontSize(11).setFontColor(BRAND.K);
  }
  d.getRange("E28").setValue(
      "Held-out testing so far: the bucket ranks CONTACT rate reliably. It does not yet "
      + "rank APPOINTMENT rate to significance — 61 appointments is under the playbook's "
      + "500-conversation bar. Watch Appt/100 climb monotonically P1>P2>P3>Low before trusting it.")
    .setFontFamily(FONT.BODY).setFontSize(9).setFontColor(BRAND.SL).setFontStyle('italic');
  d.getRange("E28:K28").merge();
  d.setRowHeight(28, 30);

  d.getRange("A30:K30").setBackground(BRAND.HAIR).setFontSize(1);
  d.setRowHeight(30, 1);

  // ─── BLOCK 5 · progress through the list ──────────────────────────
  d.getRange("A32").setValue("LIST PROGRESS")
    .setFontFamily(FONT.MONO).setFontSize(10).setFontColor(BRAND.BZ).setFontWeight('bold');
  d.getRange("A33").setValue("Worked").setFontFamily(FONT.BODY).setFontSize(11).setFontColor(BRAND.G2);
  d.getRange("B33").setFormula("=COUNTA(" + R("I") + ")&\" / \"&COUNTA(" + R("B") + ")")
    .setFontFamily(FONT.DISP).setFontSize(20).setFontColor(BRAND.K);
  d.getRange("A34").setValue("Remaining").setFontFamily(FONT.BODY).setFontSize(11).setFontColor(BRAND.G2);
  d.getRange("B34").setFormula("=COUNTA(" + R("B") + ")-COUNTA(" + R("I") + ")")
    .setFontFamily(FONT.DISP).setFontSize(20).setFontColor(BRAND.BZ);

  d.getRange("A36").setValue(
    "Call Date is stamped in IST for every caller so one Zoom Phone lookup works "
    + "across the team. The TODAY block above counts " + CALLER_TZ.label + " days, so it "
    + "matches the caller's own shift rather than India's calendar. Export note · select Active Leads, "
    + "File > Download > .xlsx, and hand that file over for pattern analysis. Call Date "
    + "carries a time, so outcome by hour, by state and by call window can all be "
    + "recovered from the raw rows.")
    .setFontFamily(FONT.BODY).setFontSize(9).setFontColor(BRAND.SL).setFontStyle('italic');
  d.getRange("A36:K36").merge();
  d.setRowHeight(36, 30);

  var widths = [20, 14, 12, 4, 22, 6, 12, 4, 20, 10, 6];
  for (var i = 0; i < widths.length; i++) d.setColumnWidth(i + 1, widths[i] * 8);
  d.setHiddenGridlines(true);
  d.setTabColor(BRAND.BZ);
}

// ═══════════════════════════════════════════════════════════════════════
function styleCallbacks(ss) {
  var sh = ss.getSheetByName(CB);
  if (!sh) sh = ss.insertSheet(CB);

  sh.getRange("A1").setValue("Scheduled Callbacks")
    .setFontFamily(FONT.HEAD).setFontSize(28).setFontColor(BRAND.K);
  sh.getRange("A2").setValue("Auto-refreshes when you edit Active Leads. Soonest first.")
    .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.SL).setFontStyle('italic');

  var headers = ['Tier','Company','Owner','Phone','Callback Date','Status','Notes','Last Call Date','Lead Row'];
  sh.getRange(4, 1, 1, headers.length).setValues([headers])
    .setBackground(BRAND.K).setFontColor(BRAND.W)
    .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10)
    .setHorizontalAlignment('left');
  sh.setRowHeight(4, 28);
  sh.setFrozenRows(4);
  sh.setHiddenGridlines(true);
  sh.setTabColor(BRAND.SL);

  var widths = [5, 30, 18, 14, 13, 22, 32, 13, 9];
  for (var i = 0; i < widths.length; i++) sh.setColumnWidth(i + 1, widths[i] * 8);

  sh.clearConditionalFormatRules();
  var dateRange = sh.getRange(5, 5, Math.max(sh.getMaxRows() - 4, 1), 1);
  sh.setConditionalFormatRules([
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=AND($E5<>"",$E5<TODAY())')
      .setBackground(BRAND.NOFIT).setFontColor(BRAND.RED).setBold(true)
      .setRanges([dateRange]).build(),
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=AND($E5<>"",$E5=TODAY())')
      .setBackground(BRAND.BZ_SOFT).setFontColor(BRAND.BZ).setBold(true)
      .setRanges([dateRange]).build()
  ]);
}

// ═══════════════════════════════════════════════════════════════════════
// Appointments — booked, showed, closed
// ═══════════════════════════════════════════════════════════════════════
var APPT_HEADERS = ['Company','Owner','Phone','ST','Booked On','Appt Date',
                    'Showed Up','Outcome','Job Value','Debrief','Lead Row'];
var APPT_FIRST = 6;          // data starts here; 1-4 is the title block, 5 is the header
var APPT_COLS  = APPT_HEADERS.length;

function styleAppointments(ss) {
  var sh = ss.getSheetByName(APPT);
  if (!sh) sh = ss.insertSheet(APPT);

  sh.getRange("A1").setValue("Appointments")
    .setFontFamily(FONT.HEAD).setFontSize(28).setFontColor(BRAND.K);
  sh.getRange("A2").setValue(
    "Every Owner - Appointment Set row lands here automatically. Fill in Showed Up, "
    + "Outcome and Job Value — those three columns survive every refresh.")
    .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.SL).setFontStyle('italic');
  sh.getRange("A2:K2").merge();

  sh.getRange(5, 1, 1, APPT_COLS).setValues([APPT_HEADERS])
    .setBackground(BRAND.K).setFontColor(BRAND.W)
    .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10)
    .setHorizontalAlignment('left').setVerticalAlignment('middle');
  sh.setRowHeight(5, 28);
  sh.setFrozenRows(5);
  sh.setHiddenGridlines(true);
  sh.setTabColor(BRAND.SAGE);

  var widths = [30, 18, 14, 5, 13, 13, 13, 17, 11, 34, 9];
  for (var i = 0; i < widths.length; i++) sh.setColumnWidth(i + 1, widths[i] * 8);

  var rows = Math.max(sh.getMaxRows() - APPT_FIRST + 1, 1);

  sh.getRange(APPT_FIRST, 7, rows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(SHOWED_LIST, true)
      .setAllowInvalid(false).setHelpText('Did they turn up to the call?').build());

  sh.getRange(APPT_FIRST, 8, rows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(OUTCOME_LIST, true)
      .setAllowInvalid(false).setHelpText('Only meaningful once they showed.').build());

  sh.getRange(APPT_FIRST, 9, rows, 1).setNumberFormat('$#,##0');

  sh.clearConditionalFormatRules();
  var all    = sh.getRange(APPT_FIRST, 1, rows, APPT_COLS);
  var showed = sh.getRange(APPT_FIRST, 7, rows, 1);
  var outc   = sh.getRange(APPT_FIRST, 8, rows, 1);

  function cf(rng, f, bg, fc, bold) {
    var b = SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied(f).setRanges([rng]);
    if (bg) b.setBackground(bg);
    if (fc) b.setFontColor(fc);
    if (bold) b.setBold(true);
    return b.build();
  }

  sh.setConditionalFormatRules([
    // row tint by final outcome, then by attendance
    cf(all, '=$H6="Closed - won"',  BRAND.SAGE_SOFT),
    cf(all, '=$H6="Closed - lost"', '#F0E2E2'),
    cf(all, '=$G6="No show"',       '#EAE7E0'),
    // an appointment sitting with no attendance logged is the thing to chase
    cf(all, '=AND($F6<>"",$F6<TODAY(),$G6="")', BRAND.BZ_TINT),
    // chips
    cf(showed, '=$G6="Showed"',      '#D4E7DA', '#3E7E54', true),
    cf(showed, '=$G6="No show"',     '#DBD7CE', '#8A8A8A', true),
    cf(showed, '=$G6="Rescheduled"', BRAND.BZ_SOFT, BRAND.BZ, true),
    cf(showed, '=$G6="Cancelled"',   '#E5CDCD', '#9B4A4A', true),
    cf(outc,   '=$H6="Closed - won"', '#D4E7DA', '#3E7E54', true),
    cf(outc,   '=$H6="Closed - lost"','#E5CDCD', '#9B4A4A', true),
    cf(outc,   '=$H6="Follow-up booked"', BRAND.BZ_SOFT, BRAND.BZ, true),
    cf(outc,   '=$H6="Ghosted"',     '#DBD7CE', '#8A8A8A', true)
  ]);
}

/**
 * Rebuild the Appointments block from Active Leads without losing what was
 * typed into it. Showed Up / Outcome / Job Value / Debrief are read back by
 * phone number first, then re-attached to the freshly built rows.
 */
function refreshAppointments(ss, leadData) {
  var sh = ss.getSheetByName(APPT);
  if (!sh) return;

  // 1 · remember what has been typed in, keyed on phone
  var memo = {};
  var maxRow = sh.getMaxRows();
  if (maxRow >= APPT_FIRST) {
    var old = sh.getRange(APPT_FIRST, 1, maxRow - APPT_FIRST + 1, APPT_COLS).getValues();
    for (var i = 0; i < old.length; i++) {
      var key = String(old[i][2] || '').replace(/\D/g, '');   // phone, digits only
      if (!key) continue;
      if (old[i][6] || old[i][7] || old[i][8] || old[i][9]) {
        memo[key] = [old[i][6], old[i][7], old[i][8], old[i][9]];
      }
    }
  }

  // 2 · rebuild from Active Leads
  var rows = [];
  for (var j = 0; j < leadData.length; j++) {
    var r = leadData[j];
    if (r[COL.STATUS - 1] !== APPT_STATUS) continue;
    var phone = r[COL.PHONE - 1];
    var k = String(phone || '').replace(/\D/g, '');
    var kept = memo[k] || ['', '', '', ''];
    rows.push([
      r[COL.COMPANY - 1], r[COL.OWNER - 1], phone, r[COL.ST - 1],
      r[COL.CALLDATE - 1], r[COL.CALLBACK - 1],
      kept[0], kept[1], kept[2], kept[3], j + 2
    ]);
  }

  // soonest appointment first, undated last
  rows.sort(function(a, b) {
    var da = a[5] ? new Date(a[5]).getTime() : Infinity;
    var db = b[5] ? new Date(b[5]).getTime() : Infinity;
    return da - db;
  });

  // 3 · write
  if (maxRow >= APPT_FIRST) {
    sh.getRange(APPT_FIRST, 1, maxRow - APPT_FIRST + 1, APPT_COLS)
      .clearContent().setBackground('#FFFFFF');
  }
  if (!rows.length) return;

  if (sh.getMaxRows() < APPT_FIRST + rows.length) {
    sh.insertRowsAfter(sh.getMaxRows(), APPT_FIRST + rows.length - sh.getMaxRows());
  }

  var block = sh.getRange(APPT_FIRST, 1, rows.length, APPT_COLS);
  block.setValues(rows)
    .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.G2)
    .setVerticalAlignment('middle');

  block.setBackgrounds(rows.map(function(_, r) {
    var c = r % 2 === 0 ? '#FFFFFF' : '#FAF9F6';
    return [c, c, c, c, c, c, c, c, c, c, c];
  }));

  sh.getRange(APPT_FIRST, 3, rows.length, 2).setFontFamily(FONT.MONO);
  sh.getRange(APPT_FIRST, 4, rows.length, 1).setHorizontalAlignment('center');
  sh.getRange(APPT_FIRST, 5, rows.length, 1).setFontFamily(FONT.MONO).setNumberFormat(STAMP_FORMAT);
  sh.getRange(APPT_FIRST, 6, rows.length, 1).setFontFamily(FONT.MONO).setNumberFormat('d mmm yyyy');
  sh.getRange(APPT_FIRST, 9, rows.length, 1).setFontFamily(FONT.MONO).setNumberFormat('$#,##0');
  sh.getRange(APPT_FIRST, 11, rows.length, 1).setFontFamily(FONT.MONO).setHorizontalAlignment('center');
}

// ═══════════════════════════════════════════════════════════════════════
function refreshDerived() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var al = ss.getSheetByName(ALN);
  var n = al.getLastRow() - 1;
  if (n < 1) return;

  var data = al.getRange(2, 1, n, LAST_COL).getValues();
  var callbacks = [];

  for (var i = 0; i < data.length; i++) {
    var row = data[i];
    var company = row[COL.COMPANY - 1];
    if (!company) continue;
    var status = row[COL.STATUS - 1];
    var when = row[COL.CALLBACK - 1];
    if (!when && CALLBACK_STATUSES.indexOf(status) === -1) continue;
    callbacks.push([
      row[COL.TIER - 1], company, row[COL.OWNER - 1], row[COL.PHONE - 1],
      when, status, row[COL.NOTES - 1], row[COL.CALLDATE - 1], i + 2
    ]);
  }

  callbacks.sort(function(a, b) {
    var da = a[4] ? new Date(a[4]).getTime() : Infinity;
    var db = b[4] ? new Date(b[4]).getTime() : Infinity;
    return da - db;
  });

  writeCallbacks(ss, callbacks);
  refreshAppointments(ss, data);
}

function writeCallbacks(ss, data) {
  var sh = ss.getSheetByName(CB);
  if (!sh) return;
  var first = 5;
  var maxRow = sh.getMaxRows();

  if (maxRow >= first) {
    sh.getRange(first, 1, maxRow - first + 1, 9)
      .clearContent().setBackground('#FFFFFF');
  }
  if (!data.length) return;

  if (sh.getMaxRows() < first + data.length) {
    sh.insertRowsAfter(sh.getMaxRows(), first + data.length - sh.getMaxRows());
  }

  var block = sh.getRange(first, 1, data.length, 9);
  block.setValues(data)
    .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.G2);

  block.setBackgrounds(data.map(function(_, r) {
    var c = r % 2 === 0 ? '#FFFFFF' : '#FAF9F6';
    return [c, c, c, c, c, c, c, c, c];
  }));

  sh.getRange(first, 1, data.length, 1).setFontFamily(FONT.MONO).setHorizontalAlignment('center');
  sh.getRange(first, 4, data.length, 2).setFontFamily(FONT.MONO);
  sh.getRange(first, 8, data.length, 2).setFontFamily(FONT.MONO);
  sh.getRange(first, 5, data.length, 1).setNumberFormat('d mmm yyyy');
  sh.getRange(first, 8, data.length, 1).setNumberFormat(STAMP_FORMAT);
}

// ═══════════════════════════════════════════════════════════════════════
function onEdit(e) {
  if (!e || !e.range) return;
  var sh = e.range.getSheet();
  var name = sh.getName();

  // typing an outcome on the Appointments sheet must not trigger a rebuild
  if (name === APPT) return;
  if (name !== ALN) return;

  var r = e.range.getRow();
  var c = e.range.getColumn();
  if (r < 2) return;
  if (e.range.getNumRows() > 1 || e.range.getNumColumns() > 1) return;

  if (c === COL.STATUS) {
    var status = e.range.getValue();
    var stamp = sh.getRange(r, COL.CALLDATE);
    var cb = sh.getRange(r, COL.CALLBACK);

    if (status === '') {
      stamp.clearContent();
      cb.clearNote();
    } else {
      stamp.setValue(new Date()).setNumberFormat(STAMP_FORMAT);
      if (CALLBACK_STATUSES.indexOf(status) !== -1 && cb.getValue() === '') {
        cb.setNote('Set a callback date.');
      } else {
        cb.clearNote();
      }
    }
  }

  if (c === COL.STATUS || c === COL.CALLBACK) refreshDerived();
}

// ═══════════════════════════════════════════════════════════════════════
/**
 * Delete cleaning/janitorial, handyman, concrete and landscaping rows in place.
 * Counts are shown first and nothing moves until you confirm. Runs on the live
 * sheet, so nothing has to be exported, culled and re-imported.
 */
function cullLeads() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ui = SpreadsheetApp.getUi();
  var al = ss.getSheetByName(ALN);
  if (!al) { ui.alert('No "Active Leads" sheet.'); return; }

  var n = al.getLastRow() - 1;
  if (n < 1) { ui.alert('Empty Active Leads.'); return; }

  var names   = al.getRange(2, COL.COMPANY, n, 1).getValues();
  var status  = al.getRange(2, COL.STATUS,  n, 1).getValues();

  var hits = [], tally = {}, dialled = 0, appts = 0;
  for (var i = 0; i < n; i++) {
    var label = cullLabel(names[i][0]);
    if (!label) continue;
    hits.push(i + 2);
    tally[label] = (tally[label] || 0) + 1;
    if (status[i][0]) dialled++;
    if (status[i][0] === APPT_STATUS) appts++;
  }

  if (!hits.length) { ui.alert('Nothing matches. The list is already clean.'); return; }

  var lines = Object.keys(tally).sort().map(function(k) {
    return '   ' + k + ' — ' + tally[k];
  }).join('\n');

  var msg = 'Delete ' + hits.length + ' of ' + n + ' rows?\n\n' + lines
    + '\n\nAlready dialled: ' + dialled
    + '\nAppointments in this set: ' + appts
    + '\nRemaining after cull: ' + (n - hits.length)
    + '\n\nNames that also signal flooring work are protected —\n'
    + '"Concrete Floor Solutions" stays, "Bakers Carpet Cleaning" goes.'
    + (appts ? '\n\nWARNING: this would delete booked appointments. Cancel and check first.' : '');

  if (ui.alert('Cull off-target leads', msg, ui.ButtonSet.OK_CANCEL) !== ui.Button.OK) return;

  // batched: deleteRow() per row times out long before 3,000 rows
  ss.toast('Deleting ' + hits.length + ' rows', 'HOS', -1);
  deleteRowsBatched(al, hits);

  buildDashboard(ss);
  refreshDerived();
  ss.toast(hits.length + ' rows culled · ' + (n - hits.length) + ' leads left', 'HOS', 8);
}

// ═══════════════════════════════════════════════════════════════════════
function migrateLegacyStatuses(sh, n) {
  var rng = sh.getRange(2, COL.STATUS, n, 1);
  var vals = rng.getValues();
  var changed = 0;
  for (var i = 0; i < vals.length; i++) {
    var v = vals[i][0];
    if (v && LEGACY_STATUS[v]) { vals[i][0] = LEGACY_STATUS[v]; changed++; }
  }
  if (changed) rng.setValues(vals);
  return changed;
}

function jumpToNextLead() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName(ALN);
  var last = sh.getLastRow();
  if (last < 2) return;
  var vals = sh.getRange(2, COL.STATUS, last - 1, 1).getValues();
  for (var i = 0; i < vals.length; i++) {
    if (!vals[i][0]) {
      var row = i + 2;
      ss.setActiveSheet(sh);
      sh.setActiveRange(sh.getRange(row, COL.STATUS));
      ss.toast(sh.getRange(row, COL.COMPANY).getValue() + '   ' +
               sh.getRange(row, COL.PHONE).getValue(), 'Row ' + row, 8);
      return;
    }
  }
  ss.toast('Every lead has a status.', 'List complete', 5);
}

// ═══════════════════════════════════════════════════════════════════════
// Scoring sheets — Lead Scoring, Market Table, Scoring Rules
// ═══════════════════════════════════════════════════════════════════════
/**
 * These three sheets ship with the file as data; this only dresses them.
 * Lead Scoring exists so a score can always be taken apart into the raw values
 * that produced it — the playbook is emphatic that storing only the total makes
 * the model impossible to audit or retrain later.
 */
function styleScoringSheets(ss) {
  var sc = ss.getSheetByName(SCORING);
  if (sc) {
    var last = sc.getLastRow(), cols = sc.getLastColumn();
    sc.getRange(1, 1, 1, cols)
      .setBackground(BRAND.K).setFontColor(BRAND.W)
      .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10)
      .setVerticalAlignment('middle').setWrap(true).setHorizontalAlignment('left');
    sc.setRowHeight(1, 34);
    sc.setFrozenRows(1);
    sc.setFrozenColumns(3);
    sc.setHiddenGridlines(true);
    sc.setTabColor(BRAND.STEEL);

    if (last > 1) {
      sc.getRange(2, 1, last - 1, cols)
        .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.G2);
      // ids, phones and every numeric column read as data, so give them mono
      [1, 2, 4, 6, 7, 8, 9, 10, 11, 12, 15, 21, 22, 28].forEach(function(c) {
        if (c <= cols) {
          sc.getRange(2, c, last - 1, 1)
            .setFontFamily(FONT.MONO).setHorizontalAlignment('center');
        }
      });

      sc.clearConditionalFormatRules();
      var rules = [];
      var bucketCol = sc.getRange(2, 5, last - 1, 1);
      Object.keys(BUCKET_STYLE).forEach(function(b) {
        rules.push(SpreadsheetApp.newConditionalFormatRule()
          .whenFormulaSatisfied('=$E2="' + b + '"')
          .setBackground(BUCKET_STYLE[b][0])
          .setFontColor(BUCKET_STYLE[b][1])
          .setBold(true)
          .setRanges([bucketCol]).build());
      });
      // a score built partly on missing data is tinted, so it is never mistaken
      // for one built on evidence
      rules.push(SpreadsheetApp.newConditionalFormatRule()
        .whenFormulaSatisfied('=ISNUMBER(SEARCH("maturity",$AA2))')
        .setBackground(BRAND.NOFIT)
        .setRanges([sc.getRange(2, 1, last - 1, cols)]).build());
      sc.setConditionalFormatRules(rules);
    }
  }

  var mt = ss.getSheetByName(MARKET);
  if (mt) {
    mt.getRange(1, 1, 1, mt.getLastColumn())
      .setBackground(BRAND.K).setFontColor(BRAND.W)
      .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10);
    mt.setRowHeight(1, 28);
    mt.setFrozenRows(1);
    mt.setHiddenGridlines(true);
    mt.setTabColor(BRAND.SAGE);
    if (mt.getLastRow() > 1) {
      mt.getRange(2, 1, mt.getLastRow() - 1, mt.getLastColumn())
        .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.G2);
      mt.getRange(2, 2, mt.getLastRow() - 1, 4)
        .setFontFamily(FONT.MONO).setHorizontalAlignment('center');
    }
  }

  var sr = ss.getSheetByName(RULES);
  if (sr) {
    sr.getRange(1, 1, 1, sr.getLastColumn())
      .setBackground(BRAND.K).setFontColor(BRAND.W)
      .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10);
    sr.setRowHeight(1, 28);
    sr.setFrozenRows(1);
    sr.setHiddenGridlines(true);
    sr.setTabColor(BRAND.SL);
    if (sr.getLastRow() > 1) {
      sr.getRange(2, 1, sr.getLastRow() - 1, sr.getLastColumn())
        .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.G2).setWrap(true);
      sr.getRange(2, 1, sr.getLastRow() - 1, 1).setFontWeight('bold');
      sr.getRange(2, 3, sr.getLastRow() - 1, 1)
        .setFontFamily(FONT.MONO).setHorizontalAlignment('center');
    }
  }
}

function bucketFor(p) {
  if (p >= 85) return 'P1';
  if (p >= 70) return 'P2';
  if (p >= 55) return 'P3';
  return 'Low';
}

/**
 * Re-read the Market Table and rebuild the geography component, Fit Score,
 * Outreach Priority and bucket from it.
 *
 * Geography is the one weight that should keep moving as markets are learned,
 * and the playbook asks for it to be changeable without rewriting lead formulas.
 * Only the geography column is recomputed — the other four components are left
 * exactly as they were, so this can never quietly rewrite the whole model.
 *
 * Lead Scoring column map: A id, B phone, C company, D state, E bucket,
 * F priority, G fit, H maturity, I service, J capacity, K geography,
 * L contactability.
 */
function rescoreGeography() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ui = SpreadsheetApp.getUi();
  var sc = ss.getSheetByName(SCORING);
  var mt = ss.getSheetByName(MARKET);
  var al = ss.getSheetByName(ALN);
  if (!sc || !mt) {
    ui.alert('Need both "' + SCORING + '" and "' + MARKET + '" sheets.');
    return;
  }

  var mrows = mt.getRange(2, 1, Math.max(mt.getLastRow() - 1, 1), 5).getValues();
  var geo = {}, fallback = null;
  for (var i = 0; i < mrows.length; i++) {
    var st = String(mrows[i][0] || '').trim();
    var pts = mrows[i][4];
    if (!st || pts === '' || pts === null) continue;
    if (st.charAt(0) === '(') {
      fallback = Number(pts);            // the "(all others)" row
    } else {
      geo[st.toUpperCase()] = Number(pts);
    }
  }
  if (fallback === null) fallback = 8;

  var n = sc.getLastRow() - 1;
  if (n < 1) { ui.alert('Lead Scoring is empty.'); return; }

  var block = sc.getRange(2, 4, n, 9).getValues();   // D..L
  var changed = 0;
  for (var r = 0; r < n; r++) {
    var state = String(block[r][0] || '').toUpperCase();
    var oldGeo = Number(block[r][7]);                 // K geography
    var newGeo = (state in geo) ? geo[state] : fallback;
    if (newGeo === oldGeo || isNaN(oldGeo)) continue;
    var fit = Number(block[r][3]) - oldGeo + newGeo;  // G fit
    var contact = Number(block[r][8]);                // L contactability
    block[r][7] = newGeo;
    block[r][3] = fit;
    block[r][2] = Math.round(fit * 0.90 + contact * 2.0);   // F priority
    block[r][1] = bucketFor(block[r][2]);             // E bucket
    changed++;
  }
  sc.getRange(2, 4, n, 9).setValues(block);

  // keep column A of Active Leads in step, matched on phone
  if (al) {
    var keyed = {};
    var idx = sc.getRange(2, 2, n, 4).getValues();    // B phone .. E bucket
    for (var k = 0; k < idx.length; k++) {
      var ph = String(idx[k][0] || '').replace(/\D/g, '');
      if (ph) keyed[ph] = idx[k][3];
    }
    var an = al.getLastRow() - 1;
    if (an > 0) {
      var phones = al.getRange(2, COL.PHONE, an, 1).getValues();
      var tiers = al.getRange(2, COL.TIER, an, 1).getValues();
      for (var a = 0; a < an; a++) {
        var key = String(phones[a][0] || '').replace(/\D/g, '');
        if (keyed[key]) tiers[a][0] = keyed[key];
      }
      al.getRange(2, COL.TIER, an, 1).setValues(tiers);
    }
  }

  buildDashboard(ss);
  ss.toast(changed + ' leads rescored from the Market Table', 'HOS', 8);
}

// ═══════════════════════════════════════════════════════════════════════
// Landline - Parked — the bench, not the bin
// ═══════════════════════════════════════════════════════════════════════
/**
 * These rows were pulled from the dial list because NANPA called them
 * landlines. That label is one-directional: measured against 308 carrier-
 * verified numbers it never calls a landline "mobile" (0/136 false positives)
 * but mislabels 28% of real mobiles as landline — so roughly 41% of this sheet
 * is a reachable owner sitting on the bench.
 *
 * Hence promote, rather than delete. If a line type here is ever corrected --
 * by hand, or by the local carrier-lookup tool writing back into column G --
 * select those rows and promote them into the queue.
 */
function styleParked(ss) {
  var sh = ss.getSheetByName(PARKED);
  if (!sh) return;
  var last = sh.getLastRow(), cols = sh.getLastColumn();

  sh.getRange(1, 1, 1, cols)
    .setBackground(BRAND.G2).setFontColor(BRAND.W)
    .setFontFamily(FONT.DISP).setFontWeight('bold').setFontSize(10)
    .setVerticalAlignment('middle').setWrap(true).setHorizontalAlignment('left');
  sh.setRowHeight(1, 34);
  sh.setFrozenRows(1);
  sh.setFrozenColumns(2);
  sh.setHiddenGridlines(true);
  sh.setTabColor(BRAND.SL);

  if (last > 1) {
    sh.getRange(2, 1, last - 1, cols)
      .setFontFamily(FONT.BODY).setFontSize(10).setFontColor(BRAND.SL);
    [1, 4, 6, 7, 8, 9, 10].forEach(function(c) {
      if (c <= cols) {
        sh.getRange(2, c, last - 1, 1)
          .setFontFamily(FONT.MONO).setHorizontalAlignment('center');
      }
    });
    sh.clearConditionalFormatRules();
    var rules = [];
    // a parked lead that still scores P1/P2 is the one worth verifying first
    ['P1', 'P2'].forEach(function(b) {
      rules.push(SpreadsheetApp.newConditionalFormatRule()
        .whenFormulaSatisfied('=$H2="' + b + '"')
        .setBackground(BUCKET_STYLE[b][0]).setFontColor(BUCKET_STYLE[b][1]).setBold(true)
        .setRanges([sh.getRange(2, 8, last - 1, 1)]).build());
    });
    // anything since corrected to mobile in column G
    rules.push(SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=$G2="mobile"')
      .setBackground('#D4E7DA').setFontColor('#3E7E54').setBold(true)
      .setRanges([sh.getRange(2, 1, last - 1, cols)]).build());
    sh.setConditionalFormatRules(rules);
  }
}

/**
 * Move the selected parked rows into Active Leads.
 *
 * Select any cells on the parked sheet — whole rows are not required — then run
 * this. Rows land at the bottom of Active Leads with a blank status, so they
 * queue like any other untouched lead, and are removed from the bench so the
 * two sheets can never disagree about where a lead lives.
 */
function promoteParked() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ui = SpreadsheetApp.getUi();
  var sh = ss.getSheetByName(PARKED);
  var al = ss.getSheetByName(ALN);
  if (!sh || !al) { ui.alert('Need both "' + PARKED + '" and "' + ALN + '".'); return; }
  if (ss.getActiveSheet().getName() !== PARKED) {
    ui.alert('Open the "' + PARKED + '" sheet and select the rows to promote first.');
    return;
  }

  var sel = sh.getActiveRangeList();
  if (!sel) { ui.alert('Nothing selected.'); return; }

  // collect unique data rows across every selected block
  var wanted = {}, ranges = sel.getRanges();
  for (var i = 0; i < ranges.length; i++) {
    var start = ranges[i].getRow(), count = ranges[i].getNumRows();
    for (var r = start; r < start + count; r++) if (r > 1) wanted[r] = true;
  }
  var rowNums = Object.keys(wanted).map(Number).sort(function(a, b) { return a - b; });
  if (!rowNums.length) { ui.alert('Select at least one data row.'); return; }

  if (ui.alert('Promote to dial list',
        'Move ' + rowNums.length + ' lead(s) from the bench into Active Leads?\n\n'
        + 'They will queue with a blank status and be removed from this sheet.',
        ui.ButtonSet.OK_CANCEL) !== ui.Button.OK) return;

  // Parked: A id, B company, C owner, D phone, E city, F ST, G phone type,
  //         H bucket, I priority, J call at, K website
  var out = [];
  for (var k = 0; k < rowNums.length; k++) {
    var v = sh.getRange(rowNums[k], 1, 1, 11).getValues()[0];
    if (!v[1]) continue;
    var digits = String(v[3] || '').replace(/\D/g, '');
    out.push([v[7], v[1], '', v[4], digits.substring(0, 3), v[5], v[2], v[3],
              '', '', '', v[9], '', v[10]]);
  }
  if (!out.length) { ui.alert('No usable rows in the selection.'); return; }

  al.getRange(al.getLastRow() + 1, 1, out.length, LAST_COL).setValues(out);
  deleteRowsBatched(sh, rowNums);

  styleParked(ss);
  buildDashboard(ss);
  ss.toast(out.length + ' lead(s) promoted into the dial list', 'HOS', 8);
}

/**
 * Delete many rows without one API call per row.
 *
 * deleteRow() in a loop is the classic Apps Script timeout: 3,180 rows is 3,180
 * round trips and the 6-minute ceiling arrives long before the end. Collapsing
 * the list into contiguous runs and deleting bottom-up turns that into a few
 * dozen calls.
 */
function deleteRowsBatched(sheet, rows) {
  if (!rows || !rows.length) return 0;
  var sorted = rows.slice().sort(function(a, b) { return a - b; });
  var runs = [], start = sorted[0], prev = sorted[0];
  for (var i = 1; i < sorted.length; i++) {
    if (sorted[i] === prev + 1) { prev = sorted[i]; continue; }
    runs.push([start, prev - start + 1]);
    start = prev = sorted[i];
  }
  runs.push([start, prev - start + 1]);
  // bottom-up so earlier positions stay valid as rows disappear
  for (var j = runs.length - 1; j >= 0; j--) sheet.deleteRows(runs[j][0], runs[j][1]);
  return runs.length;
}

// ═══════════════════════════════════════════════════════════════════════
// Caller time zone — whose clock column L is written in
// ═══════════════════════════════════════════════════════════════════════
/**
 * The dial windows are fixed by the PROSPECT's business morning, but the label
 * in column L has to be readable by whoever is holding the phone. A caller in
 * Lagos should not be doing "minus four and a half hours" two hundred times a
 * night — that is how leads get dialled at the wrong hour.
 *
 * Set CALLER_TZ once per sheet, run HOS Tools > Relabel call windows, and every
 * row in column L is rewritten into that caller's local time. Nothing else
 * changes: the underlying schedule, the scores and the row order are identical.
 *
 * Call Date stamps deliberately stay in IST no matter what this is set to.
 * Every sheet in the operation stamps one timezone so the outcomes can be
 * merged and analysed together — mixing them is exactly the bug that made the
 * pre-28-August data unreadable and needed 600 rows repaired by hand.
 */
// Every zone the team dials from. Minutes are the offset from UTC; none of
// these three countries observes daylight saving, so they never move.
var TZ_PRESETS = {
  IST: { label: 'IST', offsetMinutes: 330 },   // India   - Umar, Yashas
  NPT: { label: 'NPT', offsetMinutes: 345 },   // Nepal   - Harshit
  WAT: { label: 'WAT', offsetMinutes:  60 },   // Nigeria - Danny, Samad, Christina
  PHT: { label: 'PHT', offsetMinutes: 480 }    // Manila  - Cassandra
};

// ── THE ONLY LINE TO CHANGE PER SHEET ────────────────────────────────
var CALLER_TZ = TZ_PRESETS.PHT;
// ─────────────────────────────────────────────────────────────────────

var IST_OFFSET_MINUTES = 330;

// Windows are authored in IST; this is the only place that assumption lives.
var WINDOW_LABELS = ['6:00 PM IST', '7:00 PM IST', '8:30 PM IST',
                     '9:30 PM IST', '10:30 PM IST', '11:30 PM IST'];

/**
 * The caller's local calendar day, expressed as a bound on the IST timestamps
 * in column J.
 *
 * Call Date is deliberately stamped in IST everywhere so one Zoom Phone lookup
 * works across the whole team -- but a caller in Manila or Lagos needs TODAY to
 * mean THEIR today, not India's. Manila is 2h30 ahead of IST, so their day
 * opens at 21:30 IST the previous evening; Lagos is 4h30 behind, so theirs
 * opens at 04:30 IST. Using a bare TODAY() would cut their session in half and
 * show a caller two different numbers for one shift.
 *
 * shift = caller offset - IST offset, in days. INT(NOW()+shift) is today's
 * date on the caller's wall clock; subtracting the shift converts that back
 * into the IST instant the day actually starts at.
 */
function _localDayBounds() {
  var shift = (CALLER_TZ.offsetMinutes - IST_OFFSET_MINUTES) / 1440;
  if (!shift) return { lo: 'TODAY()', hi: 'TODAY()+1', date: 'TODAY()' };
  var s = (shift > 0 ? '+' : '') + shift;
  var date = 'INT(NOW()' + s + ')';
  var lo = date + '-(' + shift + ')';
  return { lo: lo, hi: '(' + lo + ')+1', date: date };
}


function _parseWindow(text) {
  var m = String(text || '').match(/^(\d{1,2}):(\d{2})\s*(AM|PM)\s*([A-Z]{2,4})$/i);
  if (!m) return null;
  var h = parseInt(m[1], 10) % 12;
  if (/pm/i.test(m[3])) h += 12;
  return { minutes: h * 60 + parseInt(m[2], 10), zone: m[4].toUpperCase() };
}

function _formatWindow(minutes, label) {
  minutes = ((minutes % 1440) + 1440) % 1440;
  var h24 = Math.floor(minutes / 60), mm = minutes % 60;
  var ampm = h24 >= 12 ? 'PM' : 'AM';
  var h12 = h24 % 12; if (h12 === 0) h12 = 12;
  return h12 + ':' + (mm < 10 ? '0' : '') + mm + ' ' + ampm + ' ' + label;
}

/**
 * Convert a window label from whatever zone it currently carries into the zone
 * named by CALLER_TZ. Idempotent — running it twice does not double-shift,
 * because the source zone is read from the label itself rather than assumed.
 */
function convertWindow(text) {
  var p = _parseWindow(text);
  if (!p) return null;
  if (p.zone === CALLER_TZ.label) return text;          // already converted
  var fromOffset = (p.zone === 'IST') ? IST_OFFSET_MINUTES
                 : (p.zone === CALLER_TZ.label ? CALLER_TZ.offsetMinutes : null);
  if (fromOffset === null) return null;                  // unknown zone, leave alone
  return _formatWindow(p.minutes - fromOffset + CALLER_TZ.offsetMinutes, CALLER_TZ.label);
}

function relabelCallWindows() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ui = SpreadsheetApp.getUi();
  var al = ss.getSheetByName(ALN);
  if (!al) { ui.alert('No "' + ALN + '" sheet.'); return; }

  var n = al.getLastRow() - 1;
  if (n < 1) { ui.alert('Empty ' + ALN + '.'); return; }

  var rng = al.getRange(2, COL.CALLAT, n, 1);
  var vals = rng.getValues();
  var sample = {}, changed = 0;
  for (var i = 0; i < vals.length; i++) {
    var converted = convertWindow(vals[i][0]);
    if (converted === null || converted === vals[i][0]) continue;
    sample[vals[i][0]] = converted;
    vals[i][0] = converted;
    changed++;
  }

  if (!changed) {
    ui.alert('Nothing to change',
      'Column L is already in ' + CALLER_TZ.label + '.', ui.ButtonSet.OK);
    return;
  }

  var lines = Object.keys(sample).sort().map(function(k) {
    return '   ' + k + '   ->   ' + sample[k];
  }).join('\n');
  if (ui.alert('Relabel call windows',
        'Rewrite ' + changed + ' rows into ' + CALLER_TZ.label + '?\n\n' + lines
        + '\n\nThe schedule itself does not move — only the label the caller reads.\n'
        + 'Call Date stamps stay in IST so every sheet stays mergeable.',
        ui.ButtonSet.OK_CANCEL) !== ui.Button.OK) return;

  rng.setValues(vals);
  buildDashboard(ss);
  ss.toast(changed + ' windows relabelled to ' + CALLER_TZ.label, 'HOS', 8);
}

/**
 * A one-screen shift plan for whoever is dialling, in their own clock.
 *
 * Counts what is actually left in each window rather than restating the plan,
 * so a caller can see at a glance whether there is an hour of work in a block
 * or six rows.
 */
function showShiftPlan() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var al = ss.getSheetByName(ALN);
  if (!al) return;
  var n = al.getLastRow() - 1;
  if (n < 1) return;

  var data = al.getRange(2, 1, n, LAST_COL).getValues();
  var order = [], seen = {};
  for (var i = 0; i < data.length; i++) {
    var w = data[i][COL.CALLAT - 1];
    if (!w) continue;
    if (!seen[w]) { seen[w] = { total: 0, left: 0, first: i + 2 }; order.push(w); }
    seen[w].total++;
    if (!data[i][COL.STATUS - 1]) seen[w].left++;
  }

  // keep the sheet's own order: the row order IS the session order
  var lines = order.map(function(w) {
    var s = seen[w];
    return '  ' + w + '\n      row ' + s.first + ' onward · '
         + s.left + ' of ' + s.total + ' still to dial';
  }).join('\n\n');

  var doneAll = data.filter(function(r) { return r[COL.STATUS - 1]; }).length;
  SpreadsheetApp.getUi().alert(
    'Tonight (' + CALLER_TZ.label + ')',
    lines + '\n\n' + doneAll + ' of ' + n + ' dialled so far.\n\n'
    + 'Work straight down the sheet. The order already puts each time zone in '
    + 'its own business morning — jumping around breaks that.',
    SpreadsheetApp.getUi().ButtonSet.OK);
}
