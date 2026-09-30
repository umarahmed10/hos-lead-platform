"""
Classify every lead's phone as mobile / landline / voip using the NANPA
central-office assignment table. Free, offline after the table is built,
no quota — runs over the entire lead list in seconds.

    python scripts/nanpa_classify.py            # classify everything
    python scripts/nanpa_classify.py --validate # score against paid labels first

Writes phone_type + phone_carrier_type_source. Landlines are TAGGED, never
deleted — filtering is an export decision.
"""

import argparse
import collections
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, r"C:\Users\umara\Desktop\hos\Tools\hos-carrier-lookup")

import config          # noqa: E402
import nanpa           # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--validate", action="store_true",
                    help="score against rows already labelled by a paid provider")
    args = ap.parse_args()

    table = nanpa.load_table()
    if not table:
        print("No NANPA table. Build it first (nanpa.build_table).")
        return
    print(f"NANPA table: {len(table):,} assignment blocks")

    conn = sqlite3.connect(args.db, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000")
    conn.row_factory = sqlite3.Row

    cols = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    if "phone_type_source" not in cols:
        conn.execute("ALTER TABLE leads ADD COLUMN phone_type_source TEXT")
        conn.commit()

    # ── Validation against the provider-labelled rows ──────────────────
    if args.validate:
        rows = conn.execute(
            "SELECT phone_normalized, phone_type FROM leads "
            "WHERE phone_type IS NOT NULL AND phone_type!='' "
            "AND (phone_type_source IS NULL OR phone_type_source!='nanpa') "
            "AND length(phone_normalized)=10"
        ).fetchall()
        if not rows:
            print("No provider-labelled rows to validate against.")
        else:
            res = nanpa.validate([(r[0], r[1]) for r in rows], table)
            print(f"\nValidation vs {res['scored']:,} provider-labelled numbers")
            print(f"  mobile / not-mobile accuracy: {100*res['accuracy']:.1f}%")
            for k, v in sorted(res["confusion"].items(), key=lambda x: -x[1]):
                print(f"    {k:26s} {v:>5,}")
            print()

    # ── Classify everything ────────────────────────────────────────────
    rows = conn.execute(
        "SELECT id, phone_normalized FROM leads WHERE length(phone_normalized)=10"
    ).fetchall()
    print(f"Classifying {len(rows):,} leads...")

    counts: collections.Counter = collections.Counter()
    t0 = time.time()
    updates = []
    for r in rows:
        lt = nanpa.line_type(r["phone_normalized"], table)
        counts[lt] += 1
        updates.append((lt, "nanpa", r["id"]))

    conn.executemany(
        "UPDATE leads SET phone_type=?, phone_type_source=? WHERE id=?", updates)
    conn.commit()
    conn.close()

    total = sum(counts.values())
    print(f"Done in {time.time()-t0:.1f}s\n")
    for k, v in counts.most_common():
        print(f"  {k:10s} {v:>7,}  {100*v/total:.1f}%")
    mob = counts.get("mobile", 0)
    print(f"\n  {mob:,} mobile numbers — dial these first "
          f"({100*mob/total:.0f}% of the list).")


if __name__ == "__main__":
    main()
