# -*- coding: utf-8 -*-
"""Strip off-niche leads from built caller workbooks.

WHY THIS IS A SEPARATE PASS
scoring/niche.py runs inside fast_sweep.py, at collection time. It only ever
saw the 79,169 leads that sweep collected. The 32,952-lead corpus predates it
and went into the caller sheets unfiltered, which is where the landscapers,
janitors and concrete crews came from -- 88% of the off-niche rows trace back
to corpus leads, not new ones.

TWO RULES, AND WHY BOTH
1. LEADING CATEGORY. A lead is judged on the FIRST category BBB lists, not on
   whether any of its categories happens to be in-niche. Matching anywhere was
   tried before and culled 1,551 rows including general contractors, which are
   the best-converting segment in the book. Matching the leading category only
   took that to 306.

2. COMPANY NAME, with the Apps Script's own override. "Concrete Floor
   Solutions" installs floors and stays; "Bakers Carpet Cleaning" does not and
   goes. The protect pattern keeps anything that names a flooring trade,
   unless the cleaning pattern fires on top of it. These are ported verbatim
   from CULL_RULES / CULL_PROTECT / CULL_CLEANING in the v9 script so the
   offline pass and HOS Tools > Cull off-target leads cannot disagree.

Live pipeline is never culled: a row with a status is a conversation someone
already had, and no filter gets to delete that.

    python -m scripts.cull_offniche --dry-run
    python -m scripts.cull_offniche
"""
import argparse
import collections
import csv
import glob
import os
import re
import shutil
import sys

from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scoring.niche import is_in_niche, why_excluded  # noqa: E402

SHEETS = os.path.join("data", "out", "sheets_oct")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")

# Ported verbatim from the v9 Apps Script.
CULL_RULES = [
    ("Cleaning / janitorial",
     re.compile(r"janitor|cleaning|\bcleaners?\b|\bclean\b|\bmaids?\b|custodial"
                r"|housekeep|pressure wash|power wash|washing", re.I)),
    ("Handyman",
     re.compile(r"handyman|handy ?man|handymen|handiwork|\bhandy\b", re.I)),
    ("Concrete", re.compile(r"concrete", re.I)),
    ("Landscaping",
     re.compile(r"landscap|\blawn\b|\btree (service|care|removal)|arborist"
                r"|\bmowing\b|\bsod\b|irrigation", re.I)),
]
CULL_PROTECT = re.compile(
    r"floor|hardwood|\btile|vinyl|\blvp\b|\blvt\b|laminate|refinish|\bcarpet", re.I)
CULL_CLEANING = re.compile(
    r"(carpet|floor|tile|grout|upholster|steam|duct|window|rug|air ?duct)\w*\s*"
    r"(and|&|\+|,)?\s*\w*\s*(clean|care\b.*janitor|wash)|clean\w*\s*(and|&)?\s*"
    r"\w*\s*(carpet|rug|upholster|duct)|floor\s*(care|maintenance)|janitor", re.I)


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


def cull_label(name):
    name = name or ""
    for label, pat in CULL_RULES:
        if pat.search(name):
            if CULL_PROTECT.search(name) and not CULL_CLEANING.search(name):
                return ""
            return label
    return ""


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).strip().strip('"[]').lower()).strip("-")


