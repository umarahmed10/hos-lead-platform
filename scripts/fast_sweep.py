# -*- coding: utf-8 -*-
"""Search-page-only BBB sweep. Roughly 14x the throughput of the full agent.

WHY THIS EXISTS
The BBB search page embeds a JSON-LD block that already carries company name,
telephone, street, city, state and postal code for every result, and the
profile URL's first path segment is the business's primary BBB category. The
cold-call sheet consumes exactly: company, phone, city/state (which only
matter because they set the call window) and a category to sanity-check the
niche. All of it is on the search page.

The full agent (agents/bbb.py) fetches every profile individually to get
owner name, accreditation, years in business and review counts. That is ~200
extra requests per (city, term) on top of 15 search pages -- about 14x the
work for fields the caller never reads. This script skips them.

Keep agents/bbb.py for enriched runs. Use this one when the ask is volume.

THE 200 CAP
BBB stops paginating at 15 pages / ~200 results per search, regardless of how
big the market is -- Phoenix and Wichita both return ~200 for "Flooring
Contractors". Depth is not purchasable, so yield is (cities x terms x ~200)
minus overlap, and that is why the term and city lists matter so much.

    python -m scripts.fast_sweep                      # full sweep, resumable
    python -m scripts.fast_sweep --cities 25          # first 25 cities only
    python -m scripts.fast_sweep --workers 8
"""
import argparse
import collections
import csv
import gzip
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

from curl_cffi import requests as cffi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from core import npa_timezone  # noqa: E402
from scoring.niche import is_in_niche  # noqa: E402
from scripts.clean_names import clean  # noqa: E402

IMPERSONATE = ["chrome124", "chrome120", "chrome116", "edge101"]
_LD = re.compile(r'"itemListElement":\s*(\[.*?\])\s*\}', re.S)
_SLUG = re.compile(r"/profile/([a-z0-9-]+)/")
BLOCK_TOKENS = ("verify you are human", "just a moment...", "access denied",
                "enable javascript and cookies to continue", "px-captcha")

MAX_PAGES = 16          # the cap is 15; one extra confirms the end
OUT_DIR = os.path.join("data", "out")
SEED = os.path.join("data", "dedupe_seed.txt.gz")
LEDGER = os.path.join("data", "fast_sweep_done.txt")
CSV_PATH = os.path.join(OUT_DIR, "fast_sweep_leads.csv")

COLUMNS = ["company_name", "phone_biz", "city", "state", "call_at_ist",
           "zip", "address", "bbb_category", "bbb_url", "query", "search_city"]

_lock = threading.Lock()
_stop = threading.Event()
SEED_KEYS = set()   # corpus hashes, fixed at startup; see main()


def load_seed():
    if not os.path.exists(SEED):
        print("WARNING: no dedupe seed at {} -- corpus dedupe is OFF".format(SEED))
        return set()
    with gzip.open(SEED, "rt") as f:
        return {line for line in f.read().split() if line.startswith("p:")}


def phone_key(digits):
    return "p:" + hashlib.sha256(digits.encode()).hexdigest()[:16]


def fetch_page(term, city, state, page):
    url = ("https://www.bbb.org/search?find_country=USA"
           "&find_text=" + urllib.parse.quote(term) +
           "&find_loc=" + urllib.parse.quote(city + ", " + state) +
           "&page=" + str(page))
    for attempt in range(config.MAX_RETRIES_PER_URL + 1):
        if _stop.is_set():
            return None, "stopped"
        try:
            r = cffi.get(url, impersonate=random.choice(IMPERSONATE),
                         timeout=(config.CONNECT_TIMEOUT, config.READ_TIMEOUT))
        except Exception:
            time.sleep(1.5 * (attempt + 1))
            continue
        body = r.text or ""
        low = body[:4000].lower()
        if any(t in low for t in BLOCK_TOKENS):
            return None, "blocked"
        if r.status_code == 429:
            time.sleep(8 * (attempt + 1))
            continue
        if r.status_code != 200:
            time.sleep(1.5 * (attempt + 1))
            continue
        m = _LD.search(body)
        if not m:
            return [], "ok"
        try:
            return json.loads(m.group(1)), "ok"
        except Exception:
            return [], "ok"
    return None, "failed"


