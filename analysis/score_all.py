# -*- coding: utf-8 -*-
"""Score the whole 111,665-lead corpus and split called from never-called.

WHAT COUNTS AS "ALREADY CALLED"
Any phone carrying a status in any of the 12 caller sheets -- including the
ones with no column-J timestamp.

That is deliberately broader than the measurement rule. For FITTING a model,
an unstamped status is not a verified dial and gets skipped (rule 1), because
you cannot prove it happened. For EXCLUDING a lead from a fresh list the
burden runs the other way: somebody typed a disposition on that row, so the
odds are it was touched, and handing it to a caller as brand new risks a
second call to a business that already said no. 1,460 rows sit in that gap and
they are excluded here and counted separately.

OUTPUT
  scored_never_called.csv   ranked, every scoring input visible
  called_already.csv        kept separate, as asked, with who called it and
                            what happened
  scored_all.csv            everything, with the flags, for slicing

Every row carries assigned_to, because "never called" and "unassigned" are
different things: ~41,000 leads sit unworked inside somebody's live sheet, and
issuing those as new would have two callers on one number.
"""
import collections
import csv
import os
import re

from analysis.events import APPT, WARM, build
from analysis.model_v11 import fit, score
from analysis.build_v11 import to_ist_window, yrs_band
from scoring.niche import is_in_niche, why_excluded
from scripts.build_hires_oct import NON_GEOGRAPHIC_NPA
from scripts.cull_offniche import cull_label, slugify

MASTER = os.path.join("data", "out", "master_sheet.csv")
PARKED = os.path.join("data", "out", "parked_landlines.csv")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")
OUT = os.path.join("data", "out", "scored")

COLUMNS = [
    "rank", "v11_score", "phone", "company", "owner", "city", "state",
    "area_code", "call_at_ist", "phone_type", "bbb_category", "service_class",
    "years_in_business", "years_band", "website", "niche", "reject_reason",
    "called", "called_by", "called_status", "called_notes", "assigned_to",
]


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


def load_all():
    """phone -> every attribute needed to score and to explain the score."""
    rows = {}

    def add(d, rec):
        if d in rows:
            return
        rows[d] = rec

    with open(OWNERS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["phone_biz"])
            if len(d) != 10:
                continue
            add(d, {
                "phone": d,
                "company": (r.get("company_name") or "").strip(),
                "owner": " ".join(x for x in [
                    (r.get("owner_first") or "").strip(),
                    (r.get("owner_last") or "").strip()] if x),
                "city": (r.get("city") or "").strip(),
                "state": (r.get("state") or "").strip().upper(),
                "call_at_ist": (r.get("call_at_ist") or "").strip(),
                "bbb_category": slugify(r.get("bbb_category")),
                "years_in_business": "", "website": "",
            })

    with open(CORPUS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r.get("phone_normalized") or r.get("phone_biz"))
            if len(d) != 10:
                continue
            blob = str(r.get("business_categories") or "")
            add(d, {
                "phone": d,
                "company": (r.get("company_name") or "").strip(),
                "owner": " ".join(x for x in [
                    (r.get("owner_first") or "").strip(),
                    (r.get("owner_last") or "").strip()] if x),
                "city": (r.get("city") or "").strip(),
                "state": (r.get("state") or "").strip().upper(),
                "call_at_ist": (r.get("call_at_ist") or "").strip(),
                "bbb_category": slugify(blob.split(",")[0] if blob else ""),
                "years_in_business": r.get("years_in_business") or "",
                "website": (r.get("website") or "").strip(),
            })

    # phone type comes off the two post-landline-split files
    for path, label in ((MASTER, None), (PARKED, "landline")):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = digits(r["Phone"])
                if d not in rows:
                    continue
                rows[d]["phone_type"] = label or (r.get("Phone Type") or "")
                if not rows[d]["call_at_ist"]:
                    rows[d]["call_at_ist"] = (r.get("Call At (IST)") or "").strip()
    return rows


def verdict(rec):
    """Is this lead dialable at all, and if not, why."""
    if rec["phone"][:3] in NON_GEOGRAPHIC_NPA:
        return "reject", "non-geographic area code"
    lab = cull_label(rec["company"])
    if lab:
        return "reject", "company name: {}".format(lab)
    cat = rec["bbb_category"]
    if not cat:
        return "reject", "no BBB category"
    if not is_in_niche(cat):
        return "reject", "off-niche: {}".format(why_excluded(cat) or cat)
    return "keep", ""


