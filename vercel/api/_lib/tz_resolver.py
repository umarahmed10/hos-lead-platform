"""
tz_resolver.py — "What time should I call this lead?"

For a US business, the best cold-call time is ~7 AM local. This module maps
a (city, state) to its US time zone and computes what 7 AM local time is in
IST (Asia/Kolkata) — the user's calling time.

Approach (dependency-free, accurate, DST-aware):
  • State → IANA zone covers the vast majority of the country.
  • A dozen states straddle two zones; for those we use the city's LONGITUDE
    (from the bundled coords) to pick the correct side.
  • The 7AM-local → IST conversion uses Python's stdlib `zoneinfo`, so DST is
    handled automatically for the current date. (US offsets are whole hours
    and IST is UTC+5:30, so every result lands on a :30.)

Why bake the value into the dashboard instead of a live Excel formula:
Excel has no native time-zone math, and the US↔IST gap shifts by an hour
across US daylight-saving boundaries. We compute the correct value at build
time. If you rebuild after a US DST change (Mar / Nov), it self-corrects.
"""

from datetime import datetime
from typing import Optional

try:
    from zoneinfo import ZoneInfo
    _ZONEINFO_OK = True
except ImportError:  # pragma: no cover (Python < 3.9)
    _ZONEINFO_OK = False

try:
    from city_coords_seed import SEED_COORDS
except Exception:
    SEED_COORDS = {}

IST_ZONE = "Asia/Kolkata"

# State → primary IANA zone
STATE_TZ = {
    "AL": "America/Chicago", "AK": "America/Anchorage", "AZ": "America/Phoenix",
    "AR": "America/Chicago", "CA": "America/Los_Angeles", "CO": "America/Denver",
    "CT": "America/New_York", "DE": "America/New_York", "DC": "America/New_York",
    "FL": "America/New_York", "GA": "America/New_York", "HI": "Pacific/Honolulu",
    "ID": "America/Boise", "IL": "America/Chicago", "IN": "America/Indiana/Indianapolis",
    "IA": "America/Chicago", "KS": "America/Chicago", "KY": "America/New_York",
    "LA": "America/Chicago", "ME": "America/New_York", "MD": "America/New_York",
    "MA": "America/New_York", "MI": "America/Detroit", "MN": "America/Chicago",
    "MS": "America/Chicago", "MO": "America/Chicago", "MT": "America/Denver",
    "NE": "America/Chicago", "NV": "America/Los_Angeles", "NH": "America/New_York",
    "NJ": "America/New_York", "NM": "America/Denver", "NY": "America/New_York",
    "NC": "America/New_York", "ND": "America/Chicago", "OH": "America/New_York",
    "OK": "America/Chicago", "OR": "America/Los_Angeles", "PA": "America/New_York",
    "RI": "America/New_York", "SC": "America/New_York", "SD": "America/Chicago",
    "TN": "America/Chicago", "TX": "America/Chicago", "UT": "America/Denver",
    "VT": "America/New_York", "VA": "America/New_York", "WA": "America/Los_Angeles",
    "WV": "America/New_York", "WI": "America/Chicago", "WY": "America/Denver",
}

# Split states: if a city's longitude is WEST of cutoff (more negative),
# use the alternate zone. Cutoffs are the approximate in-state TZ boundary.
SPLIT_RULES = {
    "FL": (-84.05, "America/Chicago"),       # panhandle (Pensacola) → Central
    "TX": (-104.0, "America/Denver"),        # El Paso → Mountain
    "TN": (-85.35, "America/New_York"),      # most of TN is Central; EAST of cutoff → Eastern
    "KY": (-84.85, "America/New_York"),      # eastern KY → Eastern (KY defaults Eastern; west → Central handled below)
    "KS": (-101.5, "America/Denver"),        # far western KS → Mountain
    "NE": (-101.0, "America/Denver"),
    "ND": (-100.9, "America/Denver"),
    "SD": (-100.0, "America/Denver"),
    "OR": (-117.6, "America/Boise"),         # far eastern OR → Mountain
    "MI": (-90.0, "America/Menominee"),      # western UP → Central
    "IN": (-87.3, "America/Chicago"),        # NW Indiana → Central
}
# A few states default Eastern but flip to Central on the WEST side:
SPLIT_RULES_WEST_CENTRAL = {
    "TN": (-85.35, "America/Chicago"),       # west of cutoff → Central (the default for TN)
    "KY": (-84.85, "America/Chicago"),
}

