"""
Phase 4b migration — add plumbing_primacy + tighten hybrid classification.

Adds a nullable INT (0/1) column `plumbing_primacy` to the leads table, then
re-runs scripts.classify_industry.backfill(). The updated classifier demotes
HVAC-first shops (plumbing keyword present but NOT the first trade word in the
name, e.g. "Tongs Air Conditioning Heating Plumbing") from 'plumbing_hybrid'
to 'reject'. Idempotent — safe to re-run.

Run while the server is NOT running:

    python -m scripts.migrate_phase4b
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from scripts.classify_industry import backfill

NEW_COLUMNS = [
    ("plumbing_primacy", "INTEGER DEFAULT 0"),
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

    # Snapshot the previous industry_class so we can report exactly which rows
    # flipped hybrid -> reject in this run.
    prev = {r[0]: r[1] for r in conn.execute(
        "SELECT id, industry_class FROM leads"
    )}
    conn.close()

    cols = {r[1] for r in sqlite3.connect(config.DB_PATH).execute(
        "PRAGMA table_info(leads)"
    )}
    missing = [n for n, _ in NEW_COLUMNS if n not in cols]
    print(f"Added:   {added or '(none)'}")
    print(f"Skipped: {skipped or '(none)'} (already present)")
    if missing:
        print(f"ERROR — still missing: {missing}")
        return 1

    print("Backfilling classification (with primacy demotion)...")
    stats = backfill()
    print(f"Scanned: {stats['scanned']} leads")
    print("industry_class:")
    for k in ("plumbing_pure", "plumbing_hybrid", "reject"):
        print(f"  {k:16s} {stats['industry'][k]}")

    demoted_ids = set(stats["demoted_ids"])
    # Of the demoted rows, which were hybrid BEFORE this run?
    flipped = [i for i in demoted_ids if prev.get(i) == "plumbing_hybrid"]
    print(f"\nHVAC-first hybrids demoted -> reject: {len(demoted_ids)} "
          f"({len(flipped)} were 'plumbing_hybrid' before this run)")

    # Top 20 demoted by review_count_best (most Google presence = worth spot-check)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    placeholders = ",".join("?" * len(demoted_ids)) if demoted_ids else "''"
    top = conn.execute(
        f"SELECT company_name, COALESCE(review_count_best,0) AS rc, state "
        f"FROM leads WHERE id IN ({placeholders}) "
        f"ORDER BY rc DESC LIMIT 20",
        tuple(demoted_ids),
    ).fetchall() if demoted_ids else []
    conn.close()

    print("\nTop 20 demoted names by review count (spot-check these):")
    for r in top:
        print(f"  {r['rc']:5d} reviews  {r['company_name'][:50]:50s} {r['state'] or ''}")

    print("\nphase4b migration ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
