# -*- coding: utf-8 -*-
"""Test the features that are actually available at scoring time.

The company-name hypothesis failed: win rate by name class runs 2.4-3.9 per
100 with no ordering worth acting on, and disqualification is flat at 9-11%
across every class. A business called "X Flooring" is no likelier to do
flooring, on this data, than one called "X Construction". Recording that so
nobody retries it.

What is left to test, and all of it is available for every corpus lead without
another request:
    BBB primary category      the thing "doesn't do flooring" should key off
    state                     already looks strong
    phone type                NANPA mobile/voip
    owner name present        the model's contactability component
    years in business         corpus only
    BBB accredited            corpus only
    existing P1..Low tier     does the current model earn its place

Significance by Fisher exact, two-tailed, against the complement. With 312
wins in 10,156 dials a lot of apparent ordering is noise, and acting on noise
is how the last model got oversold.
"""
import collections
import csv
import os
import re

from scipy import stats

from analysis.events import build
from analysis.outcomes import classify, name_class

CORPUS = os.path.join("data", "out", "corpus_existing.csv")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
MASTER = os.path.join("data", "out", "master_sheet.csv")


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


def slugify(t):
    return re.sub(r"[^a-z0-9]+", "-", str(t).strip().strip('"[]').lower()).strip("-")


def load_attrs():
    """phone -> scoring-time attributes."""
    at = {}
    with open(OWNERS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["phone_biz"])
            at[d] = {"cat": slugify(r.get("bbb_category")),
                     "years": "", "accred": "",
                     "owner": (r.get("owner_first") or "").strip()}
    with open(CORPUS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r.get("phone_normalized") or r.get("phone_biz"))
            if d in at:
                continue
            blob = str(r.get("business_categories") or "")
            at[d] = {"cat": slugify(blob.split(",")[0] if blob else ""),
                     "years": r.get("years_in_business") or "",
                     "accred": str(r.get("bbb_accredited") or "").strip().lower(),
                     "owner": (r.get("owner_first") or "").strip()}
    with open(MASTER, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            if d in at:
                at[d]["ptype"] = r.get("Phone Type") or ""
    return at


def fisher(a_hit, a_n, b_hit, b_n):
    table = [[a_hit, a_n - a_hit], [b_hit, b_n - b_hit]]
    try:
        return stats.fisher_exact(table)[1]
    except Exception:
        return float("nan")


def report(title, rows, keyfn, min_n=60, target="win"):
    agg = collections.defaultdict(collections.Counter)
    for r in rows:
        k = keyfn(r)
        if k is None:
            continue
        agg[k][r["bucket"]] += 1
        agg[k]["n"] += 1
    tot_hit = sum(c[target] for c in agg.values())
    tot_n = sum(c["n"] for c in agg.values())

    out = []
    for k, c in agg.items():
        if c["n"] < min_n:
            continue
        p = fisher(c[target], c["n"], tot_hit - c[target], tot_n - c["n"])
        out.append((k, c["n"], c[target], 100 * c[target] / c["n"],
                    100 * c["disqualified"] / c["n"], p))
    out.sort(key=lambda t: -t[3])

    print("\n{}   (baseline {:.2f} {}/100 over {:,} dials)".format(
        title, 100 * tot_hit / tot_n, target, tot_n))
    print("{:<28} {:>6} {:>6} {:>8} {:>9} {:>9}".format(
        "bucket", "dials", target, target + "/100", "disq/100", "p"))
    for k, n, hit, rate, disq, p in out:
        star = " *" if p < 0.05 else ("  ." if p < 0.10 else "")
        print("{:<28} {:>6,} {:>6} {:>8.2f} {:>9.2f} {:>9.3f}{}".format(
            str(k)[:28], n, hit, rate, disq, p, star))
    return out


def main():
    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]
    at = load_attrs()

    rows = []
    for e in dials:
        bucket, reason = classify(e["status"], e["notes"])
        a = at.get(e["phone"], {})
        rows.append(dict(e, bucket=bucket, reason=reason,
                         cat=a.get("cat", ""), ptype=a.get("ptype", ""),
                         years=a.get("years", ""), accred=a.get("accred", ""),
                         has_owner=bool((a.get("owner") or e["owner"]).strip()),
                         name_class=name_class(e["company"])))

    matched = sum(1 for r in rows if r["cat"])
    print("dials joined to a BBB category: {:,} of {:,} ({:.0f}%)".format(
        matched, len(rows), 100 * matched / len(rows)))

    report("WIN RATE BY BBB PRIMARY CATEGORY",
           [r for r in rows if r["cat"]], lambda r: r["cat"], min_n=80)
    report("DISQUALIFICATION BY BBB PRIMARY CATEGORY",
           [r for r in rows if r["cat"]], lambda r: r["cat"], min_n=80,
           target="disqualified")
    report("WIN RATE BY EXISTING TIER", rows,
           lambda r: r["tier"] or None, min_n=100)
    report("WIN RATE BY PHONE TYPE", rows,
           lambda r: r["ptype"] or None, min_n=100)
    report("WIN RATE BY OWNER NAME PRESENT", rows,
           lambda r: "owner named" if r["has_owner"] else "no owner name")

    def yrs(r):
        try:
            y = float(r["years"])
        except (TypeError, ValueError):
            return None
        for lo, hi, lab in ((0, 3, "1-2 yrs"), (3, 5, "3-4 yrs"),
                            (5, 10, "5-9 yrs"), (10, 1e9, "10+ yrs")):
            if lo <= y < hi:
                return lab
        return None
    report("WIN RATE BY YEARS IN BUSINESS", rows, yrs, min_n=60)

    # P1/P2 vs P3/Low -- the decision that matters for list building
    top = [r for r in rows if r["tier"] in ("P1", "P2")]
    bot = [r for r in rows if r["tier"] in ("P3", "Low")]
    tw = sum(1 for r in top if r["bucket"] == "win")
    bw = sum(1 for r in bot if r["bucket"] == "win")
    td = sum(1 for r in top if r["bucket"] == "disqualified")
    bd = sum(1 for r in bot if r["bucket"] == "disqualified")
    print("\nP1+P2 vs P3+Low")
    print("   P1+P2  {:,} dials   win {:.2f}/100   disq {:.2f}/100".format(
        len(top), 100 * tw / len(top), 100 * td / len(top)))
    print("   P3+Low {:,} dials   win {:.2f}/100   disq {:.2f}/100".format(
        len(bot), 100 * bw / len(bot), 100 * bd / len(bot)))
    print("   win   p = {:.4f}".format(fisher(tw, len(top), bw, len(bot))))
    print("   disq  p = {:.4f}".format(fisher(td, len(top), bd, len(bot))))


if __name__ == "__main__":
    main()
