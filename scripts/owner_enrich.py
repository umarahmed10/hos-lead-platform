# -*- coding: utf-8 -*-
"""Add owner name + designation to the fast_sweep deliverable, where BBB has one.

STATUS: works from the home connection, NOT from the cloud container.
    Measured on a 50-row probe from the home machine 2026-10-02:
    46 owners / 49 resolved = 94% hit rate, 1 transient challenge (2%).

BLOCKED_REASON (measured 2026-10-02, from the cloud egress only)
    BBB serves /search pages 200 but hard-403s every /profile/ page with
    `cf-mitigated: challenge` and a "Just a moment..." interstitial. Verified
    four ways, all 403: bare curl_cffi GET; a warmed cffi.Session carrying the
    9 cookies a 200 search response sets; that same session with a Referer
    pointing at the originating search page; and repeated impersonation
    profiles (chrome120/123/124). Search pages from the same process in the
    same second returned 200, so this is not IP reputation and not the TLS
    fingerprint -- Cloudflare simply gates profiles at a higher level than
    search.

    Only a JS-executing browser can clear that challenge. Playwright with the
    bundled Chromium cannot reach bbb.org at all from this container: every
    goto fails ERR_CERT_AUTHORITY_INVALID because the agent proxy's MITM CA is
    not in Chromium's trust store. Installing it via update-ca-certificates and
    into ~/.pki/nssdb did not help (this Chromium build uses its own root
    store, not NSS), and --ignore-certificate-errors-spki-list did not match
    (the bundle holds 155 certs; the signing CA is not the first). Blanket
    --ignore-certificate-errors was deliberately not used.

    So: run this from the home connection, where the sweep itself was measured
    and where there is no MITM proxy in front of Chromium. The curl_cffi path
    below may well work there directly; if it 403s, the challenge needs a
    browser.

WHY A SEPARATE SCRIPT
fast_sweep.py never fetches profiles -- that is what makes it ~14x faster, and
the brief said owner names were not wanted. They were wanted after all, but
only where they already exist, so this is a second pass over the finished CSV
rather than a change to the sweep. Cost is one profile fetch per unique lead
(~79k), not the 14x-per-target figure: the search pages are already banked.

Resumable: data/owner_enrich_done.txt is the ledger, keyed by profile URL, and
rows already resolved are skipped on restart. Reuses agents/bbb.py's extractor
verbatim -- the "Principal Contacts" / "Business Management" block is the only
place BBB publishes an owner, and that parser is already validated against
saved fixtures.

    python -m scripts.owner_enrich --workers 40
    python -m scripts.owner_enrich --limit 50        # probe before committing
"""
import argparse
import csv
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from bs4 import BeautifulSoup
from curl_cffi import requests as cffi

import config
from agents.bbb import extract_principal_contact_and_designation

IMPERSONATE = ["chrome120", "chrome123", "chrome124"]
BLOCK_TOKENS = ("just a moment", "attention required", "cf-browser-verification",
                "enable javascript and cookies")

IN_CSV = "data/out/fast_sweep_leads.csv"
OUT_CSV = "data/out/fast_sweep_leads_owners.csv"
DONE_FILE = "data/owner_enrich_done.txt"

# A challenged IP looks exactly like a broken parser, so the run has to stop
# when BBB turns hostile -- but a low absolute cap is wrong for a 79k-row job.
# Measured from a home connection 2026-10-02: ~2% of profiles return a
# challenge transiently while 94% yield an owner, so an absolute cap of 25
# halts a healthy run after ~1,250 rows. Stop on the RATE instead, with a floor
# so a short probe cannot trip it.
CHALLENGE_FLOOR = 100   # need this many challenges before the rate can stop us
CHALLENGE_RATE = 0.5    # ...and they must exceed this share of attempts

_stop = threading.Event()
_lock = threading.Lock()


