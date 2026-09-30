"""
Phase 2 migration — persist the state-license sub-fields.

The state-license adapters extract license_status / license_expiration_date /
license_type / license_issued_date, but they were dropping at insert because
LEAD_COLUMNS didn't include them. License expiration in particular is a real
ICP signal (a contractor whose license lapses in 30 days is in a very
different headspace than one good through 2028).

Idempotent — safe to re-run. Run while the server is NOT running.

    python -m scripts.migrate_phase2
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

NEW_COLUMNS = [
    ("license_status", "TEXT"),
    ("license_expiration_date", "TEXT"),
    ("license_type", "TEXT"),
    ("license_issued_date", "TEXT"),
]


def main() -> int:
    conn = sqlite3.connect(config.DB_PATH)
    existing = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    added, skipped = [], []
    for name, decl in NEW_COLUMNS:
        if name in existing:
            skipped.append(name)
            continue
        try:
            conn.execute(f"ALTER TABLE leads ADD COLUMN {name} {decl}")
            added.append(name)
        except sqlite3.OperationalError as e:
            if "duplicate column" in str(e).lower():
                skipped.append(name)
            else:
                raise
    conn.commit()

    cols = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    missing = [n for n, _ in NEW_COLUMNS if n not in cols]
    conn.close()

    print(f"Added:   {added or '(none)'}")
    print(f"Skipped: {skipped or '(none)'} (already present)")
    if missing:
        print(f"ERROR — still missing: {missing}")
        return 1
    print("phase2 migration ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