def main():
    os.makedirs(OUT, exist_ok=True)
    model = fit()
    excluded = set(model["excluded_categories"])

    rows = load_all()
    print("corpus loaded {:,}".format(len(rows)))

    # ── who has been called, and who holds what ─────────────────────────
    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]
    verified = {}
    for e in sorted(dials, key=lambda x: x["ts"]):
        prev = verified.get(e["phone"])
        if prev is not None and prev["status"] in (APPT, WARM) \
                and e["status"] not in (APPT, WARM):
            continue
        verified[e["phone"]] = e

    # Unstamped statuses: not provable dials, but still excluded from a fresh
    # list. See the module docstring.
    unstamped = {}
    import json as _json
    import glob as _glob
    from analysis.events import (C_PHONE, C_STATUS, C_TS, C_NOTES,
                                 LEGACY_ALIAS, cell, parse_ts)
    for p in sorted(_glob.glob(os.path.join("analysis", "raw", "*.json"))):
        with open(p, encoding="utf-8") as f:
            sh = _json.load(f)
        for row in (sh.get("Active Leads") or [])[1:]:
            d = digits(cell(row, C_PHONE))
            st = str(cell(row, C_STATUS) or "").strip()
            if len(d) != 10 or not st:
                continue
            if parse_ts(cell(row, C_TS)) is not None:
                continue
            unstamped.setdefault(d, {
                "caller": sh["caller"],
                "status": LEGACY_ALIAS.get(st, st),
                "notes": str(cell(row, C_NOTES) or "").strip()})

    assigned = {ph: a["src_caller"] for ph, a in leads.items()}
    print("verified dials {:,} on {:,} leads".format(len(dials), len(verified)))
    print("unstamped statuses, excluded anyway {:,}".format(
        len([d for d in unstamped if d not in verified])))
    print("leads sitting in some caller sheet {:,}".format(len(assigned)))

    out = []
    for d, rec in rows.items():
        v, reason = verdict(rec)
        if v == "keep" and rec["bbb_category"] in excluded:
            v, reason = "reject", "high-disqualification category"
        band = yrs_band(rec.get("years_in_business"))
        s = (score(model, rec["bbb_category"], rec["state"], band)
             if v == "keep" else 0.0)
        e = verified.get(d)
        u = unstamped.get(d)
        out.append({
            "v11_score": round(s, 3), "phone": d,
            "company": rec["company"], "owner": rec["owner"],
            "city": rec["city"], "state": rec["state"], "area_code": d[:3],
            "call_at_ist": to_ist_window(rec.get("call_at_ist")),
            "phone_type": rec.get("phone_type", ""),
            "bbb_category": rec["bbb_category"],
            "service_class": rec["bbb_category"],
            "years_in_business": rec.get("years_in_business", ""),
            "years_band": band, "website": rec.get("website", ""),
            "niche": v, "reject_reason": reason,
            "called": "yes" if (e or u) else "no",
            "called_by": e["caller"] if e else (u["caller"] if u else ""),
            "called_status": e["status"] if e else (u["status"] if u else ""),
            "called_notes": (e["notes"] if e else (u["notes"] if u else "")),
            "assigned_to": assigned.get(d, ""),
        })

    out.sort(key=lambda r: -r["v11_score"])
    for i, r in enumerate(out, 1):
        r["rank"] = i

    never = [r for r in out if r["called"] == "no" and r["niche"] == "keep"]
    called = [r for r in out if r["called"] == "yes"]

    def write(path, data):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)
        print("   {:>7,}  {}".format(len(data), path))

    print("\nwritten:")
    write(os.path.join(OUT, "scored_all.csv"), out)
    write(os.path.join(OUT, "scored_never_called.csv"), never)
    write(os.path.join(OUT, "called_already.csv"), called)

    # ── report ──────────────────────────────────────────────────────────
    print("\nof {:,} leads in the corpus".format(len(out)))
    print("   already called            {:>7,}".format(len(called)))
    print("   rejected, off-niche etc.  {:>7,}".format(
        sum(1 for r in out if r["niche"] == "reject")))
    print("   NEVER CALLED + IN NICHE   {:>7,}".format(len(never)))
    print("      of those, unassigned   {:>7,}".format(
        sum(1 for r in never if not r["assigned_to"])))
    print("      sitting in a sheet     {:>7,}".format(
        sum(1 for r in never if r["assigned_to"])))

    print("\nreject reasons:")
    for k, n in collections.Counter(
            r["reject_reason"] for r in out if r["niche"] == "reject").most_common(8):
        print("   {:>7,}  {}".format(n, k))

    print("\nwhat was already called, by disposition:")
    for k, n in collections.Counter(r["called_status"] for r in called).most_common(9):
        print("   {:>6,}  {}".format(n, k))

    print("\nnever-called pool by phone type:")
    for k, n in collections.Counter(r["phone_type"] for r in never).most_common():
        print("   {:>7,}  {}".format(n, k or "(unknown)"))

    print("\nnever-called pool, score deciles:")
    n = len(never)
    for i in range(10):
        chunk = never[i * n // 10:(i + 1) * n // 10]
        if chunk:
            print("   decile {:>2}  score {:.2f} - {:.2f}   {:,} leads".format(
                i + 1, chunk[-1]["v11_score"], chunk[0]["v11_score"], len(chunk)))

    mob = [r for r in never if r["phone_type"] == "mobile"]
    print("\ntop 24,000 mobile, never-called, in-niche: mean score {:.2f}"
          .format(sum(r["v11_score"] for r in mob[:24000]) / min(24000, len(mob))))
    print("baseline from history: {:.2f} wins/100".format(
        model["baseline"]["win"] * 100))


if __name__ == "__main__":
    main()