def parse(items, term, search_city):
    rows = []
    for el in items:
        it = el.get("item", {}) if isinstance(el, dict) else {}
        phone = re.sub(r"\D", "", it.get("telephone") or "")[-10:]
        if len(phone) != 10:
            continue
        url = it.get("url", "") or ""
        m = _SLUG.search(url)
        slug = m.group(1) if m else ""
        # Reject the trades that are not the niche. BBB search is fuzzy enough
        # that a flooring query returns roofers; catching it here keeps them
        # out of the caller's sheet instead of out of their afternoon.
        # scoring.niche is an allowlist -- see the reasoning there.
        if not is_in_niche(slug):
            continue
        addr = it.get("address", {}) or {}
        city = (addr.get("addressLocality") or "").strip()
        state = (addr.get("addressRegion") or "").strip().upper()
        if not city or len(state) != 2:
            continue
        rows.append({
            # BBB wraps whatever matched the query in <em> inside the JSON-LD
            # too, so a name from a "Kitchen Remodel" search arrives as
            # "Tops <em>Kitchen</em> <em>Cabinet</em> & Granite, LLC".
            # Harvesting it verbatim put markup in 8.3% of names.
            "company_name": clean((it.get("name") or "").strip()),
            "phone_biz": phone,
            "city": clean(city),
            "state": state,
            "call_at_ist": npa_timezone.get_call_window(phone),
            "zip": (addr.get("postalCode") or "").strip(),
            "address": (addr.get("streetAddress") or "").strip(),
            "bbb_category": slug,
            "bbb_url": url,
            "query": term,
            "search_city": search_city,
        })
    return rows


def sweep_target(term, city, state, seen, writer, fh, ledger_fh, counts):
    label = "{}|{}|{}".format(city, state, term)
    collected = 0
    for page in range(1, MAX_PAGES + 1):
        items, status = fetch_page(term, city, state, page)
        if status == "blocked":
            with _lock:
                counts["blocked"] += 1
                if counts["blocked"] >= 10 and not _stop.is_set():
                    print("\n!! 10 challenge responses -- stopping. The IP is "
                          "being rate limited; resume later from the ledger.")
                    _stop.set()
            return collected
        if items is None:
            break
        if not items:
            break

        fresh = []
        for row in parse(items, term, label):
            k = phone_key(row["phone_biz"])
            with _lock:
                if k in seen:
                    counts["dupe_corpus" if k in SEED_KEYS else "dupe_run"] += 1
                    continue
                seen.add(k)
            fresh.append(row)

        if fresh:
            with _lock:
                for row in fresh:
                    writer.writerow([row[c] for c in COLUMNS])
                fh.flush()
                counts["new"] += len(fresh)
                collected += len(fresh)
        time.sleep(random.uniform(config.REQUEST_DELAY_MIN,
                                  config.REQUEST_DELAY_MAX))

    with _lock:
        ledger_fh.write(label + "\n")
        ledger_fh.flush()
        counts["targets"] += 1
    return collected


def load_terms():
    """Prefer the measured set from refine_queries; fall back to config."""
    probe = os.path.join("data", "query_probe.json")
    if os.path.exists(probe):
        try:
            with open(probe, encoding="utf-8") as f:
                keep = json.load(f).get("keep") or []
            if keep:
                return keep
        except Exception:
            pass
    return list(config.BBB_QUERIES)


