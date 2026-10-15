# -*- coding: utf-8 -*-
"""Classify every dial outcome, then measure which lead features predict them.

THE DISTINCTION THAT MATTERS
Not every "not interested" is a lead-quality problem, and scoring can only fix
the ones that are.

  DISQUALIFIED  the lead should never have been in the list. "Doesn't do
                flooring", retired/closed, outside the target area. These are
                selection failures and they are what a score can prevent.

  PITCH         the lead was right and the call did not land. Hung up on a cold
                call, booked out with no capacity, heard the pitch and said no.
                Re-scoring cannot move these; only the script, the hour, or the
                caller can.

Mixing the two is how a scoring model gets credit it did not earn. The user's
instruction names the first group exactly -- doesn't-do-flooring, outside TA,
retired or closed -- so that is the loss function here.

WIN = Owner - Appointment Set or Warm Lead Callback.
"""
import collections
import csv
import os
import re

from analysis.events import APPT, WARM, build

OUT = os.path.join("analysis", "features.csv")

# ── Note taxonomy, from the 2,092 notes actually written ──────────────────
NO_FLOORING = re.compile(
    r"do(?:es|s)?n'?[a-z]*\s*t?\s*do\s*(?:any\s*)?floor|do?e?n?s?t\s*do\s*floor"
    r"|no\s+floor|doesnt do floor|donest do floor|doenst do floor", re.I)
RETIRED = re.compile(
    r"retir|no longer trading|out of business|shut (?:it )?down|closed|"
    r"doesn'?t do anything now|deceased|passed away", re.I)
OUTSIDE = re.compile(r"outside\s*ta|out of (?:area|state)|wrong area", re.I)

BOOKED = re.compile(r"booked out|no capacity|cant handle|can'?t handle|"
                    r"fully booked|too busy|got a lot of", re.I)
COLD_CALL = re.compile(r"clocked it as a cold call|hung up$|^hung up", re.I)
ADVERTISING = re.compile(r"advertis|marketing|buy leads|another agency", re.I)
HEARD_PITCH = re.compile(r"heard the full pitch|not interested", re.I)


def classify(status, notes):
    """-> ('win'|'disqualified'|'pitch'|'noanswer'|'other', reason)"""
    n = notes or ""
    if status in (APPT, WARM):
        return "win", status
    if status == "Wrong Number":
        return "disqualified", "wrong number"
    if status == "Outside TA":
        return "disqualified", "outside TA"
    if status in ("No Answer", "Owner not reachable", "Gatekeeper Block"):
        return "noanswer", status
    if status.lower().startswith("owner - not interested"):
        if NO_FLOORING.search(n):
            return "disqualified", "doesn't do flooring"
        if RETIRED.search(n):
            return "disqualified", "retired / closed"
        if OUTSIDE.search(n):
            return "disqualified", "outside TA"
        if BOOKED.search(n):
            return "pitch", "booked out / no capacity"
        if ADVERTISING.search(n):
            return "pitch", "rejected advertising"
        if COLD_CALL.search(n):
            return "pitch", "hung up on cold call"
        if HEARD_PITCH.search(n):
            return "pitch", "heard pitch, declined"
        return "pitch", "not interested, unspecified"
    return "other", status


# ── Company-name signal ──────────────────────────────────────────────────
# The one feature available for every lead in the corpus, new or old, without
# another request. A business called "X Flooring" plainly does flooring; one
# called "X Construction" might.
NAME_FLOOR = re.compile(
    r"\bfloor|flooring|hardwood|\btile\b|tiles|carpet|vinyl|laminate|\blvp\b"
    r"|\blvt\b|linoleum|terrazzo|refinish|\bgrout\b|marble|granite|stone", re.I)
NAME_REMODEL = re.compile(
    r"remodel|renovat|kitchen|bath\b|baths|bathroom|cabinet|countertop"
    r"|basement|interior|design", re.I)
NAME_GENERIC = re.compile(
    r"construction|contractor|builder|building|development|enterprise"
    r"|services|solutions|group|\bllc\b|\binc\b|company|\bco\b", re.I)


def name_class(company):
    c = company or ""
    floor = bool(NAME_FLOOR.search(c))
    remod = bool(NAME_REMODEL.search(c))
    if floor and remod:
        return "name: flooring + remodel"
    if floor:
        return "name: flooring"
    if remod:
        return "name: remodel"
    if NAME_GENERIC.search(c):
        return "name: generic trade"
    return "name: no signal"


def rate_table(rows, keyfn, min_n=40):
    """win% and disqualified% per bucket, counts first so nothing is averaged."""
    agg = collections.defaultdict(collections.Counter)
    for r in rows:
        agg[keyfn(r)][r["bucket"]] += 1
        agg[keyfn(r)]["n"] += 1
    out = []
    for k, c in agg.items():
        if c["n"] < min_n:
            continue
        contacted = c["n"] - c["noanswer"]
        out.append({
            "bucket": k, "n": c["n"], "contacted": contacted,
            "win": c["win"], "disq": c["disqualified"], "pitch": c["pitch"],
            "win_per_100": 100 * c["win"] / c["n"],
            "disq_per_100": 100 * c["disqualified"] / c["n"],
            "win_of_contacted": (100 * c["win"] / contacted) if contacted else 0,
        })
    return sorted(out, key=lambda r: -r["win_per_100"])


def show(title, table):
    print("\n{}".format(title))
    print("{:<30} {:>6} {:>7} {:>6} {:>8} {:>9}".format(
        "bucket", "dials", "win/100", "win", "disq/100", "disq"))
    for r in table:
        print("{:<30} {:>6,} {:>7.2f} {:>6} {:>8.2f} {:>6}".format(
            r["bucket"], r["n"], r["win_per_100"], r["win"],
            r["disq_per_100"], r["disq"]))


def main():
    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]

    rows = []
    for e in dials:
        bucket, reason = classify(e["status"], e["notes"])
        rows.append(dict(e, bucket=bucket, reason=reason,
                         name_class=name_class(e["company"])))

    print("OUTCOME MIX over {:,} verified dials".format(len(rows)))
    bb = collections.Counter(r["bucket"] for r in rows)
    for b, n in bb.most_common():
        print("   {:>6,}  {:>5.1f}%  {}".format(n, 100 * n / len(rows), b))

    print("\nDISQUALIFIED breakdown -- what a better list would have avoided:")
    dq = collections.Counter(r["reason"] for r in rows
                             if r["bucket"] == "disqualified")
    for reason, n in dq.most_common():
        print("   {:>5,}  {}".format(n, reason))
    print("   {:>5,}  TOTAL  ({:.1f}% of all dials)".format(
        bb["disqualified"], 100 * bb["disqualified"] / len(rows)))

    print("\nPITCH breakdown -- scoring cannot fix these:")
    for reason, n in collections.Counter(
            r["reason"] for r in rows if r["bucket"] == "pitch").most_common():
        print("   {:>5,}  {}".format(n, reason))

    show("BY COMPANY-NAME SIGNAL", rate_table(rows, lambda r: r["name_class"]))
    show("BY STATE (>=120 dials)",
         rate_table(rows, lambda r: r["st"] or "?", min_n=120))
    show("BY TIER AS CURRENTLY SCORED",
         rate_table(rows, lambda r: r["tier"] or "(blank)"))

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[
            "phone", "caller", "status", "bucket", "reason", "name_class",
            "st", "company", "owner", "tier"], extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print("\nper-dial feature table -> {}".format(OUT))


if __name__ == "__main__":
    main()
