# -*- coding: utf-8 -*-
"""Flush the run's state to files that survive the session.

A cloud sandbox is ephemeral. The scrape is long enough that assuming the
process lives to the end is how you lose sixteen hours of work, so this dumps
everything needed to resume or to hand off:

    data/out/leads_<ts>.csv       leads collected that are NOT in the corpus
    data/bbb_targets_done.txt     the resume ledger (overwritten, cumulative)
    data/out/run_report.md        counts worth reading before the next step

Call it every ~30 minutes and commit the result. Re-running the scraper after
a restart reads bbb_targets_done.txt and skips straight to where it stopped.

Run from the repo root:  python -m scripts.checkpoint
"""
import collections
import csv
import datetime as dt
import gzip
import hashlib
import os
import re
import sqlite3

DB = os.path.join("data", "leads.db")
OUT_DIR = os.path.join("data", "out")
SEED = os.path.join("data", "dedupe_seed.txt.gz")
DONE = os.path.join("data", "bbb_targets_done.txt")

# What the cold-call sheet actually consumes. Owner name is included because
# it is free when the profile exposes it -- it is never worth an extra request.
COLUMNS = [
    "company_name", "phone_biz", "city", "state", "call_at_ist",
    "owner_first", "owner_last", "business_categories", "website",
    "bbb_url", "bbb_accredited", "years_in_business", "address", "zip",
]


def load_seed():
    if not os.path.exists(SEED):
        return set()
    with gzip.open(SEED, "rt") as f:
        return set(f.read().split())


def key(prefix, value):
    return prefix + ":" + hashlib.sha256(value.encode()).hexdigest()[:16]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    seed = load_seed()

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT " + ", ".join(COLUMNS) + ", phone_normalized, company_key FROM leads"
    ).fetchall()

    fresh, dupes, no_phone = [], 0, 0
    for r in rows:
        digits = re.sub(r"\D", "", str(r["phone_normalized"] or r["phone_biz"] or ""))[-10:]
        if len(digits) != 10:
            no_phone += 1
            continue
        if key("p", digits) in seed:
            dupes += 1
            continue
        fresh.append(r)

    csv_path = os.path.join(OUT_DIR, "leads_" + ts + ".csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for r in fresh:
            w.writerow([r[c] if r[c] is not None else "" for c in COLUMNS])

    # The authoritative resume ledger is the text file the agent appends to;
    # the targets_done table is a secondary record that in practice holds only
    # a stub. Union both so a checkpoint can never shrink the ledger.
    done = set()
    if os.path.exists(DONE):
        with open(DONE, encoding="utf-8") as f:
            done.update(line.strip() for line in f if line.strip())
    try:
        for (target,) in conn.execute(
            "SELECT target FROM targets_done WHERE source = 'bbb'"
        ):
            if target:
                done.add(str(target).strip())
    except sqlite3.OperationalError:
        pass
    with open(DONE, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(done)) + "\n")

    by_state = collections.Counter(r["state"] for r in fresh)
    tz = collections.Counter(r["call_at_ist"] for r in fresh)
    report = [
        "# Checkpoint " + ts,
        "",
        "- rows in db            {:,}".format(len(rows)),
        "- net-new vs corpus     {:,}".format(len(fresh)),
        "- already in corpus     {:,}".format(dupes),
        "- dropped, no phone     {:,}".format(no_phone),
        "- targets completed     {:,}".format(len(done)),
        "- states                {}".format(len(by_state)),
        "",
        "## Top states",
    ] + ["- {}  {:,}".format(s, n) for s, n in by_state.most_common(15)] + [
        "",
        "## Call windows (IST)",
    ] + ["- {}  {:,}".format(w or "unset", n) for w, n in tz.most_common()] + [
        "",
        "Export: `" + csv_path + "`",
    ]
    with open(os.path.join(OUT_DIR, "run_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    print("\n".join(report[:8]))
    print("\nwrote " + csv_path)


if __name__ == "__main__":
    main()
