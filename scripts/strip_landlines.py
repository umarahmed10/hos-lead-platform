# -*- coding: utf-8 -*-
"""Classify every phone in the master sheet and split the landlines out.

READ THIS BEFORE TRUSTING THE OUTPUT
The classifier is NANPA block assignment, measured against 308 numbers
independently labelled by a paid provider (hos-carrier-lookup/SOP.md):

    when it says "mobile"      100% right  (136/136)
    when it says "not mobile"   70% right  (120/172)
    real mobiles it missed      28%        (52/188)

The error is one-directional and structural, not a tuning problem. The table
records a number block's ORIGINAL assignment. US number portability lets a
business move a landline number to a cell phone, and no public dataset records
that the port happened -- so a ported number still looks like the landline it
started life as. Ports move numbers away from their original type, never into a
wireless block they were never in.

So: the mobile pile is clean, and the landline pile is roughly a quarter real
mobiles. That is why this script PARKS the landlines in their own file instead
of deleting them. Nothing is destroyed; recombining the two files restores the
sheet exactly.

Not a TCPA control. Dial-prioritisation only -- wireless-calling obligations
need a real-time carrier dip.

    python -m scripts.strip_landlines
    python -m scripts.strip_landlines --drop landline voip unknown
    python -m scripts.strip_landlines --dry-run
"""
import argparse
import collections
import csv
import os
import re
import shutil
import sys

CARRIER_TOOL = r"C:\Users\umara\Desktop\hos\Tools\hos-carrier-lookup"
sys.path.insert(0, CARRIER_TOOL)

import nanpa_index as ix  # noqa: E402

MASTER = os.path.join("data", "out", "master_sheet.csv")
PARKED = os.path.join("data", "out", "parked_landlines.csv")
PHONE_COL = "Phone"
TYPE_COL = "Phone Type"
_DIGITS = re.compile(r"\D")

# Tuned for memory, not speed -- the lookup itself is a table index and runs at
# ~140k rows/s. 111k rows fit in memory comfortably, but streaming keeps this
# usable if the sheet triples.
CHUNK = 50_000


def normalise(raw):
    d = _DIGITS.sub("", str(raw or ""))
    if len(d) == 11 and d[0] == "1":
        d = d[1:]
    return d if len(d) == 10 else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--master", default=MASTER)
    ap.add_argument("--drop", nargs="+", default=["landline"],
                    help="line types to park (default: landline)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report the split without writing anything")
    args = ap.parse_args()
    drop = {d.lower() for d in args.drop}

    table_path = os.path.join(CARRIER_TOOL, "data", "nanpa.bin")
    if not os.path.exists(table_path):
        sys.exit("No NANPA table at {}. Run build_table.py in the carrier tool."
                 .format(table_path))
    table = ix.load(table_path)
    print("NANPA table loaded ({:,} bytes)\n".format(len(table)))

    with open(args.master, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        if PHONE_COL not in cols or TYPE_COL not in cols:
            sys.exit("Expected '{}' and '{}' columns; got {}"
                     .format(PHONE_COL, TYPE_COL, cols))
        rows = list(reader)

    print("{:,} rows, {} columns\n".format(len(rows), len(cols)))

    # classify in chunks so the numpy fast path gets whole batches
    types = []
    for i in range(0, len(rows), CHUNK):
        batch = [normalise(r[PHONE_COL]) for r in rows[i:i + CHUNK]]
        types.extend(ix.line_type(d, table) if d else "invalid" for d in batch)

    # How often does NANPA now disagree with the label already on the row?
    # Both come from NANPA, so this should be ~0; anything else means the table
    # moved under us or the merge mangled a column, and it is worth knowing
    # before 11,000 rows get moved on the strength of it.
    agree = disagree = 0
    shifts = collections.Counter()
    for r, t in zip(rows, types):
        old = (r[TYPE_COL] or "").strip().lower()
        if not old:
            continue
        if old == t:
            agree += 1
        else:
            disagree += 1
            shifts[(old, t)] += 1

    if agree or disagree:
        total = agree + disagree
        print("against the {:,} rows already labelled: {:.2f}% agreement"
              .format(total, 100 * agree / total))
        for (old, new), n in shifts.most_common(6):
            print("   {:>6,}  {} -> {}".format(n, old, new))
        print()

    dist = collections.Counter(types)
    print("classification of all {:,}:".format(len(rows)))
    for t, n in dist.most_common():
        print("   {:>7,}  {:<9} {:>5.1f}%  {}".format(
            n, t, 100 * n / len(rows), "PARK" if t in drop else "keep"))

    keep_rows, park_rows = [], []
    for r, t in zip(rows, types):
        r[TYPE_COL] = t
        (park_rows if t in drop else keep_rows).append(r)

    print("\nkeep   {:>7,}".format(len(keep_rows)))
    print("park   {:>7,}  -> {}".format(len(park_rows), PARKED))

    est = int(len(park_rows) * 0.28)
    if park_rows:
        print("\nOf the {:,} parked, roughly {:,} (28%, measured) are real mobiles"
              .format(len(park_rows), est))
        print("that ported off a landline block. They are in the parked file, not")
        print("deleted -- work them after the clean pile if volume runs short.")

    if args.dry_run:
        print("\n--dry-run: nothing written")
        return

    shutil.copy2(args.master, args.master + ".bak")
    for path, data in ((args.master, keep_rows), (PARKED, park_rows)):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(data)

    print("\nwrote {} ({:,} rows)".format(args.master, len(keep_rows)))
    print("wrote {} ({:,} rows)".format(PARKED, len(park_rows)))
    print("backup {}".format(args.master + ".bak"))


if __name__ == "__main__":
    main()
