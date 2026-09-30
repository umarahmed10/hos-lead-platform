"""
Phase 3 cross-source merge test.

Scenario from the build prompt: a BBB record and a state-license record for
the same business (names differ — "Slaughter Plumbing" vs "Slaughter Plumbing
Service") must collapse to ONE merged lead that carries the BBB website AND
the license number AND the owner names from the license record.

Runs against an isolated temp DB so the real leads.db is never touched.

    python -m scripts.test_dedup
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Point the app at a throwaway DB BEFORE importing config/database.
_TMP = tempfile.mkdtemp(prefix="hos_dedup_test_")
os.environ["DATA_DIR"] = _TMP

from core import database, dedup  # noqa: E402


def _bbb_lead() -> dict:
    company, state = "Slaughter Plumbing", "FL"
    return {
        "company_name": company,
        "state": state,
        "phone_biz": "(727) 596-5663",
        "phone_normalized": dedup.normalize_phone("(727) 596-5663"),
        "website": "slaughterplumbing.com",
        "primary_source": "bbb",
        "all_sources": '["bbb"]',
        "company_key": dedup.company_key(company, state),
        "pipeline_stage": "collected",
    }


def _license_lead() -> dict:
    company, state = "Slaughter Plumbing Service", "FL"
    return {
        "company_name": company,
        "state": state,
        "phone_normalized": "",
        "license_number": "CFC1234567",
        "license_state": state,
        "license_confirmed": 1,
        "owner_first": "Paul",
        "owner_last": "Jewell",
        "primary_source": "state_license_FL",
        "all_sources": '["state_license_FL"]',
        "company_key": dedup.company_key(company, state),
        "pipeline_stage": "collected",
    }


async def _ingest(lead: dict) -> str:
    """Mirror of scheduler._insert_lead's dedup path."""
    existing_id = await dedup.find_existing_id(lead)
    if existing_id:
        await dedup.merge_into(existing_id, lead)
        return "merged"
    await database.insert_lead(lead)
    return "inserted"


async def main() -> int:
    await dedup._ensure_indexes()

    r1 = await _ingest(_bbb_lead())
    r2 = await _ingest(_license_lead())
    await database.flush()
    print(f"ingest BBB:     {r1}")
    print(f"ingest license: {r2}")

    count = await database.count_leads()
    conn = await database.get_conn()
    cur = await conn.execute("SELECT COUNT(*) FROM leads")
    db_count = (await cur.fetchone())[0]

    cur = await conn.execute("SELECT * FROM leads LIMIT 1")
    row = await cur.fetchone()
    merged = dict(row) if row else {}

    checks = {
        "exactly 1 record": db_count == 1,
        "has website (BBB)": (merged.get("website") or "") != "",
        "has license_number (state)": (merged.get("license_number") or "") == "CFC1234567",
        "has owner_first (state)": (merged.get("owner_first") or "") == "Paul",
        "has owner_last (state)": (merged.get("owner_last") or "") == "Jewell",
        "merged both sources": set(__import__("json").loads(merged.get("all_sources") or "[]"))
        == {"bbb", "state_license_FL"},
    }
    print(f"\nrecord count: {db_count}  (in-memory counter: {count})")
    print(f"merged company_name: {merged.get('company_name')!r}")
    print(f"merged website={merged.get('website')!r} license={merged.get('license_number')!r} "
          f"owner={merged.get('owner_first')!r} {merged.get('owner_last')!r}")
    print(f"all_sources={merged.get('all_sources')!r}")
    print()
    failures = 0
    for label, ok in checks.items():
        print(f"[{'PASS' if ok else 'FAIL'}] {label}")
        failures += 0 if ok else 1

    await database.close_conn()
    print(f"\n{len(checks) - failures}/{len(checks)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
