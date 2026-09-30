"""
City Geocoder — Resolves "City, ST" -> (lat, lng) for the find_latlng URL param.

The BBB search URL accepts find_latlng=LAT%2CLNG which is what makes
pagination return deeper result sets. Without it, you get a degraded
single-page response.

Strategy:
  1. Check JSON cache (data/city_coords.json)
  2. If missing AND geopy installed: query Nominatim (1 req/sec limit)
  3. Cache result (success OR null on failure)
  4. If geopy missing: log once, return None — pipeline still works without
     latlng, just with shallower pagination

The cache file is human-editable. If a city geocodes wrong, edit the JSON
manually and the bad result will be replaced.
"""

import json
import os
import threading
import time
from typing import Optional, Tuple

from config import (
    GEOCODE_USER_AGENT, GEOCODE_RATE_LIMIT_SEC, CITY_COORDS_CACHE,
)


# Try to import geopy — soft dependency
try:
    from geopy.geocoders import Nominatim
    from geopy.exc import GeocoderTimedOut, GeocoderServiceError, GeocoderUnavailable
    _GEOPY_AVAILABLE = True
except ImportError:
    _GEOPY_AVAILABLE = False


_cache_lock = threading.Lock()
_geocode_lock = threading.Lock()
_last_geocode_time = 0.0
_geopy_warned = False
_cache_loaded = False
_coords_cache: dict = {}


def _city_key(city: str, state: str) -> str:
    return f"{city.strip()},{state.strip().upper()}"


def _load_cache() -> dict:
    global _cache_loaded, _coords_cache
    if _cache_loaded:
        return _coords_cache

    with _cache_lock:
        if _cache_loaded:
            return _coords_cache

        # Load existing cache file if present
        if os.path.exists(CITY_COORDS_CACHE):
            try:
                with open(CITY_COORDS_CACHE, "r", encoding="utf-8") as f:
                    _coords_cache = json.load(f)
            except (json.JSONDecodeError, OSError):
                _coords_cache = {}
        else:
            _coords_cache = {}

        # Merge in the hardcoded seed coords.
        # Also overwrite any null (failed-geocoding) entries from previous runs —
        # stale nulls from before the seed existed would otherwise block the fix.
        try:
            from city_coords_seed import SEED_COORDS
            seeded = 0
            overwritten = 0
            for key, coords in SEED_COORDS.items():
                if key not in _coords_cache:
                    _coords_cache[key] = coords
                    seeded += 1
                elif _coords_cache[key] is None:
                    # Stale null from before seeds existed — replace
                    _coords_cache[key] = coords
                    overwritten += 1
            if seeded > 0 or overwritten > 0:
                try:
                    os.makedirs(os.path.dirname(CITY_COORDS_CACHE), exist_ok=True)
                    with open(CITY_COORDS_CACHE, "w", encoding="utf-8") as f:
                        json.dump(_coords_cache, f, indent=2, sort_keys=True)
                except OSError:
                    pass
        except ImportError:
            pass

        _cache_loaded = True
        return _coords_cache


def _save_cache():
    with _cache_lock:
        try:
            os.makedirs(os.path.dirname(CITY_COORDS_CACHE), exist_ok=True)
            with open(CITY_COORDS_CACHE, "w", encoding="utf-8") as f:
                json.dump(_coords_cache, f, indent=2, sort_keys=True)
        except OSError:
            pass


def _geocode_with_nominatim(city: str, state: str) -> Optional[Tuple[float, float]]:
    """
    Query Nominatim for city coordinates. Respects 1 req/sec rate limit.
    Returns (lat, lng) or None on failure.
    """
    global _last_geocode_time, _geopy_warned

    if not _GEOPY_AVAILABLE:
        if not _geopy_warned:
            print("[geocoder] geopy not installed — find_latlng will be omitted "
                  "from BBB URLs. Install with: pip install geopy")
            _geopy_warned = True
        return None

    with _geocode_lock:
        # Rate limiting — Nominatim's TOS requires >= 1 req/sec
        now = time.time()
        wait = GEOCODE_RATE_LIMIT_SEC - (now - _last_geocode_time)
        if wait > 0:
            time.sleep(wait)
        _last_geocode_time = time.time()

        try:
            geolocator = Nominatim(user_agent=GEOCODE_USER_AGENT, timeout=10)
            query = f"{city}, {state}, USA"
            location = geolocator.geocode(query, exactly_one=True)
            if location:
                return (location.latitude, location.longitude)
        except (GeocoderTimedOut, GeocoderServiceError, GeocoderUnavailable):
            return None
        except Exception:
            return None

    return None


def get_city_coords(city: str, state: str) -> Optional[Tuple[float, float]]:
    """
    Get (lat, lng) for a city. Uses cache first, then Nominatim if available.
    Returns None if uncacheable / ungeocodable.
    """
    cache = _load_cache()
    key = _city_key(city, state)

    if key in cache:
        val = cache[key]
        if val is None:
            return None
        try:
            return (float(val[0]), float(val[1]))
        except (TypeError, ValueError, IndexError):
            return None

    # Not cached — try to geocode
    coords = _geocode_with_nominatim(city, state)

    # Cache the result (even if None — avoid retrying failed lookups)
    cache[key] = list(coords) if coords else None
    _save_cache()

    return coords


def precache_all_cities(cities: list, on_progress=None) -> dict:
    """
    Geocode all cities up front. Useful for one-time setup before a pipeline run.

    Args:
        cities: List of (city, state) tuples
        on_progress: Optional callback(message)

    Returns:
        dict of {key: (lat, lng) or None}
    """
    results = {}
    total = len(cities)
    new_count = 0
    cached_count = 0
    failed_count = 0

    for i, (city, state) in enumerate(cities, 1):
        key = _city_key(city, state)
        cache = _load_cache()

        if key in cache:
            cached_count += 1
            results[key] = cache[key]
            if on_progress and i % 20 == 0:
                on_progress(f"  [{i}/{total}] {key}: cached")
            continue

        coords = get_city_coords(city, state)
        if coords:
            new_count += 1
            results[key] = list(coords)
            if on_progress:
                on_progress(f"  [{i}/{total}] {key}: ({coords[0]:.4f}, {coords[1]:.4f})")
        else:
            failed_count += 1
            results[key] = None
            if on_progress:
                on_progress(f"  [{i}/{total}] {key}: FAILED")

    if on_progress:
        on_progress(f"\nGeocoding done: {new_count} new, {cached_count} cached, "
                    f"{failed_count} failed")

    return results
