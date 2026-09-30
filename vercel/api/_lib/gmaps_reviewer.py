"""
Google Maps Link Construction + Review Checking via Google Places API (New).

Uses the *new* Places API endpoint that the user's review_checker tool
proved out: POST https://places.googleapis.com/v1/places:searchText
with X-Goog-Api-Key and X-Goog-FieldMask headers.

Why this matters:
  The user's review_checker (which they built separately because the
  platform's reviewer was failing) works because every lead they passed
  it had a Google Maps URL whose ?query= param was rich text. Inside
  the platform, by contrast, links were built mostly from "company +
  phone" because the profile parser was failing to extract city/state
  on 97% of leads. Now that the parser falls back to search-context
  city/state, the link queries are dramatically richer.
"""

import json
import re
import time
import urllib.parse
import urllib.request
from typing import Optional, Tuple, Dict

from config import PLACES_API_DELAY


# ── Google Maps Search URL Construction ───────────────────────────────────

def build_gmaps_search_url(
    company: str = "",
    phone: str = "",
    city: str = "",
    state: str = "",
    street_address: str = "",
) -> str:
    """
    Build a Google Maps search URL with the richest available signals.

    Priority for building the ?query=:
      1. Company + Street Address + City, State    (best)
      2. Company + City, State                     (good)
      3. Company + Phone                           (fallback)
      4. Company alone                             (last resort)
    """
    company = (company or "").strip()
    phone = (phone or "").strip()
    city = (city or "").strip()
    state = (state or "").strip()
    street_address = (street_address or "").strip()

    parts = []
    if company:
        parts.append(company)
    if street_address and len(street_address) > 5:
        parts.append(street_address)

    if city and state and len(city) <= 40 and len(state) == 2:
        parts.append(f"{city}, {state}")
    elif city:
        parts.append(city)

    # Only use phone when we have no address — phone+address confuses Places
    if not street_address and phone:
        parts.append(phone)

    if not parts:
        return ""

    query = " ".join(parts).strip()
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote_plus(query)


# ── Places API Text Search ────────────────────────────────────────────────
# Field mask matches the user's proven-working review_checker exactly.
# The previous 6-field mask was a prime suspect for systematic 400s that
# got swallowed as "not_found".
_FIELD_MASK = "places.displayName,places.userRatingCount,places.rating"


def _places_text_search(query: str, api_key: str, timeout: int = 15):
    """
    Returns (place_dict_or_None, error_string_or_None).

    Unlike the old version, this does NOT swallow errors silently — the
    caller gets the error message so it can be logged and counted as a
    real error (not a false "not_found").
    """
    url = "https://places.googleapis.com/v1/places:searchText"
    body = json.dumps({"textQuery": query}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": _FIELD_MASK,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
            places = data.get("places", [])
            return (places[0] if places else None), None
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode())
            msg = err.get("error", {}).get("message", "")
            status = err.get("error", {}).get("status", "")
            return None, f"HTTP {e.code} {status}: {msg}"[:200]
        except Exception:
            return None, f"HTTP {e.code}"
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:200]


def _name_similarity(company: str, place_name: str) -> float:
    """Jaccard-ish similarity weighted toward the shorter token set.
    Used ONLY as a soft confidence label now — never to reject a result."""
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


def get_review_count(
    company: str,
    city: str = "",
    state: str = "",
    street_address: str = "",
    phone: str = "",
    api_key: str = "",
    gmaps_query: str = "",
) -> Tuple[Optional[int], Optional[float], str]:
    """
    Look up Google review count + rating for a business.

    Behavior now mirrors the proven review_checker: the FIRST place the API
    returns is accepted (no hard similarity reject). Similarity is only used
    to LABEL confidence:
      - sim >= 0.3  → "found"          (strong name match)
      - sim <  0.3  → "low_confidence" (took the result, but flag it)
    Errors are surfaced as "error" with the message available via the log,
    NOT silently turned into "not_found".

    Returns: (review_count, rating, status)
      status ∈ {"found","low_confidence","not_found","error","no_api_key"}

    The error message (if any) is stashed on the module-level _LAST_ERROR
    so the pipeline can log it without changing the return signature.
    """
    global _LAST_ERROR
    _LAST_ERROR = ""

    if not api_key:
        return None, None, "no_api_key"

    company = (company or "").strip()
    city = (city or "").strip()
    state = (state or "").strip()
    street_address = (street_address or "").strip()
    phone = (phone or "").strip()

    # Build query ladder. If we already have a gmaps query string (built at
    # clean time), use it first — it's exactly what the working tool used.
    queries = []
    if gmaps_query:
        queries.append(gmaps_query)
    if company and city and state:
        queries.append(f"{company} {city}, {state}")
    if company and street_address and city and state:
        queries.append(f"{company} {street_address} {city}, {state}")
    if company and phone:
        queries.append(f"{company} {phone}")
    if company:
        queries.append(company)
    # de-dup while preserving order
    seen = set()
    queries = [q for q in queries if not (q in seen or seen.add(q))]

    if not queries:
        return None, None, "not_found"

    last_error = ""
    any_api_ok = False  # did at least one call complete without error?

    for query in queries:
        place, err = _places_text_search(query, api_key)
        if err:
            last_error = err
            time.sleep(PLACES_API_DELAY)
            continue

        any_api_ok = True
        if place is None:
            time.sleep(PLACES_API_DELAY)
            continue

        # Got a place — accept it (like the working review_checker does)
        place_name = place.get("displayName", {}).get("text", "")
        review_count = place.get("userRatingCount")
        rating = place.get("rating")
        sim = _name_similarity(company, place_name)
        time.sleep(PLACES_API_DELAY)
        status = "found" if sim >= 0.3 else "low_confidence"
        return (
            review_count if review_count is not None else 0,
            rating,
            status,
        )

    # No place returned by any query
    if not any_api_ok and last_error:
        _LAST_ERROR = last_error
        return None, None, "error"
    return None, None, "not_found"


# Module-level stash for the last error message (read by the pipeline logger)
_LAST_ERROR = ""


def get_last_error() -> str:
    return _LAST_ERROR


# ── API Key Validation ────────────────────────────────────────────────────

def validate_api_key(api_key: str) -> Tuple[bool, str]:
    """
    Test the key by making a real Text Search call. We do this synchronously
    on the START click so a bad key fails loud and fast — rather than
    silently giving every lead a `no_api_key` status the way v1 did.
    """
    if not api_key or len(api_key) < 20:
        return False, "API key is empty or too short."

    url = "https://places.googleapis.com/v1/places:searchText"
    body = json.dumps({"textQuery": "Starbucks Houston TX"}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "places.displayName,places.userRatingCount",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
            if "places" in data or data == {}:
                return True, "API key is valid."
            if "error" in data:
                return False, f"API responded with error: {data['error'].get('message', '?')}"
            return True, "API key accepted (empty result for test query)."
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode()).get("error", {})
            msg = err.get("message", "")
            return False, f"HTTP {e.code}: {msg or 'API key rejected'}"
        except Exception:
            return False, f"HTTP {e.code}: API key rejected"
    except Exception as e:
        return False, f"Validation failed: {str(e)}"
