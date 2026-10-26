# -*- coding: utf-8 -*-
"""Sweep BBB for ONE named niche, defined by a JSON spec in niches/.

WHY THIS AND NOT fast_sweep
fast_sweep hardcodes the flooring term list and appends to one shared CSV. A
second niche in that file is unrecoverable -- there is no column saying which
sweep a row came from, and the flooring corpus is what every downstream build
dedupes against. So each niche gets its own spec, its own ledger and its own
output file, and dedupes against every other niche plus the main corpus.

The fetch/parse/throttle machinery is imported from fast_sweep rather than
copied, so a Cloudflare change only has to be fixed in one place.

    python -m scripts.niche_sweep basement
    python -m scripts.niche_sweep basement --target 20000 --cities 600
    python -m scripts.niche_sweep basement --workers 120

THE 200 CAP still applies: BBB stops paginating at 15 pages per search no
matter how big the market is. Yield is (cities x terms x <=200) minus overlap,
and the overlap between near-synonym terms is severe -- five basement terms
returned 6,482 rows for 2,026 distinct phones in an 8-market probe, a 3.2x
duplication rate. Volume comes from more CITIES, not more terms.

TWO OUTPUTS, AND THE SECOND ONE IS THE POINT
    <slug>_leads.csv       net-new businesses, not in any existing corpus
    <slug>_confirmed.csv   businesses ALREADY in the corpus that this niche's
                           queries returned, with the term that matched

The confirmed file exists because the flooring sweep already covered all 1,772
cities (63,792 targets), so a second niche run against the same city list is
mostly re-finding businesses we hold. Measured on basement: 683 targets
produced 160 net-new, a rate of 0.23 -- which projects ~2,100 net-new across
every available target, not the 20,000 that was asked for.

That is not a failure, it is a different result. A niche query on a saturated
corpus is a CLASSIFIER, not a collector: "BBB returns this GC for 'basement
finishing' in Columbus" is the only evidence available that the business does
basement work, since BBB has no basement primary category at volume. Counting
those as duplicates and dropping them throws away the one signal the run was
actually able to buy.
"""
import argparse
import collections
import csv
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from scripts import fast_sweep as fs  # noqa: E402

OUT_DIR = os.path.join("data", "out", "niches")
SPEC_DIR = "niches"
COLUMNS = fs.COLUMNS + ["niche"]


def load_spec(slug):
    with open(os.path.join(SPEC_DIR, slug + ".json"), encoding="utf-8") as f:
        return json.load(f)