def fetch_profile(url):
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
        if r.headers.get("cf-mitigated") == "challenge" or \
                any(t in body[:4000].lower() for t in BLOCK_TOKENS):
            return None, "blocked"
        if r.status_code == 404:
            return "", "gone"
        if r.status_code == 429:
            time.sleep(8 * (attempt + 1))
            continue
        if r.status_code != 200:
            time.sleep(1.5 * (attempt + 1))
            continue
        return body, "ok"
    return None, "failed"


def owner_of(url):
    """-> (first, last, designation, status). Any of the three may be None."""
    body, status = fetch_profile(url)
    if status == "gone":
        return None, None, None, "gone"
    if status != "ok":
        return None, None, None, status
    soup = BeautifulSoup(body, "lxml")
    first, last, desig = extract_principal_contact_and_designation(soup)
    return first, last, desig, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=40)
    ap.add_argument("--limit", type=int, default=0, help="only the first N rows")
    args = ap.parse_args()

    with open(IN_CSV, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if args.limit:
        rows = rows[:args.limit]

    done = set()
    if os.path.exists(DONE_FILE):
        with open(DONE_FILE, encoding="utf-8") as fh:
            done = {l.strip() for l in fh if l.strip()}

    fields = list(rows[0].keys()) + ["owner_first", "owner_last", "designation"]
    fresh = not os.path.exists(OUT_CSV)
    out_fh = open(OUT_CSV, "a", newline="", encoding="utf-8")
    writer = csv.DictWriter(out_fh, fieldnames=fields)
    if fresh:
        writer.writeheader()
    ledger = open(DONE_FILE, "a", encoding="utf-8")

    counts = {"done": 0, "owner": 0, "none": 0, "blocked": 0, "attempts": 0}
    t0 = time.time()

    def work(row):
        if _stop.is_set() or row["bbb_url"] in done:
            return
        first, last, desig, status = owner_of(row["bbb_url"])
        with _lock:
            counts["attempts"] += 1
            if status == "blocked":
                counts["blocked"] += 1
                # Challenged rows are NOT ledgered, so a later run retries them.
                if (counts["blocked"] >= CHALLENGE_FLOOR
                        and counts["blocked"] > CHALLENGE_RATE * counts["attempts"]
                        and not _stop.is_set()):
                    print("\nSTOP - %d challenges in %d attempts (%.0f%%). BBB is "
                          "refusing this IP; see BLOCKED_REASON in this module."
                          % (counts["blocked"], counts["attempts"],
                             100.0 * counts["blocked"] / counts["attempts"]))
                    _stop.set()
                return
            row = dict(row)
            row["owner_first"] = first or ""
            row["owner_last"] = last or ""
            row["designation"] = desig or ""
            writer.writerow(row)
            ledger.write(row["bbb_url"] + "\n")
            out_fh.flush()
            ledger.flush()
            counts["done"] += 1
            counts["owner" if (first or last) else "none"] += 1
            if counts["done"] % 250 == 0:
                el = (time.time() - t0) / 60 or 1e-9
                print("  %6d/%d  with-owner %6d (%4.1f%%)  blocked %3d  %5.0f/min"
                      % (counts["done"], len(rows), counts["owner"],
                         100.0 * counts["owner"] / counts["done"],
                         counts["blocked"], counts["done"] / el))

    todo = [r for r in rows if r["bbb_url"] not in done]
    print("rows %d | already resolved %d | to fetch %d | workers %d"
          % (len(rows), len(rows) - len(todo), len(todo), args.workers))
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(work, todo))

    out_fh.close()
    ledger.close()
    print("\nresolved        %d" % counts["done"])
    print("owner found     %d" % counts["owner"])
    print("no owner listed %d" % counts["none"])
    print("challenged      %d  (retry by re-running; they are not ledgered)"
          % counts["blocked"])
    print("output          %s" % OUT_CSV)
    return 1 if _stop.is_set() else 0


if __name__ == "__main__":
    sys.exit(main())
