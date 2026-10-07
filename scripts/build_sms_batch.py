# -*- coding: utf-8 -*-
"""Cut another GoHighLevel SMS batch that cannot overlap anything already out.

Reads what has actually been issued rather than trusting a remembered count:
every phone in every workbook under data/out/sheets_oct (dial lists AND the
parked benches), every phone in every existing HOS - GHL SMS - *.csv, and the
19,205 already assigned to the older caller sheets. Whatever is left that is
mobile and in-niche is the pool this batch draws from.

Deriving the exclusion set from the files on disk is the point. A batch number
or a saved offset would drift the moment a sheet is rebuilt, and the failure
mode -- two people texting the same business -- is invisible until a prospect
complains.

    python -m scripts.build_sms_batch              # next batch of 8,000
    python -m scripts.build_sms_batch --size 5000
    python -m scripts.build_sms_batch --dry-run
"""
import argparse
import collections
import csv
import glob
import os
import re

from openpyxl import load_workbook

from scripts.build_hires_oct import (ASSIGNED, MASTER, OUT_DIR, digits,
                                     load_pool, write_ghl)

DEFAULT_SIZE = 8_000


def issued_phones():
    """Every number already in somebody's hands, with where it came from."""
    seen, by_source = set(), collections.Counter()

    for path in sorted(glob.glob(os.path.join(OUT_DIR, "*.xlsx"))):
        wb = load_workbook(path, read_only=True, data_only=True)
        for sheet in ("Active Leads", "Landline - Parked"):
            if sheet not in wb.sheetnames:
                continue
            hdr = [str(c or "") for c in
                   next(wb[sheet].iter_rows(values_only=True))]
            if "Phone" not in hdr:
                continue
            pi = hdr.index("Phone")
            n = 0
            for row in wb[sheet].iter_rows(min_row=2, values_only=True):
                d = digits(row[pi] if pi < len(row) else "")
                if len(d) == 10:
                    seen.add(d)
                    n += 1
            by_source["{} / {}".format(os.path.basename(path), sheet)] = n
        wb.close()

    for path in sorted(glob.glob(os.path.join(OUT_DIR, "*SMS*.csv"))):
        with open(path, newline="", encoding="utf-8") as f:
            n = 0
            for r in csv.DictReader(f):
                d = digits(r.get("phone"))
                if len(d) == 10:
                    seen.add(d)
                    n += 1
            by_source[os.path.basename(path)] = n

    with open(ASSIGNED, encoding="utf-8") as f:
        prior = {line.strip() for line in f if line.strip()}
    by_source["already-assigned caller sheets"] = len(prior)
    seen |= prior
    return seen, by_source


def next_batch_number():
    existing = glob.glob(os.path.join(OUT_DIR, "*GHL SMS*.csv"))
    nums = []
    for p in existing:
        m = re.search(r"batch\s*(\d+)", os.path.basename(p), re.I)
        nums.append(int(m.group(1)) if m else 1)
    return (max(nums) + 1) if nums else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    issued, by_source = issued_phones()
    print("already issued, by file:")
    for k, v in by_source.items():
        print("   {:>7,}  {}".format(v, k))
    print("   {:>7,}  DISTINCT TOTAL\n".format(len(issued)))

    # load_pool applies both niche gates and skips the already-assigned set;
    # pass an empty exclusion so the full filtered universe comes back and the
    # file-derived set above is the only thing removed here.
    pool = load_pool(MASTER, set())
    avail = [r for d, r in pool.items()
             if d not in issued and r["_ptype"] == "mobile"]
    avail.sort(key=lambda r: (r["ST"], r["Area Code"], r["Company"]))

    print("in-niche, dialable corpus      {:,}".format(len(pool)))
    print("mobile and not yet issued      {:,}".format(len(avail)))
    print("requested                      {:,}".format(args.size))

    if len(avail) < args.size:
        print("\nSHORT by {:,}. Delivering what exists rather than padding it."
              .format(args.size - len(avail)))
        batch = avail
    else:
        # Sample evenly down the state-sorted list rather than taking the head.
        # The head of 10,212 rows sorted by state is 51% Illinois -- an artifact
        # of the sort, not a choice. An even stride keeps the batch looking like
        # the corpus, which matters when a small batch is meant to test response
        # rate: one state's results are that state, not a national read.
        step = len(avail) / args.size
        batch = [avail[int(i * step)] for i in range(args.size)]

    st = collections.Counter(r["ST"] for r in batch)
    print("\nstates in this batch: {}".format(len(st)))
    print("   {}".format(", ".join("{} {}".format(s, n)
                                   for s, n in st.most_common(8))))
    print("remaining after this batch     {:,}".format(len(avail) - len(batch)))

    if args.dry_run:
        print("\n--dry-run: nothing written")
        return

    n = next_batch_number()
    path = os.path.join(OUT_DIR,
                        "HOS - GHL SMS - batch {} - {}.csv".format(n, len(batch)))
    write_ghl(batch, path)

    overlap = {r["Phone"] for r in batch} & issued
    assert not overlap, "overlap with issued: {}".format(len(overlap))
    print("verified: zero overlap with the {:,} already issued".format(len(issued)))


if __name__ == "__main__":
    main()
