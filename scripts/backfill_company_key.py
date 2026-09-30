"""
Backfill company_key on existing leads (Phase 3 follow-up).

Phase 3 unified company_key to the suffix-stripped form
(core.dedup.company_key = normalize_company(name) + "_" + state). Rows that
predate that change carry the old format and won't merge correctly with new
state-license inserts. This recomputes the key for every lead and updates
only the rows whose key actually changed.

Plain sqlite3 (no aiosqlite — it hangs as a standalone 2nd connection here).
Run while the server is NOT running.

    python -m scripts.backfill_company_key
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core.dedup import company_key


def main() -> int:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, company_name, state, company_key FROM leads"
    ).fetchall()
    total = len(rows)
    print(f"Scanning {total:,} leads…", flush=True)

    updates = []
    for r in rows:
        new_key = company_key(r["company_name"] or "", r["state"] or "")
        if new_key != (r["company_key"] or ""):
            updates.append((new_key, r["id"]))

    conn.executemany("UPDATE leads SET company_key = ? WHERE id = ?", updates)
    conn.commit()
    conn.close()

    print(f"Stale keys found: {len(updates):,}")
    print(f"Rows updated:     {len(updates):,}")
    print(f"Already current:  {total - len(updates):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