def corpus_phones():
    """Every phone already banked anywhere, so a sweep never re-sells a lead.

    Reads the CSVs rather than the hashed dedupe_seed.txt.gz, which only ever
    held the original 32,496 and silently misses the 79,169 the cloud run
    added -- checked: 32,496 of 111,665 corpus phones are in that seed. The
    hashed seed exists to travel to a cloud box without carrying phone
    numbers; locally there is no reason to work blind.
    """
    seen = set()
    sources = [
        (os.path.join("data", "out", "scored", "scored_all.csv"), "phone"),
        (os.path.join("data", "out", "fast_sweep_leads.csv"), "phone_biz"),
        (os.path.join("data", "out", "corpus_existing.csv"), "phone_normalized"),
    ]
    if os.path.isdir(OUT_DIR):
        for fn in sorted(os.listdir(OUT_DIR)):
            if fn.endswith("_leads.csv"):
                sources.append((os.path.join(OUT_DIR, fn), "phone_biz"))
    csv.field_size_limit(10 ** 7)
    for path, col in sources:
        if not os.path.exists(path):
            continue
        n0 = len(seen)
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = re.sub(r"\D", "", str(r.get(col) or ""))[-10:]
                if len(d) == 10:
                    seen.add(d)
        print("   {:>8,} new from {}".format(len(seen) - n0, path))
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--target", type=int, default=0,
                    help="stop once this many NET-NEW leads are banked")
    ap.add_argument("--cities", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--workers", type=int, default=100)
    args = ap.parse_args()

    spec = load_spec(args.slug)
    veto = tuple(spec.get("veto_slug_tokens") or ())
    os.makedirs(OUT_DIR, exist_ok=True)
    csv_path = os.path.join(OUT_DIR, args.slug + "_leads.csv")
    conf_path = os.path.join(OUT_DIR, args.slug + "_confirmed.csv")
    ledger_path = os.path.join(OUT_DIR, args.slug + "_done.txt")

    print("niche   {}  ({})".format(args.slug, spec.get("label", "")))
    print("terms   {}".format(", ".join(spec["terms"])))
    print("dedupe against:")
    seen = corpus_phones()
    corpus_size = len(seen)

    os.environ["HOS_EXPANSION_RUN"] = "1"
    import importlib
    importlib.reload(config)
    cities = list(config.TARGET_CITIES)[args.offset:]
    if args.cities:
        cities = cities[:args.cities]

    done = set()
    if os.path.exists(ledger_path):
        with open(ledger_path, encoding="utf-8") as f:
            done = {ln.strip() for ln in f if ln.strip()}

    targets = [(t, c, s) for c, s in cities for t in spec["terms"]
               if "{}|{}|{}".format(c, s, t) not in done]
    print("\ncities  {:,}   targets {:,} ({:,} already swept)".format(
        len(cities), len(targets), len(done)))
    print("workers {}   target {}\n".format(
        args.workers,
        "{:,} net-new".format(args.target) if args.target else "all"))

    new_file = not os.path.exists(csv_path)
    fh = open(csv_path, "a", newline="", encoding="utf-8")
    writer = csv.writer(fh)
    if new_file:
        writer.writerow(COLUMNS)
    ledger_fh = open(ledger_path, "a", encoding="utf-8")

    # Corpus hits: already held, but this niche's query is what identifies them
    # as doing this work. See the module docstring.
    conf_new = not os.path.exists(conf_path)
    cfh = open(conf_path, "a", newline="", encoding="utf-8")
    cwriter = csv.writer(cfh)
    if conf_new:
        cwriter.writerow(["phone_biz", "company_name", "city", "state",
                          "bbb_category", "query", "niche"])
    confirmed = set()
    if not conf_new:
        with open(conf_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                confirmed.add(re.sub(r"\D", "", str(r.get("phone_biz") or ""))[-10:])

    counts = collections.Counter()
    started = time.time()

    def sweep(target):
        term, city, state = target
        if fs._stop.is_set():
            return
        label = "{}|{}|{}".format(city, state, term)
        for page in range(1, fs.MAX_PAGES + 1):
            items, status = fs.fetch_page(term, city, state, page)
            if status == "blocked":
                with fs._lock:
                    counts["blocked"] += 1
                    if counts["blocked"] >= 10 and not fs._stop.is_set():
                        print("\n!! 10 challenges -- stopping. Resume from the "
                              "ledger later; the IP is being rate limited.")
                        fs._stop.set()
                return
            if not items:
                break
            fresh = []
            for row in fs.parse(items, term, label):
                # The shared allowlist passes anything containing "basement",
                # waterproofing included. The spec's veto list is where a niche
                # declares which adjacent trades are not its trade.
                if any(v in row["bbb_category"] for v in veto):
                    with fs._lock:
                        counts["veto"] += 1
                    continue
                with fs._lock:
                    if row["phone_biz"] in seen:
                        counts["dupe"] += 1
                        if row["phone_biz"] not in confirmed:
                            confirmed.add(row["phone_biz"])
                            cwriter.writerow([
                                row["phone_biz"], row["company_name"],
                                row["city"], row["state"],
                                row["bbb_category"], term, args.slug])
                            cfh.flush()
                            counts["confirmed"] += 1
                        continue
                    seen.add(row["phone_biz"])
                row["niche"] = args.slug
                fresh.append(row)
            if fresh:
                with fs._lock:
                    for row in fresh:
                        writer.writerow([row.get(c, "") for c in COLUMNS])
                    fh.flush()
                    counts["new"] += len(fresh)
            time.sleep(random.uniform(config.REQUEST_DELAY_MIN,
                                      config.REQUEST_DELAY_MAX))
        with fs._lock:
            ledger_fh.write(label + "\n")
            ledger_fh.flush()
            counts["targets"] += 1
            if args.target and counts["new"] + counts["confirmed"] >= args.target:
                if not fs._stop.is_set():
                    print("\n** target reached: {:,} net-new".format(counts["new"]))
                    fs._stop.set()
            if counts["targets"] % 50 == 0:
                mins = (time.time() - started) / 60.0
                print("   {:>6,}/{:,} targets  {:>7,} new  {:>7,} confirmed"
                      "  {:>5,} veto  {:.0f}/min".format(
                          counts["targets"], len(targets), counts["new"],
                          counts["confirmed"], counts["veto"],
                          counts["targets"] / max(mins, 0.01)), flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(sweep, targets))

    fh.close()
    cfh.close()
    ledger_fh.close()
    mins = (time.time() - started) / 60.0
    print("\nswept   {:,} targets in {:.0f} min".format(counts["targets"], mins))
    print("NEW     {:,}".format(counts["new"]))
    print("CONFIRM {:,} distinct corpus businesses this niche's queries "
          "returned".format(counts["confirmed"]))
    print("dupes   {:,} hits against the {:,}-lead corpus or this run".format(
        counts["dupe"], corpus_size))
    print("vetoed  {:,} adjacent-trade categories".format(counts["veto"]))
    print("files   {}".format(csv_path))
    print("        {}".format(conf_path))


if __name__ == "__main__":
    main()
