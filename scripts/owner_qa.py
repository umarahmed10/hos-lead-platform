# -*- coding: utf-8 -*-
"""Is the owner-enrich run LOSING owner names, or is 69% simply the true rate?

THE QUESTION
data/out/corpus_existing.csv (32,952 BBB leads, same flooring/remodeling niche)
carries an owner on 92.9% of rows. The live owner_enrich run over the new 79k
reports ~69%. Same source, same parser, same extraction code. A 24-point gap
across hundreds of rows is not sampling noise, so one of these is true:

  (1) the new leads genuinely list an owner less often, or
  (2) the run is silently losing owners -- e.g. BBB serving a thin or partial
      page under concurrency, which parses fine but has no Principal Contacts
      block, and so looks identical to "no owner listed".

(2) would mean leaving real owner names on the table, so it is worth ruling out.

WHY NOT JUST COMPARE THE TWO FILES
There is no overlap to compare. fast_sweep dedupes every row against the
corpus hashes, so by construction no lead appears in both files. The only
available test is to re-fetch profiles the corpus already has an answer for
and see whether this code path reproduces it.

METHOD
Sample rows where the corpus has owner_first AND a bbb_url, re-fetch each, and
count how many come back with an owner. The corpus is ground truth: every
sampled profile HAS one. So the recovery rate is a direct measure of this code
path's loss, with no interpretation needed.

    python -m scripts.owner_qa --sample 60 --workers 4     # gentle
    python -m scripts.owner_qa --sample 60 --workers 40    # same load as the run

Run the two and compare. If recovery is high at 4 and low at 40, it is (2) and
concurrency is the cause -- drop --workers and re-run the enrich over the rows
that came back blank. If both are high, the sweep's blanks are real and 69% is
the honest rate for this niche. If both are low, the parser or the page layout
has moved and the extractor needs looking at.

Run it AFTER the main enrich job finishes -- otherwise that job's own load
confounds the low-concurrency arm.
"""
import argparse
import csv
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from scripts.owner_enrich import owner_of

CORPUS = "data/out/corpus_existing.csv"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=60)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=7,
                    help="same seed = same rows, so arms are comparable")
    args = ap.parse_args()

    with open(CORPUS, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh)
                if (r.get("owner_first") or "").strip() and (r.get("bbb_url") or "").strip()]
    if not rows:
        print("no corpus rows with both owner_first and bbb_url -- is %s present?" % CORPUS)
        return 1
    random.seed(args.seed)
    sample = random.sample(rows, min(args.sample, len(rows)))
    print("ground truth: %d corpus rows, every one HAS an owner" % len(sample))
    print("re-fetching at %d workers\n" % args.workers)

    def check(r):
        first, last, desig, status = owner_of(r["bbb_url"])
        return r, first, last, status

    recovered = lost = blocked = failed = 0
    mismatch = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for r, first, last, status in ex.map(check, sample):
            if status == "blocked":
                blocked += 1
            elif status not in ("ok", "gone"):
                failed += 1
            elif first or last:
                recovered += 1
                want = (r.get("owner_first") or "").strip().lower()
                got = (first or "").strip().lower()
                if want and got and want != got:
                    mismatch.append((r.get("company_name", "?"), want, got))
            else:
                lost += 1
                print("  LOST  %-38s corpus says %s %s"
                      % ((r.get("company_name") or "?")[:37],
                         r.get("owner_first"), r.get("owner_last")))

    seen = recovered + lost
    print()
    print("recovered  %3d" % recovered)
    print("LOST       %3d   (profile has an owner; this path returned none)" % lost)
    print("challenged %3d" % blocked)
    print("failed     %3d" % failed)
    if seen:
        print("\nrecovery rate %.1f%% of fetchable rows" % (100.0 * recovered / seen))
        if 100.0 * recovered / seen < 90:
            print("=> this code path IS losing owners. Lower --workers and re-run"
                  " owner_enrich over the blank rows.")
        else:
            print("=> this code path is sound; blanks in the sweep are real.")
    if mismatch:
        print("\nname disagreements (corpus vs refetch) -- BBB may have been updated:")
        for name, want, got in mismatch[:10]:
            print("   %-34s %s -> %s" % (name[:33], want, got))
    return 0


if __name__ == "__main__":
    sys.exit(main())
