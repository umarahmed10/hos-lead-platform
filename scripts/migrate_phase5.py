"""
Phase 5 migration — phone-type verification fields (IPQS line lookup).

Adds five nullable columns to the leads table. Idempotent: only ALTERs
columns that don't exist yet, and NEVER overwrites existing values (no
backfill here — population happens in scripts/verify_phones.py).

    phone_type_verified   TEXT     'mobile'|'landline'|'voip'|'toll_free'|'invalid'|NULL
    phone_carrier         TEXT     carrier name
    phone_verified_at     TEXT     ISO datetime of the lookup
    phone_risk_score      INTEGER  IPQS risk score 0-100
    phone_verify_source   TEXT     provider tag, e.g. 'ipqs'

Run while the server is NOT running:

    python -m scripts.migrate_phase5
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

NEW_COLUMNS = [
    ("phone_type_verified", "TEXT"),
    ("phone_carrier", "TEXT"),
    ("phone_verified_at", "TEXT"),
    ("phone_risk_score", "INTEGER"),
    ("phone_verify_source", "TEXT"),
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
    print("phase5 migration ok (no backfill — run scripts.verify_phones)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
