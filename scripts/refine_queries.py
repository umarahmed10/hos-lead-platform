# -*- coding: utf-8 -*-
"""Choose the BBB query set from measurement instead of intuition.

Three facts, all measured live 2026-09-30, drive this:

1. BBB hard-caps a search at 15 pages / ~200 results. Phoenix and Wichita both
   stop at ~200 for "Flooring Contractors" despite wildly different market
   sizes. Depth cannot be bought -- the ONLY ways to more leads are more
   cities and more genuinely different terms.

2. Near-synonyms are mostly the same 200. "Flooring Contractors" x "Floor
   Installation" overlap 62% at full depth; a second synonym buys ~75 net-new
   leads for a full 15-page crawl. Terms from different sub-populations
   overlap 9-14% and buy nearly the full 200.

3. The search page's JSON-LD already carries name, phone, city and state, and
   the profile URL slug is the primary BBB category. Volume AND precision are
   both readable without fetching a single profile.

So each candidate is scored on in-niche precision and volume, then terms are
greedily clustered by page-1 phone overlap and only the best representative of
each cluster survives. That is the whole method.

    python -m scripts.refine_queries              # measure + choose
    python -m scripts.refine_queries --quick      # 2 cities, rough pass
"""
import collections
import json
import os
import random
import re
import sys
import time
import urllib.parse

from curl_cffi import requests as cffi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scoring.niche import is_in_niche, why_excluded  # noqa: E402

IMPERSONATE = ["chrome124", "chrome120", "chrome116"]
_LD = re.compile(r'"itemListElement":\s*(\[.*?\])\s*\}', re.S)
_SLUG = re.compile(r"/profile/([a-z0-9-]+)/")

PROBE_CITIES = [("Atlanta", "GA"), ("Dallas", "TX"), ("Phoenix", "AZ"),
                ("Cleveland", "OH"), ("Sacramento", "CA")]

# Two terms whose page-1 results overlap more than this are treated as the
# same query.
#
# Page-1 overlap OVERSTATES real redundancy, because page 1 of any two related
# terms is the same handful of top-ranked businesses. Measured against full
# 15-page crawls in Phoenix: 73% on page 1 was 62% over 200 results, and 27%
# on page 1 was 26%. So the inflation is roughly 10pp at the high end.
#
# The threshold is set high on purpose. BBB caps a search at ~200 results, so
# the cost of keeping a partly-redundant term is 15 pages of requests while
# the benefit is (1 - overlap) x 200 NEW leads per city, across 1,772 cities.
# At 0.80, a surviving term still contributes roughly 30% new -- about 60
# leads/city, or 100k+ across the sweep. Only true restatements of the same
# query ("Bathroom Remodel" vs "Bathroom Remodelers", 97%) get dropped.
CLUSTER_AT = float(os.environ.get("HOS_CLUSTER_AT", "0.80"))

# Precision floor. Below this the caller spends more dials hanging up on
# roofers than talking to the niche.
MIN_PRECISION = 0.45



