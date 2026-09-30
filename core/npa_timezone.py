"""
Area code -> IST call window lookup. Replaces the Apps Script's
3000-line hardcoded CALLAT_MAP with a static dataset lookup.

Loads data/npa_timezone.json once at import time, not per call.
"""

import json
import os
from typing import Optional

from config import NPA_TIMEZONE_PATH

_DEFAULT_WINDOW = "6:30 PM IST"  # Eastern (8am local) fallback for unknown NPAs
_DEFAULT_TZ = "America/New_York"

_dataset: dict = {}


def _load() -> dict:
    global _dataset
    if _dataset:
        return _dataset
    if os.path.exists(NPA_TIMEZONE_PATH):
        with open(NPA_TIMEZONE_PATH, "r", encoding="utf-8") as f:
            _dataset = json.load(f)
    else:
        _dataset = {}
    return _dataset


_load()  # load once at import time


def get_call_window(phone_normalized: str) -> str:
    """Given a 10-digit normalized US phone, return 'H:MM AM/PM IST'."""
    area_code = phone_normalized[:3] if phone_normalized and len(phone_normalized) >= 3 else ""
    entry = _dataset.get(area_code)
    if entry:
        return entry.get("call_window_ist", _DEFAULT_WINDOW)
    return _DEFAULT_WINDOW


def get_timezone(phone_normalized: str) -> str:
    """Given a 10-digit normalized US phone, return the IANA tz string."""
    area_code = phone_normalized[:3] if phone_normalized and len(phone_normalized) >= 3 else ""
    entry = _dataset.get(area_code)
    if entry:
        return entry.get("tz", _DEFAULT_TZ)
    return _DEFAULT_TZ


def get_state(phone_normalized: str) -> Optional[str]:
    """Given a 10-digit normalized US phone, return the 2-letter state (or None)."""
    area_code = phone_normalized[:3] if phone_normalized and len(phone_normalized) >= 3 else ""
    entry = _dataset.get(area_code)
    if entry and entry.get("state"):
        return entry["state"]
    return None
