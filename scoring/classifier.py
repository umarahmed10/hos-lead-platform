"""
Residential/commercial/emergency/industrial classifier — heuristic
keyword scoring from company_name + website text, per CLAUDE.md.
"""

_COMMERCIAL_KEYWORDS = (
    "commercial", "industrial", "mechanical contractor", "hvac commercial",
    "building services", "facilities",
)
_EMERGENCY_KEYWORDS = ("emergency", "24/7", "24 hour", "any hour", "urgent")
_RESIDENTIAL_KEYWORDS = ("home", "residential", "house", "homeowner")

_DEFAULT = {"pct_residential": 70, "pct_commercial": 20, "pct_emergency": 10, "pct_industrial": 0}


def classify_company(lead: dict, page_text: str = "") -> dict:
    """
    Returns {"pct_residential": int, "pct_commercial": int,
    "pct_emergency": int, "pct_industrial": int} — heuristic, not exact.

    page_text (optional): full website text, passed in by
    enrichment/website_intelligence.py once a page has been fetched.
    Falls back to company_name + website URL when absent.
    """
    company_name = (lead.get("company_name") or "").lower()
    website = (lead.get("website") or "").lower()
    text = f"{company_name} {website} {page_text}".lower()

    commercial_hits = sum(1 for kw in _COMMERCIAL_KEYWORDS if kw in text)
    emergency_hits = sum(1 for kw in _EMERGENCY_KEYWORDS if kw in text)
    residential_hits = sum(1 for kw in _RESIDENTIAL_KEYWORDS if kw in text)

    if not (commercial_hits or emergency_hits or residential_hits):
        return dict(_DEFAULT)

    pct_industrial = 5 if "industrial" in text else 0
    pct_commercial = min(70, 20 + commercial_hits * 15)
    pct_emergency = min(40, 10 + emergency_hits * 10)
    pct_residential = max(0, 100 - pct_commercial - pct_emergency - pct_industrial)
    if residential_hits:
        pct_residential = min(100, pct_residential + residential_hits * 5)

    total = pct_residential + pct_commercial + pct_emergency + pct_industrial
    if total > 100:
        # Scale down proportionally, residential absorbs rounding remainder.
        scale = 100 / total
        pct_commercial = int(pct_commercial * scale)
        pct_emergency = int(pct_emergency * scale)
        pct_industrial = int(pct_industrial * scale)
        pct_residential = 100 - pct_commercial - pct_emergency - pct_industrial

    return {
        "pct_residential": pct_residential,
        "pct_commercial": pct_commercial,
        "pct_emergency": pct_emergency,
        "pct_industrial": pct_industrial,
    }
