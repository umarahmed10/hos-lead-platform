"""
One-time migration: data/leads.json (v2 format, 11,638 leads as of
2026-06-22) -> data/leads.db (v3 SQLite schema).

v2 field -> v3 column mapping (confirmed against the actual file):
  Company        -> company_name
  First Name     -> owner_first
  Last Name      -> owner_last
  Designation    -> designation
  Phone Number    -> phone_biz (+ phone_normalized derived)
  Website        -> website
  City / State    -> city / state
  Street Address -> address
  BBB URL        -> bbb_url
  Google Maps Link -> google_maps_url
  Reviews        -> review_count_bbb + review_count_best
  Rating         -> (not in v3 schema, dropped)
  _slug          -> (not stored — was a dedup key, superseded by company_key)
  _niche         -> (not in v3 schema — niche/junk filtering moves to scoring/classifier.py)

NEVER reads or writes data/leads.json in place — read-only source.
Run with: python migrate_v2.py
"""

import asyncio
import json
import re
import sys

from core import database, dedup
from core.npa_timezone import get_call_window
from scoring.runner import score_lead

V2_PATH = "data/leads.json"


def _normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else ""


def _company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _coerce_review_count(raw) -> "int | None":
    """v2's Reviews field is int when known, but '' (empty string) for
    leads whose review check never completed — not None. Both must
    become a real None so scoring's int comparisons don't blow up."""
    if isinstance(raw, int):
        return raw
    return None


def _map_v2_lead(v2_lead: dict) -> dict:
    phone_biz = v2_lead.get("Phone Number", "") or ""
    phone_normalized = _normalize_phone(phone_biz)
    review_count = _coerce_review_count(v2_lead.get("Reviews"))

    return {
        "company_name": v2_lead.get("Company", "") or "",
        "owner_first": v2_lead.get("First Name", "") or "",
        "owner_last": v2_lead.get("Last Name", "") or "",
        "designation": v2_lead.get("Designation", "") or "",
        "phone_biz": phone_biz,
        "phone_normalized": phone_normalized,
        "address": v2_lead.get("Street Address", "") or "",
        "city": v2_lead.get("City", "") or "",
        "state": v2_lead.get("State", "") or "",
        "website": v2_lead.get("Website", "") or "",
        "bbb_url": v2_lead.get("BBB URL", "") or "",
        "google_maps_url": v2_lead.get("Google Maps Link", "") or "",
        "review_count_bbb": review_count,
        "review_count_best": review_count,
        "primary_source": "bbb",
        "all_sources": json.dumps(["bbb"]),
        "call_at_ist": get_call_window(phone_normalized) if phone_normalized else "",
        "pipeline_stage": "collected",
        "company_key": _company_key(v2_lead.get("Company", "")),
    }


async def migrate() -> dict:
    await database.get_conn()
    await dedup.init()

    with open(V2_PATH, "r", encoding="utf-8") as f:
        v2_leads = json.load(f)

    total_in_v2 = len(v2_leads)
    already_in_db = 0
    newly_inserted = 0
    failed = 0

    conn = await database.get_conn()

    for v2_lead in v2_leads:
        try:
            lead = _map_v2_lead(v2_lead)
            if not lead["company_name"]:
                failed += 1
                continue

            if lead["phone_normalized"]:
                if dedup.is_duplicate(lead["phone_normalized"], lead["company_key"]):
                    already_in_db += 1
                    continue
            else:
                # Phoneless leads never enter the bloom filter (dedup.py
                # keys on phone+company), so check company_key directly —
                # otherwise re-running this script duplicates every
                # phoneless v2 lead on each pass.
                cur = await conn.execute(
                    "SELECT 1 FROM leads WHERE company_key = ? AND primary_source = 'bbb' LIMIT 1",
                    (lead["company_key"],),
                )
                if await cur.fetchone():
                    already_in_db += 1
                    continue

            lead_id = await database.insert_lead(lead)
            if lead["phone_normalized"]:
                dedup.record(lead["phone_normalized"], lead["company_key"])

            await score_lead(lead_id, lead)
            newly_inserted += 1
        except Exception as e:
            print(f"  failed to migrate '{v2_lead.get('Company', '?')}': {e}", file=sys.stderr)
            failed += 1

    await database.close_conn()

    return {
        "total_in_v2": total_in_v2,
        "already_in_db": already_in_db,
        "newly_inserted": newly_inserted,
        "failed": failed,
    }


if __name__ == "__main__":
    result = asyncio.run(migrate())
    print("Migration complete:")
    for k, v in result.items():
        print(f"  {k}: {v}")
