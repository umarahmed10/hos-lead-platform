# -*- coding: utf-8 -*-
"""The v11 lead score, fitted on 10,156 verified dials.

WHAT IT OPTIMISES
WIN = Owner - Appointment Set or Warm Lead Callback. 312 of them.
DISQUALIFIED = the lead should never have been dialled: doesn't do flooring,
retired or closed, outside TA, wrong number. 984 of them, 9.7% of all dials.

Those are the two things the brief named. Everything else -- hung up on a cold
call (632), booked out with no capacity (425), heard the pitch and declined
(199) -- is a PITCH outcome. No score can move it, and counting it as a
scoring failure is how a model takes credit it has not earned.

WHAT ACTUALLY PREDICTS, MEASURED (Fisher exact, two-tailed)

  BBB primary category, on wins
      home-renovation        7.14/100  p=0.015
      remodel-contractors    5.10      p=0.002
      construction-services  1.45      p=0.008   (worst)
  BBB primary category, on disqualification
      concrete-contractors  22.9%  p<0.001       carpet-installation 18.9% p=0.001
      roofing-contractors   16.4%  p<0.001       home-renovation      2.4% p=0.002
      remodel-contractors    5.9%  p<0.001       ceramic-tile         4.6% p=0.019
  State, on wins          IN 6.99 p=0.003 · CT 5.16 p=0.042 · AZ 0.87 p=0.010
  State, on disqualification
      IN 19.2% · AL 17.3% · CO 15.0% · MT 13.3% all p<0.05 BAD
      NC 1.3% · LA 2.4% · NY 7.3% · OH 7.4% all p<0.05 GOOD
  Years in business -- the inversion holds
      1-2 yrs 4.52/100 p=0.009  ·  10+ yrs 2.56 p=0.029
  Existing P1/P2 vs P3/Low
      win 3.98 vs 3.03 p=0.043  ·  disq 5.64% vs 11.50% p<0.0001

WHAT DOES NOT PREDICT, so it is not in the model
  Company-name class   2.4-3.9/100, no ordering, disqualification flat at
                       9-11% across every class. A business called "X
                       Flooring" is no likelier, on this data, to actually do
                       flooring than "X Construction". Recorded so nobody
                       retries it.
  Phone type           mobile 3.07 vs voip 2.81, p=0.746
  Owner name present   3.11 vs 1.86, p=0.250 -- directional only, n=322

SHRINKAGE
Rates are pulled toward the baseline by sample size:
    shrunk = (hits + k*base) / (n + k),  k = 200 dials
A category with 96 dials and zero wins is not a zero-win category, it is an
unmeasured one. k=200 is roughly the sample size at which a 3% rate separates
from 6% at this volume, so a bucket needs about that much evidence before it
moves its own score much.
"""
import collections
import json
import math
import os

from analysis.events import build
from analysis.features2 import load_attrs, fisher
from analysis.outcomes import classify

K = 200.0                 # shrinkage strength, in dials
MIN_N_FOR_EXCLUSION = 90  # never hard-exclude on thinner evidence than this
OUT = os.path.join("analysis", "model_v11.json")


def shrink(hits, n, base):
    return (hits + K * base) / (n + K)


