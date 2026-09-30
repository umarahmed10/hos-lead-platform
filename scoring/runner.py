"""
Scoring runner — orchestrates reachability + signal + classifier on a
single lead and persists the result. Called after every insert_lead()
(see core/scheduler.py) and again after each enrichment stage (Phase 8+).
"""

from core import database
from scoring.classifier import classify_company
from scoring.franchise_blocklist import is_franchise
from scoring.reachability import score_reachability
from scoring.signal import score_signal

import config


def _determine_tier(reachability: int, signal: int, franchise: bool) -> str:
    # Franchises never get called. Otherwise a lead must earn A or B; anything
    # that earns neither is "skip". Tier C is disabled via its 9999 floor
    # (the C check below can never fire), so the old skip-floor that keyed off
    # TIER_C_REACHABILITY_MIN is gone — A/B are the only callable tiers.
    if franchise:
        return "skip"
    if reachability >= config.TIER_A_REACHABILITY_MIN and signal >= config.TIER_A_SIGNAL_MIN:
        return "A"
    if reachability >= config.TIER_B_REACHABILITY_MIN or signal >= config.TIER_B_SIGNAL_MIN:
        return "B"
    if reachability >= config.TIER_C_REACHABILITY_MIN:
        return "C"
    return "skip"


async def score_lead(lead_id: str, lead: dict) -> dict:
    """Runs all three scorers on `lead`, determines tier, persists to DB,
    and returns the lead dict updated with the new scoring fields."""
    reachability, r_breakdown = score_reachability(lead)
    signal, s_breakdown = score_signal(lead)
    classification = classify_company(lead)
    franchise = is_franchise(lead.get("company_name") or "")
    tier = _determine_tier(reachability, signal, franchise)

    import json
    update_fields = {
        "reachability_score": reachability,
        "signal_score": signal,
        "tier": tier,
        "score_breakdown": json.dumps({"reachability": r_breakdown, "signal": s_breakdown}),
        **classification,
    }

    await database.update_lead(lead_id, update_fields)

    lead = dict(lead)
    lead.update(update_fields)
    return lead
