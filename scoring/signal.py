"""
Signal scorer — SECONDARY buying-intent score. Exact point table from
CLAUDE.md "Scoring Models".
"""

import json
from typing import Tuple

from scoring.franchise_blocklist import is_franchise

_OWNER_DESIGNATIONS = {"owner", "owner/rme", "owner/member", "owner/manager"}
_PLACEHOLDER_DOMAINS = ("bbbmarketplacetrust", "facebook.com")


def score_signal(lead: dict) -> Tuple[int, dict]:
    breakdown: dict = {}
    score = 0

    if lead.get("is_lsa") == 1:
        score += 20
        breakdown["lsa_badge"] = 20

    if lead.get("on_angi") == 1 or lead.get("on_thumbtack") == 1:
        score += 18
        breakdown["on_angi_or_thumbtack"] = 18

    if lead.get("is_running_ads") == 1:
        score += 10
        breakdown["running_ads"] = 10

    if lead.get("website_has_financing") == 1:
        score += 10
        breakdown["has_financing"] = 10

    if lead.get("website_has_booking") == 1:
        score += 8
        breakdown["has_booking"] = 8

    if lead.get("website_has_membership") == 1:
        score += 8
        breakdown["has_membership"] = 8

    # ICP sweet spot: established but still owner-operated.
    review_count = lead.get("review_count_best")
    if review_count is not None:
        if 15 <= review_count <= 50:
            score += 12
            breakdown["reviews_sweet_spot_15_50"] = 12
        elif 51 <= review_count <= 150:
            score += 8
            breakdown["reviews_established_51_150"] = 8
        elif 1 <= review_count < 15:
            score += 4
            breakdown["reviews_new_1_15"] = 4

    if lead.get("review_count_google") and lead["review_count_google"] > 0:
        score += 5
        breakdown["has_google_maps"] = 5

    website = lead.get("website")
    if website and not any(d in website.lower() for d in _PLACEHOLDER_DOMAINS):
        score += 8
        breakdown["real_website"] = 8

    designation = (lead.get("designation") or "").lower()
    if designation in _OWNER_DESIGNATIONS:
        score += 7
        breakdown["designation_is_owner"] = 7

    try:
        all_sources = json.loads(lead.get("all_sources") or "[]")
    except (TypeError, ValueError):
        all_sources = []
    if len(all_sources) >= 3:
        score += 4
        breakdown["found_on_3plus_directories"] = 4

    if review_count is not None and review_count > 200:
        score -= 15
        breakdown["too_many_reviews"] = -15

    google_rating = lead.get("google_rating")
    if google_rating is not None:
        if google_rating >= 4.5:
            score += 12
            breakdown["google_rating_excellent"] = 12
        elif google_rating >= 4.0:
            score += 7
            breakdown["google_rating_good"] = 7
        elif google_rating >= 3.5:
            score += 2
            breakdown["google_rating_ok"] = 2
        elif google_rating < 3.0:
            score -= 12
            breakdown["google_rating_bad"] = -12

    if is_franchise(lead.get("company_name") or ""):
        score -= 30
        breakdown["franchise"] = -30

    return score, breakdown
