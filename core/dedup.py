"""
Dedup engine — bloom filter (fast path) + SQLite normalized-key index
(slow-path confirmation). Cross-source: a phone seen via Yelp blocks the
same phone coming in again via Angi, etc.

is_duplicate()/record()/normalize_phone()/normalize_company() are sync —
the bloom filter and the in-memory confirmed-key set are pure CPU, no I/O.
init() is async because it has to read existing rows from SQLite once
at startup to prime both structures.
"""

import re
from typing import Optional

from pybloom_live import ScalableBloomFilter

from core import database

_bloom: Optional[ScalableBloomFilter] = None
_confirmed_keys: set[str] = set()  # exact phone_normalized values, for slow-path confirm
_initialized = False

_COMPANY_SUFFIXES = {
    "llc", "inc", "co", "plumbing", "hvac", "heating", "cooling", "air",
    "services", "service", "and", "&",
    # flooring niche (2026-08-24) — so "Smith Flooring" == "Smith Floors"
    "flooring", "floors", "floor", "carpet", "carpets", "carpeting",
    "tile", "hardwood", "coverings", "covering", "interiors",
}


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


def normalize_company(raw: str) -> str:
    text = (raw or "").lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    words = [w for w in text.split() if w and w not in _COMPANY_SUFFIXES]
    return " ".join(words).strip()


def _dedup_key(phone_normalized: str, company_key: str) -> str:
    return f"{phone_normalized}|{company_key}"


async def init() -> None:
    """Loads existing phone_normalized + company_key values from SQLite
    into the bloom filter and the confirmed-keys set. Call once at startup."""
    global _bloom, _confirmed_keys, _initialized
    _bloom = ScalableBloomFilter(initial_capacity=1_000_000, error_rate=0.001)
    _confirmed_keys = set()

    conn = await database.get_conn()
    cur = await conn.execute(
        "SELECT phone_normalized, company_key FROM leads "
        "WHERE phone_normalized IS NOT NULL AND phone_normalized != ''"
    )
    rows = await cur.fetchall()
    for row in rows:
        phone_normalized, company_key = row[0], row[1] or ""
        key = _dedup_key(phone_normalized, company_key)
        _bloom.add(key)
        _confirmed_keys.add(key)

    _initialized = True


def is_duplicate(phone_normalized: str, company_key: str) -> bool:
    """
    Fast path: bloom filter membership check (O(1), may false-positive).
    Slow path: confirm against the in-memory confirmed-keys set (loaded
    from SQLite at init() + every record() call since).
    """
    global _bloom
    if _bloom is None:
        _bloom = ScalableBloomFilter(initial_capacity=1_000_000, error_rate=0.001)

    key = _dedup_key(phone_normalized, company_key)
    if key not in _bloom:
        return False
    # Bloom says "maybe" — confirm against the exact set to rule out false positives.
    return key in _confirmed_keys


def record(phone_normalized: str, company_key: str) -> None:
    global _bloom
    if _bloom is None:
        _bloom = ScalableBloomFilter(initial_capacity=1_000_000, error_rate=0.001)
    key = _dedup_key(phone_normalized, company_key)
    _bloom.add(key)
    _confirmed_keys.add(key)


# ── Cross-source matching + merge (Phase 3) ──────────────────────────────
# The same business shows up in BBB AND in a state-license extract. We merge
# rather than duplicate, using three keys in priority order:
#   1. phone_normalized exact
#   2. company_key  (suffix-stripped company name + "_" + state)
#   3. license_number exact
# company_key uses normalize_company() so "Slaughter Plumbing" (BBB) and
# "Slaughter Plumbing Service" (license) collapse to the same key.

def company_key(company_name: str, state: str) -> str:
    base = normalize_company(company_name).replace(" ", "")
    return f"{base}_{(state or '').lower()}"


def _is_state_source(source: str) -> bool:
    return str(source or "").startswith("state_license")


# Source-priority for conflicting (both-populated) fields.
_STATE_LICENSE_WINS = {
    "owner_first", "owner_last", "license_number", "license_issuer",
    "license_status", "license_expiration_date", "license_state",
    "license_confirmed", "designation",
}
_BBB_WINS = {
    "website", "years_in_business", "business_started_year", "bbb_rating",
    "bbb_accredited", "business_categories", "alternate_names",
    "secondary_phone", "fax_phone",
}
# Never overwritten by a merge (identity/audit columns).
_MERGE_SKIP = {"id", "created_at", "updated_at", "company_key", "all_sources"}


def _empty(v) -> bool:
    return v is None or v == "" or v == 0


async def _ensure_indexes() -> None:
    conn = await database.get_conn()
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_company_key ON leads(company_key)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_license_number ON leads(license_number)")


async def find_existing_id(lead: dict) -> Optional[str]:
    """Return the id of an existing lead matching this one on phone, then
    company_key, then license_number — or None."""
    conn = await database.get_conn()
    phone = lead.get("phone_normalized") or ""
    ckey = lead.get("company_key") or ""
    lic = lead.get("license_number") or ""

    if phone:
        cur = await conn.execute(
            "SELECT id FROM leads WHERE phone_normalized = ? LIMIT 1", (phone,)
        )
        r = await cur.fetchone()
        if r:
            return r[0]
    if ckey:
        cur = await conn.execute(
            "SELECT id FROM leads WHERE company_key = ? LIMIT 1", (ckey,)
        )
        r = await cur.fetchone()
        if r:
            return r[0]
    if lic:
        cur = await conn.execute(
            "SELECT id FROM leads WHERE license_number = ? AND license_number != '' LIMIT 1",
            (lic,),
        )
        r = await cur.fetchone()
        if r:
            return r[0]
    return None


def compute_merge(existing: dict, new: dict) -> dict:
    """Return the dict of column updates to apply to `existing` after folding
    in `new`. Empty existing fields fill from new; conflicts resolve by
    source priority; all_sources is unioned."""
    updates: dict = {}
    new_is_state = _is_state_source(new.get("primary_source"))

    for k, v in new.items():
        if k in _MERGE_SKIP or k not in database.LEAD_COLUMNS:
            continue
        if _empty(v):
            continue
        ev = existing.get(k)
        if _empty(ev):
            updates[k] = v
            continue
        # both populated -> source priority
        if k in _STATE_LICENSE_WINS and new_is_state:
            updates[k] = v
        elif k in _BBB_WINS and not new_is_state:
            updates[k] = v
        elif k in ("address", "city", "zip", "phone_biz", "phone_normalized"):
            # location/phone: keep existing (BBB-first); only fill if empty,
            # already handled above. Nothing to do when both present.
            pass

    # union all_sources
    try:
        import json
        cur = json.loads(existing.get("all_sources") or "[]")
    except Exception:
        cur = []
    new_src = new.get("primary_source")
    if new_src and new_src not in cur:
        cur.append(new_src)
        import json as _j
        updates["all_sources"] = _j.dumps(cur)

    return updates


async def merge_into(existing_id: str, new: dict) -> dict:
    """Fetch the existing lead, merge `new` into it, persist the updates,
    and return the dict of applied updates."""
    existing = await database.get_lead(existing_id)
    if existing is None:
        return {}
    updates = compute_merge(existing, new)
    if updates:
        await database.update_lead(existing_id, updates)
    return updates
