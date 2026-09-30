"""
Data Cleaner v2 — Dedup, scam filter, no-name filter, and niche junk filter.

New vs v1:
  - classify_niche(lead) labels each lead as:
      "niche"              — BBB category matches plumbing/HVAC explicitly
      "generic_verified"   — BBB category is generic (general-contractor,
                             handyman, etc.) BUT company name contains
                             niche keywords ("plumb", "hvac", "drain"...)
      "generic_unverified" — BBB category is generic AND no niche keywords
                             in company name. Kept in storage, NOT counted
                             toward qualified.
      "junk"               — BBB category is in the blocklist (pest control,
                             roofing, landscape, etc.). Kept in storage,
                             clearly tagged.
  - Filtering decisions are now metadata on the lead, NOT destructive.
    Nothing is deleted; everything is stored with a tag so you can audit.
"""

import re
from typing import List, Dict, Set, Tuple

from config import (
    SCAM_WEBSITE,
    NICHE_BLOCKLIST_CATEGORIES,
    NICHE_ALLOWLIST_KEYWORDS,
    NICHE_GENERIC_CATEGORIES,
)


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def normalize_phone(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def dedup_key(lead: Dict) -> Tuple[str, str, str]:
    """Stable dedup key: (company, website, phone) normalized."""
    return (
        normalize_text(lead.get("Company", "")),
        normalize_text(lead.get("Website", "")),
        normalize_phone(lead.get("Phone Number", "")),
    )


def url_dedup_key(lead: Dict) -> str:
    """Secondary dedup key on BBB URL slug (catches same company / different signal)."""
    url = lead.get("BBB URL", "")
    if not url:
        return ""
    parts = [p for p in url.rstrip("/").split("/") if p]
    return parts[-1] if parts else ""


def is_scam_website(lead: Dict) -> bool:
    website = normalize_text(lead.get("Website", ""))
    return bool(website) and normalize_text(SCAM_WEBSITE) in website


def is_missing_owner(lead: Dict) -> bool:
    return not (lead.get("First Name") or "").strip()


# ── Niche Classification ──────────────────────────────────────────────────

def _company_has_niche_keyword(company: str) -> bool:
    company_lower = (company or "").lower()
    return any(kw in company_lower for kw in NICHE_ALLOWLIST_KEYWORDS)


def _category_from_url(url: str) -> str:
    """Fallback: extract category from BBB URL if BBB Category field missing."""
    if not url:
        return ""
    m = re.search(r"/profile/([^/]+)/", url)
    return m.group(1).lower() if m else ""


def classify_niche(lead: Dict) -> str:
    """
    Returns one of: "niche", "generic_verified", "generic_unverified", "junk".

    Logic:
      1. If category is in blocklist AND company name doesn't override → "junk".
      2. If category is plumbing/HVAC explicit → "niche".
      3. If category is generic AND company name has niche keyword → "generic_verified".
      4. If category is generic AND no niche keyword → "generic_unverified".
      5. If category is unknown/missing AND company name has niche keyword → "niche".
      6. Anything else → "generic_unverified".
    """
    category = (lead.get("BBB Category") or "").lower().strip()
    if not category:
        category = _category_from_url(lead.get("BBB URL", ""))
    company = lead.get("Company") or ""

    # 1. Blocklist — but allow company-name override (e.g. a "roofing" listing
    #    that is actually "Smith Plumbing & Roofing")
    if category in NICHE_BLOCKLIST_CATEGORIES:
        if _company_has_niche_keyword(company):
            return "generic_verified"
        return "junk"

    # 2. Explicit niche categories (anything mentioning the keywords below)
    niche_category_signals = [
        "plumb", "plumber", "plumbing",
        "hvac",
        "heat", "heating",
        "cool", "cooling", "air-condition", "air-conditioning",
        "drain", "sewer", "rooter",
        "mechanical", "boiler", "furnace",
        "water-heater", "tankless", "backflow",
        "septic", "pipe", "gas-contractor",
        "geothermal", "water-well", "water-soft",
        "water-purif", "water-treat", "water-condition",
        "leak", "fuel-oil", "pumping-contractor",
        "wholesale-plumbing",
        "irrigation", "sump-pump", "repiping",
    ]
    if any(s in category for s in niche_category_signals):
        return "niche"

    # 3 & 4. Generic categories
    if category in NICHE_GENERIC_CATEGORIES:
        if _company_has_niche_keyword(company):
            return "generic_verified"
        return "generic_unverified"

    # 5. Unknown / empty category — lean on company name
    if not category:
        if _company_has_niche_keyword(company):
            return "niche"
        return "generic_unverified"

    # 6. Catchall — uncategorized non-empty → review needed
    if _company_has_niche_keyword(company):
        return "generic_verified"
    return "generic_unverified"


# ── Single-Lead Cleaning Decision ─────────────────────────────────────────

def classify_lead(
    lead: Dict,
    existing_keys: Set[Tuple],
    existing_url_slugs: Set[str],
) -> Tuple[str, str]:
    """
    Returns (status, niche_tag) where:
      status ∈ {"keep", "duplicate", "scam_site", "no_owner"}
      niche_tag ∈ {"niche", "generic_verified", "generic_unverified", "junk"}

    "keep" means we add this lead to the dataset. Others are recorded but
    not added (well, duplicate is just skipped; scam/no_owner could still
    be saved with a tag — caller decides).
    """
    key = dedup_key(lead)
    if key == ("", "", ""):
        return "duplicate", classify_niche(lead)

    if key in existing_keys:
        return "duplicate", classify_niche(lead)

    slug = url_dedup_key(lead)
    if slug and slug in existing_url_slugs:
        return "duplicate", classify_niche(lead)

    if is_scam_website(lead):
        return "scam_site", classify_niche(lead)

    if is_missing_owner(lead):
        return "no_owner", classify_niche(lead)

    return "keep", classify_niche(lead)


# ── Bulk Cleaning Pipeline (kept for compatibility / batch use) ──────────

def clean_leads_pipeline(
    leads: List[Dict],
    existing_keys: Set[Tuple] = None,
    existing_url_slugs: Set[str] = None,
) -> Dict:
    """
    Bulk-clean a list of leads. Returns {"cleaned": [...], "stats": {...}}.
    Each cleaned lead carries a "_niche" tag so the caller can filter further.
    """
    seen_keys = set(existing_keys) if existing_keys else set()
    seen_slugs = set(existing_url_slugs) if existing_url_slugs else set()

    stats = {
        "input": len(leads),
        "duplicates": 0,
        "scam_sites": 0,
        "no_owner": 0,
        "junk_niche": 0,
        "generic_unverified": 0,
        "generic_verified": 0,
        "niche": 0,
        "kept": 0,
    }

    cleaned = []
    for lead in leads:
        status, niche = classify_lead(lead, seen_keys, seen_slugs)

        if status == "duplicate":
            stats["duplicates"] += 1
            continue
        if status == "scam_site":
            stats["scam_sites"] += 1
            continue
        if status == "no_owner":
            stats["no_owner"] += 1
            continue

        lead["_niche"] = niche
        stats[niche if niche != "junk" else "junk_niche"] = stats.get(
            niche if niche != "junk" else "junk_niche", 0
        ) + 1

        seen_keys.add(dedup_key(lead))
        slug = url_dedup_key(lead)
        if slug:
            seen_slugs.add(slug)

        cleaned.append(lead)
        stats["kept"] += 1

    return {"cleaned": cleaned, "stats": stats}
