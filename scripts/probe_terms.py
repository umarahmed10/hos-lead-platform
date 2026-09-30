# -*- coding: utf-8 -*-
"""Measure a candidate BBB query: how much does it return, and how much of it
is actually the niche?

Link count is not relevance -- a broad term like "General Contractor" returns a
full page in every market and most of it is roofers. So every candidate is
scored on two numbers measured live:

    volume     results on page 1, averaged across the probe cities
    precision  share of those whose BBB primary category is in-niche

Both come from the search page's JSON-LD block, which carries name, phone,
city, state and a profile URL whose first path segment after /profile/ IS the
primary category slug. No profile fetch is needed to judge a term.

Run from the repo root:
    python -m scripts.probe_terms                 # the full candidate set
    python -m scripts.probe_terms "Tile Installation" "Cabinets"
"""
import collections
import json
import random
import re
import sys
import time
import urllib.parse

from curl_cffi import requests as cffi

IMPERSONATE = ["chrome124", "chrome120", "chrome116"]

# Spread across regions and market sizes so a term that only works in one
# metro cannot look universal. Atlanta and Dallas are the two markets the
# original term measurements in config.py were taken against.
PROBE_CITIES = [
    ("Atlanta", "GA"), ("Dallas", "TX"), ("Phoenix", "AZ"),
    ("Cleveland", "OH"), ("Sacramento", "CA"),
]

# ── What counts as the niche ───────────────────────────────────────────────
# HOS works all interior flooring and all interior remodeling. Exterior trades
# are out even when they show up constantly in results.
IN_NICHE = {
    # flooring
    "flooring-contractors", "floor-installation", "hardwood-floor-contractors",
    "hardwood-floors", "floor-coverings", "vinyl-flooring", "laminate-floors",
    "carpet-installation", "new-carpets", "floor-refinishing", "floor-removal",
    "floor-resurfacing", "floor-materials", "hardwood-floor-maintenance",
    "ceramic-tile-contractors", "non-ceramic-tile-contractors",
    "tile-installation", "tile-and-marble", "epoxy-floor-coating",
    "resurfacing-and-refinishing", "rubber-flooring", "custom-flooring",
    # remodeling, interior
    "kitchen-remodel", "bathroom-remodel", "bathroom-remodelers",
    "remodel-contractors", "remodeling", "basement-remodeling",
    "basement-finishing", "home-renovation", "home-additions",
    "bathroom-design", "kitchen-design", "cabinets", "kitchen-cabinets",
    "countertops", "interior-contractors", "finish-carpentry",
    "home-improvement", "general-contractor", "residential-general-contractor",
}

# Counted separately: plausible on a remodel job but a different trade when it
# is the PRIMARY category. Useful to see, not counted as a hit.
ADJACENT = {
    "painting-contractors", "residential-painter", "drywall-contractors",
    "drywall-repair", "carpenter", "handyman", "home-repair", "construction",
    "construction-services", "building-contractors", "home-builders",
    "framing-contractors", "windows", "window-installation", "doors",
    "door-installation", "window-and-door-installation",
}

CANDIDATES = [
    # ── currently in BBB_QUERIES ──
    "Flooring Contractors", "floor hardwood", "flooring hardwood",
    "Floor Refinishing", "floor restoration", "Floor Coverings",
    "custom flooring", "Vinyl Flooring", "carpet installation",
    "carpet flooring", "Rubber Flooring", "Floor Waxing",
    "Bathroom Remodel", "Kitchen Remodel", "Kitchen and Bath Remodeling",
    "Bathroom Remodeling", "Remodel Contractors", "Tile Contractors",
    "Ceramic Tile Contractors", "Floor Installation",
    "Hardwood Floor Contractors", "Laminate Flooring",
    # ── new candidates, drawn from high-volume corpus categories ──
    "Laminate Floors", "Floor Removal", "Floor Resurfacing", "New Carpets",
    "Tile Installation", "Tile and Marble", "Epoxy Floor Coating",
    "Hardwood Floor Maintenance", "Resurfacing and Refinishing",
    "Basement Remodeling", "Basement Finishing", "Home Additions",
    "Home Renovation", "Bathroom Design", "Kitchen Design",
    "Kitchen Cabinets", "Cabinets", "Countertops", "Interior Contractors",
    "Finish Carpentry", "Bathroom Remodelers", "Remodeling",
    "Home Improvement", "General Contractor", "Interior Remodeling",
    "Whole House Remodeling",
]

_slug = re.compile(r"/profile/([a-z0-9-]+)/")


def probe(term, city, state):
    url = ("https://www.bbb.org/search?find_country=USA"
           "&find_text=" + urllib.parse.quote(term) +
           "&find_loc=" + urllib.parse.quote(city + ", " + state) + "&page=1")
    try:
        r = cffi.get(url, impersonate=random.choice(IMPERSONATE), timeout=25)
    except Exception:
        return None
    if r.status_code != 200 or len(r.text) < 20_000:
        return None

    items = []
    for block in re.findall(r'"itemListElement":\s*(\[.*?\])\s*\}', r.text, re.S):
        try:
            items = json.loads(block)
            break
        except Exception:
            continue
    if not items:
        return {"n": 0, "hit": 0, "adj": 0, "phones": 0, "cats": collections.Counter()}

    hit = adj = phones = 0
    cats = collections.Counter()
    for el in items:
        it = el.get("item", {}) if isinstance(el, dict) else {}
        m = _slug.search(it.get("url", "") or "")
        slug = m.group(1) if m else ""
        cats[slug] += 1
        if slug in IN_NICHE:
            hit += 1
        elif slug in ADJACENT:
            adj += 1
        if (it.get("telephone") or "").strip():
            phones += 1
    return {"n": len(items), "hit": hit, "adj": adj, "phones": phones, "cats": cats}


def main(terms):
    rows = []
    for term in terms:
        tot = hit = adj = phones = 0
        cats = collections.Counter()
        markets = 0
        for city, state in PROBE_CITIES:
            res = probe(term, city, state)
            time.sleep(random.uniform(1.2, 2.4))
            if res is None:
                continue
            markets += 1
            tot += res["n"]; hit += res["hit"]; adj += res["adj"]
            phones += res["phones"]; cats += res["cats"]
        prec = (hit / tot * 100) if tot else 0.0
        with_adj = ((hit + adj) / tot * 100) if tot else 0.0
        ph = (phones / tot * 100) if tot else 0.0
        rows.append((term, tot, markets, prec, with_adj, ph, cats))
        print("{:<30} n={:<4} mkts={}  in-niche {:>5.1f}%  +adj {:>5.1f}%  "
              "phone {:>5.1f}%".format(term, tot, markets, prec, with_adj, ph))

    print("\n" + "=" * 78)
    print("RANKED by in-niche results per page (volume x precision)\n")
    print("{:<30} {:>6} {:>9} {:>9} {:>8}".format(
        "term", "n/5mkt", "in-niche", "usable/pg", "phone%"))
    rows.sort(key=lambda r: -(r[1] * r[3] / 100))
    for term, tot, mk, prec, wadj, ph, _ in rows:
        usable = (tot * prec / 100) / max(mk, 1)
        print("{:<30} {:>6} {:>8.1f}% {:>9.1f} {:>7.1f}%".format(
            term, tot, prec, usable, ph))
    return rows


if __name__ == "__main__":
    main(sys.argv[1:] or CANDIDATES)
