"""
Phase 1f migration — add the 10 new BBB profile columns to the leads table.

Idempotent: each ADD COLUMN is wrapped so a re-run (or a fresh DB that already
has the column) is a no-op. Safe to run repeatedly. Run while the server is
NOT running.

    python -m scripts.migrate_phase1
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

# column name -> SQL type/default
NEW_COLUMNS = [
    ("bbb_accredited", "INTEGER DEFAULT 0"),
    ("bbb_rating", "TEXT"),
    ("years_in_business", "INTEGER"),
    ("business_started_year", "INTEGER"),
    ("license_number", "TEXT"),
    ("license_issuer", "TEXT"),
    ("secondary_phone", "TEXT"),
    ("fax_phone", "TEXT"),
    ("alternate_names", "TEXT"),
    ("business_categories", "TEXT"),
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
    print("migration ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
