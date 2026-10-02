# -*- coding: utf-8 -*-
"""Merge the two lead files into one Apps-Script-shaped sheet, and optionally push it.

WHAT IT MERGES
  data/out/corpus_existing.csv          32,952 rows, full v3 schema (86 cols)
  data/out/fast_sweep_leads_owners.csv  ~79,195 rows, sweep cols + owner fields

The sweep already deduped every row against the corpus hashes, so the overlap
should be ~0 -- this re-checks it on the real values rather than trusting the
arithmetic, and reports what it finds.

COLUMN CONTRACT
Rows are emitted by export.sheets._row_for_lead, imported unchanged, so COL 1-21
stay exactly as the Apps Script expects (per CLAUDE.md: never reorder) and
COL 22-30 follow. There is deliberately no second copy of that layout here.

ORDERING
Same intent as export.sheets._fetch_leads: a usable phone is the only hard
requirement; a known owner is a boost, never a gate. Within that, rows carrying
a reachability score outrank unscored ones. The sweep rows have no scores yet --
that is Phase 6 work -- so they sort after the scored corpus rather than being
dropped.

    python -m scripts.build_master_sheet                    # write the CSV
    python -m scripts.build_master_sheet --limit 5000       # a working subset
    python -m scripts.build_master_sheet --push             # ...and into Sheets

--push needs config.GOOGLE_SHEETS_CREDS_PATH (the service-account JSON, which is
gitignored and never leaves your machine) and config.GOOGLE_SHEETS_SPREADSHEET_ID,
or --spreadsheet-id / --new-spreadsheet.
"""
import argparse
import csv
import os
import re
import sys
import time

from export.sheets import _row_for_lead

CORPUS = "data/out/corpus_existing.csv"
SWEEP = "data/out/fast_sweep_leads_owners.csv"
OUT = "data/out/master_sheet.csv"

HEADER = [
    "Company", "Phone", "First Name", "Last Name", "Designation", "Diagnose",
    "Fit", "Desire", "Service", "Status", "Call Date", "Callback Date",
    "Call At (IST)", "Notes", "Reviews", "Website", "Google Maps URL",
    "BBB URL", "Attempts", "Funnel Stage", "Priority",
    "Reachability Score", "Signal Score", "Tier", "Phone Type",
    "Phone Sources", "Yelp URL", "Angi URL", "Is LSA", "Source",
]

CHUNK = 5000     # rows per Sheets append; 112k in one call is rejected


def norm_phone(v):
    d = re.sub(r"\D", "", v or "")
    return d[-10:] if len(d) >= 10 else ""


def load(path, label):
    if not os.path.exists(path):
        print("missing: %s" % path)
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    print("  %-34s %7d rows" % (label, len(rows)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0,
                    help="only the first N rows after ordering (a working sheet)")
    ap.add_argument("--push", action="store_true", help="also push into Google Sheets")
    ap.add_argument("--spreadsheet-id", default=None)
    ap.add_argument("--new-spreadsheet", metavar="TITLE",
                    help="create a new spreadsheet with this title and push into it")
    ap.add_argument("--worksheet", default="All Leads")
    args = ap.parse_args()

    print("loading")
    corpus = load(CORPUS, "corpus (existing)")
    sweep = load(SWEEP, "sweep (owner-enriched)")
    if not corpus and not sweep:
        return 1

    merged, seen_phone, seen_key, dropped = [], set(), set(), 0
    # Corpus first: it carries scores and tiers, so it wins any collision.
    for src in (corpus, sweep):
        for r in src:
            phone = norm_phone(r.get("phone_best") or r.get("phone_biz"))
            key = ((r.get("company_name") or "").strip().lower() + "|"
                   + (r.get("state") or "").strip().upper())
            if phone and phone in seen_phone:
                dropped += 1
                continue
            if not phone and key in seen_key:
                dropped += 1
                continue
            if phone:
                seen_phone.add(phone)
            seen_key.add(key)
            merged.append(r)

    print("\nmerged %d unique leads (%d cross-file duplicates dropped)"
          % (len(merged), dropped))
    if corpus and sweep:
        print("  overlap between the two files: %d" % dropped)
        print("  (fast_sweep deduped against the corpus hashes, so ~0 is expected"
              " and confirms the dedupe held)")

    def sort_key(r):
        phone_type = r.get("phone_type") or ""
        band = {"cell_confirmed": 0, "cell_likely": 1}.get(phone_type, 2)
        has_owner = 0 if (r.get("owner_first") or "").strip() else 1
        try:
            reach = -int(r.get("reachability_score") or 0)
        except ValueError:
            reach = 0
        return (band, has_owner, reach)

    merged.sort(key=sort_key)
    with_phone = [r for r in merged
                  if norm_phone(r.get("phone_best") or r.get("phone_biz"))]
    print("  with a usable phone: %d  (%d without, kept out of the sheet)"
          % (len(with_phone), len(merged) - len(with_phone)))
    rows = with_phone[:args.limit] if args.limit else with_phone

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for r in rows:
            w.writerow(_row_for_lead(r))
    owners = sum(1 for r in rows if (r.get("owner_first") or "").strip())
    print("\nwrote %s" % OUT)
    print("  rows %d | with owner name %d (%.1f%%) | %d columns"
          % (len(rows), owners, 100.0 * owners / len(rows) if rows else 0, len(HEADER)))

    if not args.push:
        print("\nno --push: upload %s to Sheets by hand, or re-run with --push" % OUT)
        return 0

    import config
    creds = getattr(config, "GOOGLE_SHEETS_CREDS_PATH", None)
    if not creds or not os.path.exists(creds):
        print("\ncannot push: GOOGLE_SHEETS_CREDS_PATH is unset or missing (%s)" % creds)
        print("That service-account JSON is gitignored and only exists on your machine.")
        return 1
    import gspread
    gc = gspread.service_account(filename=creds)
    if args.new_spreadsheet:
        ss = gc.create(args.new_spreadsheet)
        print("\ncreated spreadsheet %s" % ss.id)
        print("  URL https://docs.google.com/spreadsheets/d/%s" % ss.id)
        print("  NOTE: a service account owns it. Share it with your own Google")
        print("  account, or you will not see it in your Drive:")
        print("    ss.share('you@example.com', perm_type='user', role='writer')")
    else:
        sid = args.spreadsheet_id or getattr(config, "GOOGLE_SHEETS_SPREADSHEET_ID", None)
        if not sid:
            print("\ncannot push: no --spreadsheet-id, --new-spreadsheet, or config value")
            return 1
        ss = gc.open_by_key(sid)

    try:
        sh = ss.worksheet(args.worksheet)
        sh.clear()
    except gspread.WorksheetNotFound:
        sh = ss.add_worksheet(title=args.worksheet, rows=len(rows) + 10, cols=len(HEADER))
    sh.resize(rows=len(rows) + 10, cols=len(HEADER))

    sh.update(range_name="A1", values=[HEADER], value_input_option="USER_ENTERED")
    sent = 0
    for i in range(0, len(rows), CHUNK):
        batch = [_row_for_lead(r) for r in rows[i:i + CHUNK]]
        sh.update(range_name="A%d" % (i + 2), values=batch,
                  value_input_option="USER_ENTERED")
        sent += len(batch)
        print("  pushed %6d / %d" % (sent, len(rows)))
        time.sleep(1.2)     # stay under the 60 writes/min quota
    print("\ndone: %d rows in '%s'" % (sent, args.worksheet))
    print("URL https://docs.google.com/spreadsheets/d/%s" % ss.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