_NICE_ZONE = {
    "America/New_York": "ET", "America/Detroit": "ET",
    "America/Indiana/Indianapolis": "ET",
    "America/Chicago": "CT", "America/Menominee": "CT",
    "America/Denver": "MT", "America/Boise": "MT", "America/Phoenix": "MST",
    "America/Los_Angeles": "PT",
    "America/Anchorage": "AKT", "Pacific/Honolulu": "HST",
}


def _city_lng(city: str, state: str) -> Optional[float]:
    if not city or not state:
        return None
    key = f"{city.strip()},{state.strip().upper()}"
    coords = SEED_COORDS.get(key)
    if coords and len(coords) == 2:
        return float(coords[1])
    return None


def resolve_zone(city: str = "", state: str = "", lng: Optional[float] = None) -> Optional[str]:
    """Return the IANA zone name for a US city/state, or None if unknown."""
    state = (state or "").strip().upper()
    if state not in STATE_TZ:
        return None
    zone = STATE_TZ[state]

    if lng is None:
        lng = _city_lng(city, state)

    if lng is not None:
        # TN / KY default Eastern in the table for the east side; flip west side to Central
        if state in SPLIT_RULES_WEST_CENTRAL:
            cutoff, alt = SPLIT_RULES_WEST_CENTRAL[state]
            # For TN the table default is Chicago; we instead decide both sides here:
            if state == "TN":
                zone = "America/New_York" if lng >= cutoff else "America/Chicago"
            elif state == "KY":
                zone = "America/New_York" if lng >= cutoff else "America/Chicago"
        elif state in SPLIT_RULES:
            cutoff, alt = SPLIT_RULES[state]
            if lng < cutoff:
                zone = alt
    return zone


def call_time_ist(city: str = "", state: str = "", lng: Optional[float] = None,
                  local_hour: int = 7) -> str:
    """
    Return the IST clock time corresponding to `local_hour` (default 7 AM)
    in the lead's local US time zone, e.g. "6:30 PM IST".
    Returns "" if the zone can't be determined.
    """
    if not _ZONEINFO_OK:
        return ""
    zone = resolve_zone(city, state, lng)
    if not zone:
        return ""
    try:
        local_tz = ZoneInfo(zone)
        ist = ZoneInfo(IST_ZONE)
    except Exception:
        return ""
    # Anchor on today's date so DST is correct for when the user is calling.
    now_local = datetime.now(local_tz)
    local_target = now_local.replace(hour=local_hour, minute=0, second=0, microsecond=0)
    ist_time = local_target.astimezone(ist)
    h = ist_time.hour % 12 or 12
    ampm = "AM" if ist_time.hour < 12 else "PM"
    return f"{h}:{ist_time.minute:02d} {ampm} IST"


def call_time_sort_key(city: str = "", state: str = "", lng: Optional[float] = None,
                       local_hour: int = 7) -> int:
    """Minutes-after-midnight IST for the call time — for sorting. 9999 if unknown."""
    if not _ZONEINFO_OK:
        return 9999
    zone = resolve_zone(city, state, lng)
    if not zone:
        return 9999
    try:
        local_tz = ZoneInfo(zone)
        ist = ZoneInfo(IST_ZONE)
    except Exception:
        return 9999
    now_local = datetime.now(local_tz)
    local_target = now_local.replace(hour=local_hour, minute=0, second=0, microsecond=0)
    t = local_target.astimezone(ist)
    return t.hour * 60 + t.minute


def zone_abbrev(city: str = "", state: str = "", lng: Optional[float] = None) -> str:
    z = resolve_zone(city, state, lng)
    return _NICE_ZONE.get(z, "")