CANDIDATES = [
    "Flooring Contractors", "floor hardwood", "flooring hardwood",
    "Floor Refinishing", "floor restoration", "Floor Coverings",
    "custom flooring", "Vinyl Flooring", "carpet installation",
    "carpet flooring", "Rubber Flooring", "Floor Waxing",
    "Bathroom Remodel", "Kitchen Remodel", "Kitchen and Bath Remodeling",
    "Bathroom Remodeling", "Remodel Contractors", "Tile Contractors",
    "Ceramic Tile Contractors", "Floor Installation",
    "Hardwood Floor Contractors", "Laminate Flooring",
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


def fetch(term, city, state, page=1):
    url = ("https://www.bbb.org/search?find_country=USA"
           "&find_text=" + urllib.parse.quote(term) +
           "&find_loc=" + urllib.parse.quote(city + ", " + state) +
           "&page=" + str(page))
    try:
        r = cffi.get(url, impersonate=random.choice(IMPERSONATE), timeout=25)
    except Exception:
        return None
    if r.status_code != 200 or len(r.text) < 20_000:
        return None
    m = _LD.search(r.text)
    if not m:
        return []
    try:
        items = json.loads(m.group(1))
    except Exception:
        return []
    out = []
    for el in items:
        it = el.get("item", {}) if isinstance(el, dict) else {}
        sm = _SLUG.search(it.get("url", "") or "")
        phone = re.sub(r"\D", "", it.get("telephone") or "")[-10:]
        out.append((phone if len(phone) == 10 else "", sm.group(1) if sm else ""))
    return out


def measure(terms, cities):
    stats = {}
    for i, term in enumerate(terms, 1):
        phones, cats = set(), collections.Counter()
        total = hits = withphone = markets = 0
        for city, state in cities:
            res = fetch(term, city, state)
            time.sleep(random.uniform(1.1, 2.0))
            if res is None:
                continue
            markets += 1
            for phone, slug in res:
                total += 1
                cats[slug] += 1
                if phone:
                    phones.add(phone)
                    withphone += 1
                if is_in_niche(slug):
                    hits += 1
        stats[term] = {
            "phones": phones, "total": total, "markets": markets,
            "precision": hits / total if total else 0.0,
            "phone_rate": withphone / total if total else 0.0,
            "per_market": total / markets if markets else 0.0,
            "cats": cats,
        }
        print("[{:>2}/{}] {:<30} n={:<4} in-niche {:>5.1f}%  phone {:>5.1f}%".format(
            i, len(terms), term, total, stats[term]["precision"] * 100,
            stats[term]["phone_rate"] * 100))
    return stats


def cluster(stats, terms):
    """Greedy: take the best remaining term, absorb everything overlapping it."""
    def value(t):
        return stats[t]["per_market"] * stats[t]["precision"]

    ranked = sorted((t for t in terms if stats[t]["total"]), key=value, reverse=True)
    keep, absorbed = [], {}
    for t in ranked:
        mine = stats[t]["phones"]
        parent = None
        for k in keep:
            theirs = stats[k]["phones"]
            denom = min(len(mine), len(theirs)) or 1
            if len(mine & theirs) / denom > CLUSTER_AT:
                parent = k
                break
        if parent:
            absorbed.setdefault(parent, []).append(t)
        else:
            keep.append(t)
    return keep, absorbed


CACHE = os.path.join("data", "query_probe_cache.json")


def load_cache(terms, cities):
    """Reuse a previous measurement so the clustering threshold can be tuned
    without re-hitting BBB. Only valid for the same terms and markets."""
    if not os.path.exists(CACHE):
        return None
    try:
        with open(CACHE, encoding="utf-8") as f:
            blob = json.load(f)
    except Exception:
        return None
    if blob.get("cities") != [list(c) for c in cities]:
        return None
    if set(blob.get("stats", {})) != set(terms):
        return None
    stats = {}
    for t, s in blob["stats"].items():
        s = dict(s)
        s["phones"] = set(s["phones"])
        # Recompute precision from the raw category counts rather than trusting
        # the cached number. scoring/niche.py is meant to be tuned, and a cache
        # that silently kept a stale verdict would make every later run a lie.
        cats = collections.Counter(s.get("cats", {}))
        total = sum(cats.values())
        if total:
            s["precision"] = sum(n for c, n in cats.items()
                                 if is_in_niche(c)) / total
        s["cats"] = collections.Counter(s["cats"])
        stats[t] = s
    return stats


def save_cache(stats, cities):
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump({
            "cities": [list(c) for c in cities],
            "stats": {t: dict(s, phones=sorted(s["phones"]), cats=dict(s["cats"]))
                      for t, s in stats.items()},
        }, f)


def main():
    quick = "--quick" in sys.argv
    cities = PROBE_CITIES[:2] if quick else PROBE_CITIES
    terms = CANDIDATES

    stats = None if "--fresh" in sys.argv else load_cache(terms, cities)
    if stats:
        print("reusing cached measurement ({} terms x {} markets)\n".format(
            len(terms), len(cities)))
    else:
        print("probing {} terms x {} markets\n".format(len(terms), len(cities)))
        stats = measure(terms, cities)
        save_cache(stats, cities)
    print("clustering at {:.0f}% overlap\n".format(CLUSTER_AT * 100))

    low = [t for t in terms if stats[t]["total"]
           and stats[t]["precision"] < MIN_PRECISION]
    dead = [t for t in terms if not stats[t]["total"]]
    alive = [t for t in terms if stats[t]["total"] and t not in low]

    keep, absorbed = cluster(stats, alive)

    print("\n" + "=" * 78)
    print("KEEP -- {} terms, each a distinct population".format(len(keep)))
    print("{:<30} {:>8} {:>10} {:>9}".format("term", "res/mkt", "in-niche", "usable"))
    for t in keep:
        s = stats[t]
        print("{:<30} {:>8.1f} {:>9.1f}% {:>9.1f}".format(
            t, s["per_market"], s["precision"] * 100,
            s["per_market"] * s["precision"]))
        for a in absorbed.get(t, []):
            ov = len(stats[a]["phones"] & stats[t]["phones"])
            den = min(len(stats[a]["phones"]), len(stats[t]["phones"])) or 1
            print("     drop  {:<24} {:.0f}% same results".format(a, 100 * ov / den))

    if low:
        print("\nDROP -- precision below {:.0f}%".format(MIN_PRECISION * 100))
        for t in sorted(low, key=lambda x: stats[x]["precision"]):
            junk = collections.Counter()
            for slug, n in stats[t]["cats"].items():
                lab = why_excluded(slug)
                if lab:
                    junk[lab] += n
            worst = ", ".join("{} {}".format(n, l) for l, n in junk.most_common(3))
            print("  {:<28} {:>5.1f}%   {}".format(
                t, stats[t]["precision"] * 100, worst or "mixed/other"))
    if dead:
        print("\nDROP -- returned nothing")
        for t in dead:
            print("  {}".format(t))

    os.makedirs("data", exist_ok=True)
    out = os.path.join("data", "query_probe.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "cities": cities, "cluster_at": CLUSTER_AT,
            "min_precision": MIN_PRECISION,
            "keep": keep, "absorbed": absorbed,
            "low_precision": low, "dead": dead,
            "stats": {t: {k: v for k, v in s.items()
                          if k not in ("phones", "cats")}
                      for t, s in stats.items()},
        }, f, indent=2)

    print("\nBBB_QUERIES = [")
    for t in keep:
        print('    "{}",'.format(t))
    print("]")
    print("\nfull measurements -> {}".format(out))


if __name__ == "__main__":
    main()