def load_cities(limit):
    os.environ["HOS_EXPANSION_RUN"] = "1"
    import importlib
    importlib.reload(config)
    cities = list(config.TARGET_CITIES)
    return cities[:limit] if limit else cities


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cities", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0,
                    help="skip the first N cities (for testing a slice)")
    # config.WORKERS["bbb"] is 15 because the full agent hammers ~200 profile
    # pages per target and Cloudflare objects. This script fetches 15 search
    # pages per target and nothing else, which is a completely different
    # request profile, so that ceiling does not transfer.
    #
    # Measured 2026-09-30, zero challenges at every step:
    #     12 workers    9 targets/min
    #     40          64
    #     80         111
    #    160         176
    # Returns flatten after 80 (1.74x then 1.58x) as local bandwidth becomes
    # the limit, so 80 is the default: most of the speed for half the footprint
    # against someone else's servers. Raise it if the run has to fit a window.
    ap.add_argument("--workers", type=int, default=80)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    terms = load_terms()
    cities = load_cities(0)[args.offset:]
    if args.cities:
        cities = cities[:args.cities]

    done = set()
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as f:
            done = {line.strip() for line in f if line.strip()}

    targets = [(t, c, s) for c, s in cities for t in terms
               if "{}|{}|{}".format(c, s, t) not in done]

    seed = load_seed()
    SEED_KEYS.update(seed)
    seen = set(seed)

    # Re-seed from what previous runs already wrote. The ledger stops a target
    # being re-swept, but BBB returns the same business across many different
    # (city, term) targets, so a resumed run would otherwise re-append leads it
    # had already banked. Twenty test cities produced 17,255 rows for 13,644
    # distinct phones before this existed.
    prior = 0
    if os.path.exists(CSV_PATH):
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                digits = re.sub(r"\D", "", row.get("phone_biz") or "")[-10:]
                if len(digits) != 10:
                    continue
                k = phone_key(digits)
                if k not in seen:
                    seen.add(k)
                    prior += 1

    counts = collections.Counter()

    print("terms   {}".format(len(terms)))
    print("cities  {}".format(len(cities)))
    print("targets {:,} ({:,} already done)".format(len(targets), len(done)))
    print("corpus  {:,} phones seeded for dedupe".format(len(seed)))
    if prior:
        print("banked  {:,} leads already collected by earlier runs".format(prior))
    print("workers {}\n".format(args.workers))

    new_file = not os.path.exists(CSV_PATH)
    fh = open(CSV_PATH, "a", newline="", encoding="utf-8")
    writer = csv.writer(fh)
    if new_file:
        writer.writerow(COLUMNS)
    ledger_fh = open(LEDGER, "a", encoding="utf-8")

    started = time.time()
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(sweep_target, t, c, s, seen, writer, fh,
                            ledger_fh, counts): (t, c, s)
                for t, c, s in targets
            }
            for i, fut in enumerate(as_completed(futures), 1):
                try:
                    fut.result()
                except Exception as e:
                    counts["error"] += 1
                if i % 25 == 0 or i == len(futures):
                    el = time.time() - started
                    rate = counts["new"] / (el / 3600) if el > 60 else 0
                    print("{:>6}/{:<6} targets  new {:>7,}  corpus-dupe {:>7,}  "
                          "run-dupe {:>7,}  blocked {:>3}  {:>6,.0f} leads/hr"
                          .format(i, len(futures), counts["new"],
                                  counts["dupe_corpus"], counts["dupe_run"],
                                  counts["blocked"], rate))
                if _stop.is_set():
                    break
    except KeyboardInterrupt:
        print("\ninterrupted -- ledger is current, rerun to resume")
    finally:
        fh.close()
        ledger_fh.close()

    el = time.time() - started
    print("\nnet-new leads       {:,}".format(counts["new"]))
    print("already in corpus   {:,}".format(counts["dupe_corpus"]))
    print("repeat across terms {:,}".format(counts["dupe_run"]))
    print("challenged          {:,}".format(counts["blocked"]))
    print("targets done        {:,}".format(counts["targets"]))
    print("elapsed             {:.1f} min  ({:.1f} targets/min, "
          "{:,.0f} leads/hr)".format(
              el / 60,
              counts["targets"] / (el / 60) if el else 0,
              counts["new"] / (el / 3600) if el else 0))
    print("output              {}".format(CSV_PATH))


if __name__ == "__main__":
    main()
