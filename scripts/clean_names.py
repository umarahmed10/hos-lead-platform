# -*- coding: utf-8 -*-
"""Strip BBB's search-result highlight markup out of company names.

BBB's search page wraps whatever matched the query in <em> tags, inside the
JSON-LD block too, so a name harvested from a search for "Kitchen Remodel"
comes back as:

    Tops <em>Kitchen</em> <em>Cabinet</em> & Granite, LLC

fast_sweep took the JSON-LD name verbatim, so 6,558 of 79,169 scraped names
(8.3%) carry it. A caller reading that off the sheet sees markup, and a
GoHighLevel import would put it in an SMS merge field.

Also unescapes HTML entities (&amp;, &#39;) for the same reason, and collapses
the double spaces that removing a tag pair leaves behind.

Idempotent -- a cleaned file passes through unchanged.

    python -m scripts.clean_names               # every delivered file
    python -m scripts.clean_names --dry-run
"""
import argparse
import csv
import glob
import html
import os
import re
import shutil

from openpyxl import load_workbook

TARGETS_CSV = [
    os.path.join("data", "out", "sheets_oct", "*.csv"),
    os.path.join("data", "out", "fast_sweep_leads_owners.csv"),
    os.path.join("data", "out", "fast_sweep_leads.csv"),
    os.path.join("data", "out", "master_sheet.csv"),
    os.path.join("data", "out", "parked_landlines.csv"),
]
TARGETS_XLSX = [os.path.join("data", "out", "sheets_oct", "*.xlsx")]

NAME_FIELDS = {"company_name", "Company", "owner_first", "owner_last",
               "first_name", "last_name", "city", "City"}
_TAG = re.compile(r"</?[a-zA-Z][^>]{0,40}>")
_WS = re.compile(r"\s{2,}")


def clean(value):
    if not isinstance(value, str) or ("<" not in value and "&" not in value):
        return value
    out = _TAG.sub("", value)
    out = html.unescape(out)
    return _WS.sub(" ", out).strip()


def do_csv(path, dry):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        if not cols:
            return 0
        fields = [c for c in cols if c in NAME_FIELDS]
        if not fields:
            return 0
        rows = list(reader)

    changed = 0
    for r in rows:
        for c in fields:
            new = clean(r.get(c))
            if new != r.get(c):
                r[c] = new
                changed += 1
    if changed and not dry:
        shutil.copy2(path, path + ".bak")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    return changed


def do_xlsx(path, dry):
    wb = load_workbook(path)
    changed = 0
    for ws in wb.worksheets:
        hdr = [c.value for c in ws[1]]
        idxs = [i for i, h in enumerate(hdr, start=1) if h in NAME_FIELDS]
        if not idxs:
            continue
        for row in range(2, ws.max_row + 1):
            for i in idxs:
                cell = ws.cell(row, i)
                new = clean(cell.value)
                if new != cell.value:
                    cell.value = new
                    changed += 1
    if changed and not dry:
        shutil.copy2(path, path + ".bak")
        wb.save(path)
    wb.close()
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    total = 0
    for pattern in TARGETS_CSV:
        for path in sorted(glob.glob(pattern)):
            if path.endswith(".bak"):
                continue
            n = do_csv(path, args.dry_run)
            total += n
            print("{:>6,}  {}".format(n, path))
    for pattern in TARGETS_XLSX:
        for path in sorted(glob.glob(pattern)):
            n = do_xlsx(path, args.dry_run)
            total += n
            print("{:>6,}  {}".format(n, path))

    print("\n{:,} fields cleaned{}".format(
        total, " (--dry-run: nothing written)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
