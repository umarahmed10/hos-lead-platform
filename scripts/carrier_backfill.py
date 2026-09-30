"""
Carrier backfill for leads.db — tags line type, never deletes.

Phase 0 purged the per-lead carrier stage as "dead". This restores it as a
separate batch pass so it never blocks or slows the scrape: run it against
the DB whenever you want, stop it any time, re-run to resume.

    python scripts/carrier_backfill.py --limit 500
    python scripts/carrier_backfill.py --all

Landlines are TAGGED, not dropped — per the operating rule. phone_type
values written: mobile | landline | voip | toll_free | premium | invalid |
unknown.
"""

import argparse
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, r"C:\Users\umara\Desktop\hos\Tools\hos-carrier-lookup")

import config                                    # noqa: E402
from carrier import CarrierLookup, DIALABLE      # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--daily-limit", type=int, default=900)
    ap.add_argument("--db", default=config.DB_PATH)
    args = ap.parse_args()

    # The scraper holds this DB in WAL mode. busy_timeout makes every write
    # wait for a gap between its commits instead of dying on "database is
    # locked", so this can run DURING a live scrape.
    conn = sqlite3.connect(args.db, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=60000")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    for col in ("phone_carrier", "phone_region", "phone_dialable"):
        if col not in cols:
            for attempt in range(6):
                try:
                    conn.execute(f"ALTER TABLE leads ADD COLUMN {col} TEXT")
                    break
                except sqlite3.OperationalError as e:
                    if "locked" not in str(e) or attempt == 5:
                        raise
                    print(f"  waiting for write lock ({col}, try {attempt + 1})...")
                    time.sleep(5)
    conn.commit()

    q = """
        SELECT id, phone_normalized FROM leads
        WHERE phone_normalized IS NOT NULL AND phone_normalized != ''
          AND (phone_type IS NULL OR phone_type = '' OR phone_type = 'unknown')
    """
    if not args.all:
        q += f" LIMIT {args.limit}"
    rows = conn.execute(q).fetchall()
    if not rows:
        print("Nothing to backfill — every lead with a phone already has a type.")
        return

    print(f"Backfilling {len(rows):,} leads from {args.db}")
    cl = CarrierLookup(api_key=config.VERIPHONE_KEY, provider="veriphone",
                       daily_limit=args.daily_limit)

    counts: dict[str, int] = {}
    for i, row in enumerate(rows, 1):
        r = cl.lookup(row["phone_normalized"])
        counts[r.line_type] = counts.get(r.line_type, 0) + 1
        conn.execute(
            "UPDATE leads SET phone_type=?, phone_carrier=?, phone_region=?, "
            "phone_dialable=? WHERE id=?",
            (r.line_type, r.carrier, r.region,
             "yes" if r.line_type in DIALABLE else "no", row["id"]),
        )
        if i % 25 == 0:
            conn.commit()
            print(f"  {i:,}/{len(rows):,}  {cl.stats}")
        if cl.stats["quota_blocked"] > 5:
            print("  Daily quota exhausted — stopping. Re-run tomorrow; cache resumes.")
            break

    conn.commit()
    cl.flush()
    conn.close()

    print("\nLine types written:")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {k:12s} {v:>6,}")
    print(f"\nTiers: {cl.stats}")


if __name__ == "__main__":
    main()
