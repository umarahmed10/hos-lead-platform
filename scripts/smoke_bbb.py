# -*- coding: utf-8 -*-
"""Is BBB reachable from THIS machine? Answer before committing hours to a run.

curl_cffi's Chrome impersonation defeats Cloudflare's TLS fingerprinting, which
is what made this scraper work from a home connection. It does nothing about IP
reputation, and a cloud sandbox egresses from a datacentre range that Cloudflare
scores very differently. That is the single assumption the whole plan rests on,
so it gets tested first, cheaply, against three real markets.

Exit 0 = go. Exit 1 = blocked, and the run is pointless until the egress
changes -- do not "retry harder", it will only burn the IP further.

Run from the repo root:  python -m scripts.smoke_bbb
"""
import random
import sys
import time
import urllib.parse

from curl_cffi import requests as cffi

IMPERSONATE = ["chrome124", "chrome120", "chrome116"]
BLOCK_TOKENS = [
    "verify you are human", "just a moment...",
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "access denied", "ddos-guard", "px-captcha",
]
PROBES = [
    ("Atlanta", "GA", "Flooring Contractors"),
    ("Phoenix", "AZ", "Bathroom Remodel"),
    ("Omaha", "NE", "Kitchen Remodel"),
]


def probe(city, state, query):
    url = ("https://www.bbb.org/search?find_country=USA"
           "&find_text=" + urllib.parse.quote(query) +
           "&find_loc=" + urllib.parse.quote(city + ", " + state) + "&page=1")
    try:
        r = cffi.get(url, impersonate=random.choice(IMPERSONATE), timeout=25)
    except Exception as e:
        return False, 0, 0, "transport: {}".format(e)

    body = r.text or ""
    low = body.lower()
    hit = next((t for t in BLOCK_TOKENS if t in low), None)
    links = body.count("/profile/")
    if r.status_code != 200:
        return False, r.status_code, len(body), "http {}".format(r.status_code)
    if hit:
        return False, r.status_code, len(body), "challenge: {!r}".format(hit)
    if len(body) < 20_000:
        return False, r.status_code, len(body), "body too small, likely a stub"
    if links == 0:
        # A real page with no profiles is a thin market, not a block. Say so
        # rather than reporting a failure that sends someone debugging TLS.
        return True, r.status_code, len(body), "reachable, 0 profiles (thin market)"
    return True, r.status_code, len(body), "{} profile links".format(links)


def main():
    ok = 0
    for city, state, query in PROBES:
        good, code, size, note = probe(city, state, query)
        print("{:<8} {:<2}  {:<22} {}  [{} / {:,}b]  {}".format(
            city, state, query, "PASS" if good else "FAIL", code, size, note))
        ok += good
        time.sleep(random.uniform(2.0, 4.0))

    print()
    if ok == len(PROBES):
        print("GO - BBB is serving this IP. Start the sweep.")
        return 0
    if ok == 0:
        print("STOP - every probe was blocked. This egress is not usable for BBB.")
        print("       Do not retry in a loop; run it from the home connection,")
        print("       or put a residential proxy in front of curl_cffi.")
        return 1
    print("PARTIAL - {}/{} passed. Treat as blocked: a rate-limited IP looks".format(ok, len(PROBES)))
    print("          exactly like this and degrades as the run goes on.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