def load_categories():
    """phone -> (source, leading category slug)."""
    cat = {}
    with open(OWNERS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            cat[digits(r["phone_biz"])] = ("new", slugify(r.get("bbb_category") or ""))
    with open(CORPUS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = digits(r.get("phone_normalized") or r.get("phone_biz"))
            if k in cat:
                continue
            blob = str(r.get("business_categories") or "")
            lead = blob.split(",")[0] if blob else ""
            cat[k] = ("corpus", slugify(lead))
    return cat


def reason(phone, company, status, cat):
    """Why this row should go, or '' to keep it."""
    if str(status or "").strip():
        return ""                       # live pipeline is untouchable
    label = cull_label(company)
    if label:
        return label
    src, slug = cat.get(phone, ("?", ""))
    if slug and not is_in_niche(slug):
        return "Category: {}".format(why_excluded(slug) or slug)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cat = load_categories()
    grand = collections.Counter()

    for path in sorted(glob.glob(os.path.join(SHEETS, "*.xlsx"))):
        who = os.path.basename(path).split(" - ")[1]
        wb = load_workbook(path)
        al = wb["Active Leads"]
        hdr = [c.value for c in al[1]]
        ci, pi, si = hdr.index("Company"), hdr.index("Phone"), hdr.index("STATUS")

        drop_rows, why = [], collections.Counter()
        for idx in range(2, al.max_row + 1):
            phone = digits(al.cell(idx, pi + 1).value)
            if len(phone) != 10:
                continue
            r = reason(phone, al.cell(idx, ci + 1).value,
                       al.cell(idx, si + 1).value, cat)
            if r:
                drop_rows.append(idx)
                why[r] += 1

        kept = al.max_row - 1 - len(drop_rows)
        print("{:<11} {:>6,} rows  cull {:>4,}  keep {:>6,}".format(
            who, al.max_row - 1, len(drop_rows), kept))
        for k, v in why.most_common(6):
            print("      {:>4,}  {}".format(v, k))
        grand[who] = len(drop_rows)

        if args.dry_run:
            wb.close()
            continue

        # Lead Scoring is row-aligned with Active Leads, so the same rows go
        # from both or the two sheets silently stop describing the same leads.
        drop_set = set(drop_rows)
        for name in ("Active Leads", "Lead Scoring"):
            ws = wb[name]
            for idx in sorted(drop_rows, reverse=True):
                if idx <= ws.max_row:
                    ws.delete_rows(idx)

        # Area Code Plan counts are now wrong; rebuild from what survived.
        al = wb["Active Leads"]
        hdr = [c.value for c in al[1]]
        ai, sti, cityi, wi = (hdr.index("Area Code"), hdr.index("ST"),
                              hdr.index("City"), hdr.index("Call At"))
        byc = collections.defaultdict(list)
        for idx in range(2, al.max_row + 1):
            byc[str(al.cell(idx, ai + 1).value)].append(
                (al.cell(idx, sti + 1).value, al.cell(idx, cityi + 1).value,
                 al.cell(idx, wi + 1).value))
        pk = wb["Landline - Parked"]
        phdr = [c.value for c in pk[1]]
        pai = phdr.index("Area Code")
        pcount = collections.Counter(
            str(pk.cell(i, pai + 1).value) for i in range(2, pk.max_row + 1))

        ap_ws = wb["Area Code Plan"]
        wb.remove(ap_ws)
        ap_ws = wb.create_sheet("Area Code Plan")
        ap_ws.append(["Area Code", "ST", "City (most common)", "Leads",
                      "Parked", "Call At"])
        for code in sorted(byc, key=lambda c: -len(byc[c])):
            g = byc[code]
            ap_ws.append([
                code,
                collections.Counter(x[0] for x in g).most_common(1)[0][0],
                collections.Counter(x[1] for x in g).most_common(1)[0][0],
                len(g), pcount.get(code, 0), g[0][2]])
        ap_ws.freeze_panes = "A2"
        for i, w in enumerate([11, 6, 22, 8, 8, 16], start=1):
            from openpyxl.utils import get_column_letter as CL
            ap_ws.column_dimensions[CL(i)].width = w

        thin = [c for c, g in byc.items() if len(g) < 10]
        if thin:
            print("      note: {} area code(s) now under 10: {}".format(
                len(thin), ", ".join(sorted(thin))))

        shutil.copy2(path, path + ".bak")
        wb.save(path)
        wb.close()

    print("\ntotal culled {:,}".format(sum(grand.values())))
    if args.dry_run:
        print("--dry-run: nothing written")


if __name__ == "__main__":
    main()
