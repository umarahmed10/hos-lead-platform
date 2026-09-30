"""
Reachability scorer — PRIMARY ranking score, clamped to 0-100. Probability
that a rep can reach a decision-maker.

Phase 5 rebuild (2026-06-28): the signal set is rebuilt around what Phases 1-4
actually populate at scale — BBB accreditation, license_number,
license_expiration_date, years_in_business, owner identity from BBB/state
licenses — instead of cell-phone confidence we don't have yet (enrichment is
Phase 9+). When cell enrichment lands, reintroduce a cell_confirmed signal.
"""

import re
from datetime import date
from typing import Tuple

from scoring.franchise_blocklist import is_franchise

# Point table (Phase 5). Mirrors config-of-record in CLAUDE.md "PHASE 1-4 STATE".
SIGNALS = {
    "owner_name_in_company":    22,   # owner_last is a substring of company_name
    "bbb_accredited":           18,   # bbb_accredited == 1
    "license_number_known":     15,   # license_number populated
    "owner_identified":         12,   # owner_first populated
    "established_business":     10,   # years_in_business >= 5
    "single_location":          10,   # no "locations"/"branches"/"offices"/"group"
    "non_generic_name":          8,   # name does NOT match a generic fragment
    "has_secondary_phone":       5,   # secondary_phone OR fax_phone populated
    "license_active":            5,   # license_expiration_date in the future
    "franchise_match":         -30,
    "generic_name_penalty":     -8,
}

# Multi-location / non-owner-operated tells in the company name itself.
_MULTI_LOCATION_TOKENS = ("locations", "branches", "offices", "group")

# Low-specificity names that tend to be virtual offices or one-off contractors.
# Still callable, just not first.
GENERIC_FRAGMENTS = [
    "quality plumbing", "quality hvac", "quality air",
    "pro plumbing", "pro hvac", "pro air",
    "best plumbing", "best hvac",
    "expert plumbing", "expert hvac",
    "premier plumbing", "premier hvac",
    "all american plumbing", "all star plumbing",
    "a1 plumbing", "aaa plumbing",
    "1st choice", "first choice",
    "reliable plumbing", "reliable hvac",
    "affordable plumbing", "affordable hvac",
    "discount plumbing",
    "local plumbing", "local hvac",
]


def _license_in_future(exp: str) -> bool:
    """True if license_expiration_date (YYYY-MM-DD) parses and is after today.
    Expired/unparseable/missing → False (scored 0, never penalized — we don't
    punish stale data, only reward confirmed-current licenses)."""
    exp = (exp or "").strip()
    try:
        y, m, d = (int(x) for x in exp.split("-"))
        return date(y, m, d) > date.today()
    except (ValueError, TypeError):
        return False


def score_reachability(lead: dict) -> Tuple[int, dict]:
    breakdown: dict = {}
    company_name = (lead.get("company_name") or "")
    company_lower = company_name.lower()
    score = 0

    owner_first = (lead.get("owner_first") or "").strip()
    owner_last = (lead.get("owner_last") or "").strip()

    # Owner surname echoed in the business name — strongest reachability tell:
    # "Slaughter Plumbing" means the Slaughters answer this phone. Guard against
    # short tokens (Jr/Sr/initials) producing spurious substring hits.
    if len(owner_last) >= 3 and owner_last.lower() in company_lower:
        score += SIGNALS["owner_name_in_company"]
        breakdown["owner_name_in_company"] = SIGNALS["owner_name_in_company"]

    # BBB accreditation — a vetted, contactable business with a real record.
    if lead.get("bbb_accredited") == 1:
        score += SIGNALS["bbb_accredited"]
        breakdown["bbb_accredited"] = SIGNALS["bbb_accredited"]

    # A confirmed state license number ties the lead to a real licensee.
    if lead.get("license_number"):
        score += SIGNALS["license_number_known"]
        breakdown["license_number_known"] = SIGNALS["license_number_known"]

    # We know the decision-maker's name (ask for them by name past a gatekeeper).
    if owner_first:
        score += SIGNALS["owner_identified"]
        breakdown["owner_identified"] = SIGNALS["owner_identified"]

    # Established business — 5+ years in business.
    try:
        years = int(lead.get("years_in_business") or 0)
    except (ValueError, TypeError):
        years = 0
    if years >= 5:
        score += SIGNALS["established_business"]
        breakdown["established_business"] = SIGNALS["established_business"]

    # Single location — name doesn't advertise multiple locations / a group.
    if not any(tok in company_lower for tok in _MULTI_LOCATION_TOKENS):
        score += SIGNALS["single_location"]
        breakdown["single_location"] = SIGNALS["single_location"]

    # Secondary contact path (a second line or fax) — another way through.
    if lead.get("secondary_phone") or lead.get("fax_phone"):
        score += SIGNALS["has_secondary_phone"]
        breakdown["has_secondary_phone"] = SIGNALS["has_secondary_phone"]

    # Confirmed-current license.
    if _license_in_future(lead.get("license_expiration_date") or ""):
        score += SIGNALS["license_active"]
        breakdown["license_active"] = SIGNALS["license_active"]

    # Generic name swing: +8 if specific, -8 if it smells like a virtual office.
    company_norm = re.sub(r"[^a-z0-9\s]", " ", company_lower).strip()
    is_generic = any(frag in company_norm for frag in GENERIC_FRAGMENTS)
    if is_generic:
        score += SIGNALS["generic_name_penalty"]
        breakdown["generic_name_penalty"] = SIGNALS["generic_name_penalty"]
    else:
        score += SIGNALS["non_generic_name"]
        breakdown["non_generic_name"] = SIGNALS["non_generic_name"]

    # National franchise — hard reachability killer (corporate dispatch line).
    if is_franchise(company_name):
        score += SIGNALS["franchise_match"]
        breakdown["franchise_match"] = SIGNALS["franchise_match"]

    # Clamp to the documented 0-100 range (breakdown stays raw for debugging —
    # a fully-maxed lead sums to 105, but the sheet shows a clean 100).
    score = max(0, min(100, score))

    return score, breakdown
