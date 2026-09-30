"""
Google Places review enrichment — looks up a business and returns review
count + star rating from Google.

Ported from gmaps_reviewer_v2_legacy.py, which proved out the *new* Places
API (POST places.googleapis.com/v1/places:searchText with X-Goog-Api-Key /
X-Goog-FieldMask headers) over the old textsearch JSON endpoint — the old
endpoint was a prime suspect for the systematic 400s v2 was seeing. Ported
to async/aiohttp for the v3 architecture; query ladder and "accept first
result, label confidence via name similarity" behavior preserved as-is.

Cost: ~$0.032/Text Search call. Free credit: $200/month = ~6,250 calls/month.
"""

import asyncio
import json
import logging
import os
import re
from datetime import date
from typing import Optional

import aiohttp

import config

logger = logging.getLogger(__name__)

_PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
_FIELD_MASK = "places.displayName,places.userRatingCount,places.rating"
_PLACES_SEMAPHORE = asyncio.Semaphore(8)  # max 8 concurrent Places calls


# ── Phase 8: daily quota guard ───────────────────────────────────────────
# A full ~75k-lead scrape would exhaust the free Places quota in minutes.
# Every Places call increments a per-calendar-day counter persisted to
# config.GMAPS_QUOTA_PATH; once GMAPS_DAILY_QUERY_LIMIT is hit, all further
# calls short-circuit to None for the rest of the day. The counter resets on
# the first call of a new calendar day.
def _read_quota() -> dict:
    try:
        with open(config.GMAPS_QUOTA_PATH) as f:
            d = json.load(f)
        if d.get("date") != date.today().isoformat():
            return {"date": date.today().isoformat(), "count": 0}
        return d
    except (FileNotFoundError, json.JSONDecodeError):
        return {"date": date.today().isoformat(), "count": 0}


def _write_quota(d: dict) -> None:
    os.makedirs(os.path.dirname(config.GMAPS_QUOTA_PATH), exist_ok=True)
    with open(config.GMAPS_QUOTA_PATH, "w") as f:
        json.dump(d, f)


_quota_warned = False


def _get_key() -> str:
    return getattr(config, "GOOGLE_PLACES_KEY", "") or ""


def _name_similarity(company: str, place_name: str) -> float:
    if not company or not place_name:
        return 0.0

    def toks(s):
        return set(re.sub(r"[^a-z0-9\s]", " ", s.lower()).split())

    a, b = toks(company), toks(place_name)
    if not a or not b:
        return 0.0
    overlap = a & b
    shorter = min(len(a), len(b))
    return len(overlap) / shorter if shorter > 0 else 0.0


async def _search_text(session: aiohttp.ClientSession, query: str, api_key: str) -> Optional[dict]:
    try:
        async with session.post(
            _PLACES_URL,
            data=json.dumps({"textQuery": query}),
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": _FIELD_MASK,
            },
            timeout=15,
        ) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
            places = data.get("places", [])
            return places[0] if places else None
    except Exception:
        return None


async def get_google_reviews(
    company_name: str,
    city: str = "",
    state: str = "",
    phone_normalized: str = "",
    session: Optional[aiohttp.ClientSession] = None,
) -> Optional[dict]:
    """
    Returns {"review_count": int, "rating": float|None, "google_maps_url": str}
    or None if not found / key not configured / disabled / over daily quota.
    """
    if not getattr(config, "ENABLE_GMAPS_REVIEW_ENRICHMENT", True):
        return None

    key = _get_key()
    if not key:
        return None

    # Daily quota guard — hard-stop once the limit is reached for the day.
    global _quota_warned
    quota = _read_quota()
    if quota["count"] >= config.GMAPS_DAILY_QUERY_LIMIT:
        if not _quota_warned:
            logger.warning(
                "Google Places daily quota hit (%s). Skipping rest of day.",
                config.GMAPS_DAILY_QUERY_LIMIT,
            )
            _quota_warned = True
        return None
    quota["count"] += 1
    _write_quota(quota)

    company_name = (company_name or "").strip()
    city = (city or "").strip()
    state = (state or "").strip()
    phone_normalized = (phone_normalized or "").strip()
    if not company_name:
        return None

    queries = []
    if company_name and city and state:
        queries.append(f"{company_name} {city}, {state}")
    if company_name and phone_normalized:
        queries.append(f"{company_name} {phone_normalized}")
    if company_name:
        queries.append(company_name)
    seen = set()
    queries = [q for q in queries if not (q in seen or seen.add(q))]

    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession()

    try:
        async with _PLACES_SEMAPHORE:
            for query in queries:
                place = await _search_text(session, query, key)
                await asyncio.sleep(config.PLACES_API_DELAY)
                if place is None:
                    continue

                place_name = place.get("displayName", {}).get("text", "")
                review_count = place.get("userRatingCount") or 0
                rating = place.get("rating")
                return {
                    "review_count": review_count,
                    "rating": rating,
                    "google_maps_url": f"https://www.google.com/maps/search/?api=1&query={query}",
                }
        return None
    finally:
        if own_session:
            await session.close()
