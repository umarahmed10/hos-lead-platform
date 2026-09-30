# -*- coding: utf-8 -*-
"""Collapse the sweep output to one row per phone, keeping the first sighting.

Only needed for files written before fast_sweep re-seeded itself from its own
output; new runs stay unique on their own. Harmless to run either way.

    python -m scripts.dedupe_csv [path]
"""
import csv
import os
import re
import shutil
import sys

DEFAULT = os.path.join("data", "out", "fast_sweep_leads.csv")


def main(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        seen, out = set(), []
        for row in reader:
            digits = re.sub(r"\D", "", row.get("phone_biz") or "")[-10:]
            if len(digits) != 10 or digits in seen:
                continue
            seen.add(digits)
            out.append(row)

    shutil.copy2(path, path + ".bak")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    print("{} -> {} unique rows (backup at {}.bak)".format(path, len(out), path))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
