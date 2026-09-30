"""
Phase 8 — Google Places daily-quota guard test.

Verifies enrichment/google_places.py hard-stops once GMAPS_DAILY_QUERY_LIMIT is
reached, warns exactly once, and resets the counter on a new calendar day.

Hermetic: the network call (_search_text) is monkeypatched to a stub, so no real
Places quota is burned and the result is deterministic. We assert purely on the
quota-counter file and the return/warn behavior.

    python -m scripts.test_gmaps_quota
"""

import asyncio
import json
import logging
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from enrichment import google_places as gp

TODAY = date.today().isoformat()


def _set_quota(d: dict) -> None:
    os.makedirs(os.path.dirname(config.GMAPS_QUOTA_PATH), exist_ok=True)
    with open(config.GMAPS_QUOTA_PATH, "w") as f:
        json.dump(d, f)


def _get_count() -> int:
    with open(config.GMAPS_QUOTA_PATH) as f:
        return json.load(f)["count"]


def _get_date() -> str:
    with open(config.GMAPS_QUOTA_PATH) as f:
        return json.load(f)["date"]


async def _call() -> object:
    return await gp.get_google_reviews("Fox Plumbing Services", "Sarasota", "FL")


class _WarnCounter(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.count = 0

    def emit(self, record):
        if record.levelno >= logging.WARNING:
            self.count += 1


async def main() -> None:
    # ── monkeypatch the network so the test is hermetic ──
    async def _fake_search(session, query, api_key):
        return {"displayName": {"text": query}, "userRatingCount": 42, "rating": 4.7}

    gp._search_text = _fake_search

    warn = _WarnCounter()
    gp.logger.addHandler(warn)

    results = {}

    # ── CHECK 1 — cap enforcement ──
    gp._quota_warned = False
    warn.count = 0
    _set_quota({"date": TODAY, "count": config.GMAPS_DAILY_QUERY_LIMIT - 1})  # 199

    r1 = await _call()                       # should pass guard, bump 199 -> 200
    after_first = _get_count()
    r2 = await _call()                       # at cap -> None, no increment
    extra = [await _call() for _ in range(5)]  # 5 more over-cap calls
    after_all = _get_count()

    check1 = (
        r1 is not None
        and after_first == config.GMAPS_DAILY_QUERY_LIMIT      # bumped to 200
        and r2 is None
        and all(x is None for x in extra)
        and after_all == config.GMAPS_DAILY_QUERY_LIMIT        # never exceeded cap
    )
    results["CHECK 1 (cap enforced, never exceeds limit)"] = check1

    # ── CHECK 2 — exactly one warning across the 6 over-cap calls ──
    check2 = warn.count == 1
    results["CHECK 2 (warned exactly once)"] = check2

    # ── CHECK 3 — stale date resets the counter ──
    gp._quota_warned = False
    _set_quota({"date": "2020-01-01", "count": 500})           # stale, over-cap
    r3 = await _call()                       # new day -> reset to 0, then +1
    check3 = (
        r3 is not None
        and _get_date() == TODAY
        and _get_count() == 1
    )
    results["CHECK 3 (stale date resets counter)"] = check3

    # ── restore a clean current-day quota file ──
    _set_quota({"date": TODAY, "count": 0})
    gp.logger.removeHandler(warn)
    gp._quota_warned = False

    print("\nGoogle Places quota-guard test")
    print("=" * 50)
    for name, ok in results.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print("=" * 50)
    all_ok = all(results.values())
    print(f"  RESULT: {'ALL 3 CHECKS PASS' if all_ok else 'FAILURES PRESENT'}")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