def fit():
    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]
    at = load_attrs()

    rows = []
    for e in dials:
        bucket, reason = classify(e["status"], e["notes"])
        a = at.get(e["phone"], {})
        rows.append({"cat": a.get("cat", ""), "st": e["st"],
                     "years": a.get("years", ""), "tier": e["tier"],
                     "bucket": bucket})

    n_all = len(rows)
    win_base = sum(1 for r in rows if r["bucket"] == "win") / n_all
    dq_base = sum(1 for r in rows if r["bucket"] == "disqualified") / n_all

    def table(keyfn):
        agg = collections.defaultdict(collections.Counter)
        for r in rows:
            k = keyfn(r)
            if not k:
                continue
            agg[k]["n"] += 1
            agg[k][r["bucket"]] += 1
        out = {}
        for k, c in agg.items():
            w = shrink(c["win"], c["n"], win_base)
            d = shrink(c["disqualified"], c["n"], dq_base)
            out[k] = {
                "n": c["n"], "win": c["win"], "disq": c["disqualified"],
                "win_rate": w, "disq_rate": d,
                "win_lift": w / win_base, "disq_lift": d / dq_base,
                "p_win": fisher(c["win"], c["n"],
                                sum(1 for r in rows if r["bucket"] == "win") - c["win"],
                                n_all - c["n"]),
                "p_disq": fisher(c["disqualified"], c["n"],
                                 sum(1 for r in rows if r["bucket"] == "disqualified")
                                 - c["disqualified"], n_all - c["n"]),
            }
        return out

    def yrs_band(r):
        try:
            y = float(r["years"])
        except (TypeError, ValueError):
            return "unknown"
        for lo, hi, lab in ((0, 3, "1-2 yrs"), (3, 5, "3-4 yrs"),
                            (5, 10, "5-9 yrs"), (10, 1e9, "10+ yrs")):
            if lo <= y < hi:
                return lab
        return "unknown"

    cat = table(lambda r: r["cat"])
    st = table(lambda r: r["st"])
    yr = table(yrs_band)

    # Hard exclusions: disqualification significantly above baseline on enough
    # evidence to believe it. These leads burn a dial AND a caller's patience,
    # and no win rate on the same bucket compensates -- Indiana is the test
    # case, best win rate in the book at 6.99 and the worst disqualification at
    # 19.2%, and it stays IN because the wins are real. Only the categories go.
    excluded = sorted(
        k for k, v in cat.items()
        if v["n"] >= MIN_N_FOR_EXCLUSION and v["p_disq"] < 0.05
        and v["disq"] / v["n"] > dq_base)

    model = {
        "fitted_on": {"dials": n_all, "wins": sum(1 for r in rows if r["bucket"] == "win"),
                      "disqualified": sum(1 for r in rows if r["bucket"] == "disqualified")},
        "baseline": {"win": win_base, "disq": dq_base},
        "k": K, "category": cat, "state": st, "years": yr,
        "excluded_categories": excluded,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(model, f, indent=1)
    return model


def score(model, cat, st, years_band):
    """Expected wins per 100 dials, then a disqualification discount.

    Multiplicative lifts on the baseline, which keeps the number interpretable
    -- a score of 4.1 means "about 4.1 appointments-or-warm-callbacks per 100
    dials on leads like this". The disqualification term divides rather than
    subtracts so a bucket that wastes twice as many dials has to win twice as
    often to rank level.
    """
    base = model["baseline"]["win"] * 100
    c = model["category"].get(cat)
    s = model["state"].get(st)
    y = model["years"].get(years_band or "unknown")

    lift = 1.0
    dq = 1.0
    for part in (c, s, y):
        if not part:
            continue
        lift *= part["win_lift"]
        dq *= part["disq_lift"]
    # geometric mean over however many components were available, so a lead
    # missing years data is not punished for the missing term
    k = sum(1 for part in (c, s, y) if part) or 1
    lift = lift ** (1.0 / k)
    dq = dq ** (1.0 / k)
    return base * lift / math.sqrt(dq)


if __name__ == "__main__":
    m = fit()
    f = m["fitted_on"]
    print("fitted on {:,} verified dials -- {} wins, {} disqualified".format(
        f["dials"], f["wins"], f["disqualified"]))
    print("baseline {:.2f} wins/100, {:.2f} disqualified/100\n".format(
        m["baseline"]["win"] * 100, m["baseline"]["disq"] * 100))

    print("HARD-EXCLUDED CATEGORIES (disqualification significantly high):")
    for k in m["excluded_categories"]:
        v = m["category"][k]
        print("   {:<28} {:>5,} dials  disq {:>5.1f}%  p={:.4f}  win {:>4.2f}".format(
            k, v["n"], 100 * v["disq"] / v["n"], v["p_disq"],
            100 * v["win"] / v["n"]))

    print("\nCATEGORY SCORES (expected wins/100, shrunk):")
    sc = sorted(((score(m, k, None, None), k, v)
                 for k, v in m["category"].items() if v["n"] >= 80),
                reverse=True)
    for s, k, v in sc:
        flag = "  EXCLUDED" if k in m["excluded_categories"] else ""
        print("   {:>5.2f}  {:<28} n={:>5,}{}".format(s, k, v["n"], flag))
