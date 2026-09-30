"""
Enrichment runner — orchestrates per-lead enrichment and re-scores after.
Post-Phase-0 this is intentionally lean: Google Places (reviews/rating) +
website intelligence (signals + best-effort owner name), then score. The
blocked/dead sources (carrier lookup, people search, DuckDuckGo, deep
website phone, intent detection) were purged; state-license data now enters
as its own collection agents (agents/state_licenses/*, Phase 2), merged via
the dedup layer rather than fetched per-lead here.
"""

from typing import Optional

import aiohttp

import config
from core import database
from enrichment.website_intelligence import analyze_website
from scoring.franchise_blocklist import is_franchise
from scoring.runner import score_lead

# One shared HTTP session for all website-intel fetches instead of building
# (and tearing down) a fresh connector per lead — connection reuse + DNS
# cache across thousands of contractor sites.
_http_session: Optional[aiohttp.ClientSession] = None


async def get_http_session() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        _http_session = aiohttp.ClientSession()
    return _http_session


async def close_http_session() -> None:
    global _http_session
    if _http_session is not None and not _http_session.closed:
        await _http_session.close()
        _http_session = None


async def enrich_lead(lead_id: str, lead: dict) -> dict:
    """Per-lead enrichment, post-purge: only the two stages that actually
    produce data — Google Places (reviews/rating) and website intelligence
    (hiring/financing/booking/membership/classification + best-effort owner
    name) — then re-score. The dead carrier / people-search / DDG / state-
    license / intent stages were removed in the Phase 0 purge (state licenses
    return as their own collection agents in Phase 2)."""
    updates: dict = {}

    # Stage 1: Google Places review count + rating. Cost guard — only query
    # Places for leads worth enriching: have a real phone, aren't a known
    # franchise, and have a key configured.
    if (
        config.GOOGLE_PLACES_KEY
        and lead.get("phone_normalized")
        and not is_franchise(lead.get("company_name", ""))
    ):
        try:
            from enrichment.google_places import get_google_reviews

            goog = await get_google_reviews(
                company_name=lead.get("company_name", ""),
                city=lead.get("city", ""),
                state=lead.get("state", ""),
                phone_normalized=lead.get("phone_normalized", ""),
            )
            if goog:
                updates["review_count_google"] = goog["review_count"]
                updates["google_rating"] = goog["rating"]
                if goog["google_maps_url"] and not lead.get("google_maps_url"):
                    updates["google_maps_url"] = goog["google_maps_url"]
                best = max(
                    goog["review_count"] or 0,
                    lead.get("review_count_yelp") or 0,
                    lead.get("review_count_bbb") or 0,
                )
                if best > 0:
                    updates["review_count_best"] = best
        except Exception:
            pass

    # Stage 2: website intelligence (and best-effort owner extraction).
    website = lead.get("website")
    if website:
        session = await get_http_session()
        web_intel = await analyze_website(website, session)
        # A homepage owner guess must never overwrite an owner we already
        # have from a higher-confidence source (BBB principal contact).
        if lead.get("owner_first"):
            for k in ("owner_first", "owner_last", "designation"):
                web_intel.pop(k, None)
        updates.update(web_intel)

    if updates:
        await database.update_lead(lead_id, updates)
        lead = dict(lead)
        lead.update(updates)

    lead = await score_lead(lead_id, lead)

    await database.update_lead(lead_id, {"pipeline_stage": "enriched"})
    lead["pipeline_stage"] = "enriched"
    return lead
