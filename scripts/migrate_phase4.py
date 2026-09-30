"""
Phase 4 migration — add industry_class + residential_lean and backfill them.

Adds two nullable TEXT columns to the leads table, then runs
scripts.classify_industry.backfill() over every row. Idempotent — safe to
re-run (re-running just re-classifies with the current rules).

Run while the server is NOT running:

    python -m scripts.migrate_phase4
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from scripts.classify_industry import backfill

NEW_COLUMNS = [
    ("industry_class", "TEXT"),
    ("residential_lean", "TEXT"),
]


def main() -> int:
    conn = sqlite3.connect(config.DB_PATH)
    existing = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    added, skipped = [], []
    for name, decl in NEW_COLUMNS:
        if name in existing:
            skipped.append(name)
            continue
        conn.execute(f"ALTER TABLE leads ADD COLUMN {name} {decl}")
        added.append(name)
    conn.commit()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    conn.close()

    missing = [n for n, _ in NEW_COLUMNS if n not in cols]
    print(f"Added:   {added or '(none)'}")
    print(f"Skipped: {skipped or '(none)'} (already present)")
    if missing:
        print(f"ERROR — still missing: {missing}")
        return 1

    print("Backfilling classification...")
    stats = backfill()
    print(f"Scanned: {stats['scanned']} leads")
    print("industry_class:")
    for k in ("plumbing_pure", "plumbing_hybrid", "reject"):
        print(f"  {k:16s} {stats['industry'][k]}")
    print("residential_lean:")
    for k in ("residential", "commercial", "unknown"):
        print(f"  {k:12s} {stats['residential_lean'][k]}")
    print("phase4 migration ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
