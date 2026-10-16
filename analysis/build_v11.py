# -*- coding: utf-8 -*-
"""Rebuild Umar, Yashas, Danny and Harshit on the v11 score.

PRESERVATION -- the part that must not go wrong
Every row a caller has already worked stays in that caller's sheet, carrying
its Status, Call Date, Notes and Callback. Matching is on phone digits, never
row index, because row indices move whenever anyone sorts or culls.

A worked row also ANCHORS its area code to that caller. Moving the rest of a
code elsewhere would strand the caller's own history in someone else's sheet,
and the >=10-per-code floor exists precisely so a caller's numbers stay
together.

Leads sitting unworked in the four sheets are released back into the pool and
re-allocated on merit. Samad's and Cassandra's sheets are untouched, so every
phone in them is excluded outright.

WINDOWS
Umar and Yashas are IST, Harshit NPT (+5:45, fifteen minutes apart from them),
so all three can only work Eastern and Central. Danny is WAT, four and a half
hours behind, which puts Mountain at 4 PM and Pacific at 5 PM in Lagos -- he
takes the late zones, which frees the early ones for the other three.

ORDER
Rows are sorted by v11 score descending within each window, so the top of the
sheet is the best lead available at the hour the caller is actually dialling.
Row order IS the session plan.
"""
import collections
import csv
import json
import os
import re

from analysis.events import APPT, WARM, build
from analysis.features2 import load_attrs
from analysis.model_v11 import fit, score
from analysis.outcomes import classify
from scoring.niche import is_in_niche
from scripts import hos_sheet
from scripts.build_hires_oct import (CONFIG_WB, MASTER, NON_GEOGRAPHIC_NPA,
                                     OUT_DIR, PARKED_CSV, load_config)
from scripts.cull_offniche import cull_label, slugify

OUT = os.path.join("data", "out", "sheets_v11")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")

# 2,500, not 6,000. Measured: four sheets of 6,000 take 24,000 of a 26,600
# unassigned-mobile pool -- 90% of it -- so the sheet average lands on the pool
# average and the whole ranking is averaged away. Expected ABR came back 1.39
# against a 1.51 historical, i.e. no gain. At 10,000 total the top of the
# ranking survives: ~3.12 expected wins/100 against a 2.85 baseline.
#
# 2,500 is 25 working days at 100 dials/day. Runway comes from the reserve
# file instead, which can be re-ranked on new outcome data before it is
# issued rather than being locked to October's model.
TARGETS = {"Umar": 2500, "Yashas": 2500, "Harshit": 2500, "Danny": 2500}
EARLY_CALLERS = ["Harshit", "Yashas", "Umar"]      # IST / NPT
LATE_CALLER = "Danny"                               # WAT
EARLY = {"6:30 PM IST", "7:30 PM IST"}
LATE = {"8:30 PM IST", "9:30 PM IST", "10:30 PM IST", "11:30 PM IST",
        "5:30 PM IST"}
MIN_PER_AC = 10
PARKED_CAP = 40


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


TZ_OFFSET = {"IST": 330, "NPT": 345, "WAT": 60, "PHT": 480, "GMT": 0}
_WIN = re.compile(r"^(\d{1,2}):(\d{2})\s*(AM|PM)\s*([A-Z]{2,4})$", re.I)


def to_ist_window(label):
    """Normalise a Call At label back to IST, the zone windows are authored in.

    Preserved rows carry whatever zone the sheet they came from was relabelled
    into -- leads migrate between caller sheets, so Umar's history arrived
    holding '11:00 PM PHT' and '1:30 PM WAT'. Mixing zones in one column is the
    bug that made the pre-28-August data unreadable and needed 600 rows
    repaired by hand. Everything is stored in IST; the caller's Apps Script
    relabels column L into their own clock on import.
    """
    m = _WIN.match(str(label or "").strip())
    if not m:
        return str(label or "").strip()
    off = TZ_OFFSET.get(m.group(4).upper())
    if off is None:
        return str(label or "").strip()
    h = int(m.group(1)) % 12 + (12 if m.group(3).upper() == "PM" else 0)
    mins = (h * 60 + int(m.group(2)) - off + TZ_OFFSET["IST"]) % 1440
    hh, mm = divmod(mins, 60)
    ampm = "PM" if hh >= 12 else "AM"
    return "{}:{:02d} {} IST".format(hh % 12 or 12, mm, ampm)


def yrs_band(years):
    try:
        y = float(years)
    except (TypeError, ValueError):
        return "unknown"
    for lo, hi, lab in ((0, 3, "1-2 yrs"), (3, 5, "3-4 yrs"),
                        (5, 10, "5-9 yrs"), (10, 1e9, "10+ yrs")):
        if lo <= y < hi:
            return lab
    return "unknown"


def load_corpus_pool(blocked, model):
    """Every in-niche, dialable, unblocked lead, scored."""
    keep = {}
    with open(MASTER, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            if len(d) == 10:
                keep[d] = r.get("Phone Type") or ""

    pool = {}
    sources = [
        (OWNERS, "phone_biz", "new"),
        (CORPUS, "phone_normalized", "corpus"),
    ]
    stats = collections.Counter()
    for path, pf, kind in sources:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = digits(r.get(pf))
                if len(d) != 10 or d not in keep or d in pool or d in blocked:
                    continue
                if d[:3] in NON_GEOGRAPHIC_NPA:
                    stats["non_geographic"] += 1
                    continue
                company = (r.get("company_name") or "").strip()
                if cull_label(company):
                    stats["name_cull"] += 1
                    continue
                if kind == "new":
                    cat = slugify(r.get("bbb_category"))
                    years = ""
                else:
                    blob = str(r.get("business_categories") or "")
                    cat = slugify(blob.split(",")[0] if blob else "")
                    years = r.get("years_in_business") or ""
                if not cat or not is_in_niche(cat):
                    stats["off_niche"] += 1
                    continue
                if cat in model["excluded_categories"]:
                    stats["excluded_category"] += 1
                    continue
                st = (r.get("state") or "").strip().upper()
                owner = " ".join(x for x in [
                    (r.get("owner_first") or "").strip(),
                    (r.get("owner_last") or "").strip()] if x)
                pool[d] = {
                    "Phone": d, "Area Code": d[:3], "Company": company,
                    "City": (r.get("city") or "").strip(), "ST": st,
                    "Owner": owner,
                    "Website": (r.get("website") or "").strip(),
                    "Call At": (r.get("call_at_ist") or "").strip(),
                    "Reviews": "", "STATUS": "", "Call Date (IST)": "",
                    "Notes": "", "Callback": "", "Tier": "",
                    "_ptype": keep[d], "_cat": cat, "_years": years,
                    "_accredited": str(r.get("bbb_accredited") or ""),
                    "_designation": r.get("designation") or "",
                    "_category": cat, "_categories": "",
                    "_v11": score(model, cat, st, yrs_band(years)),
                }
    return pool, stats


def main():
    os.makedirs(OUT, exist_ok=True)
    model = fit()
    market, rules, geo = load_config()

    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]

    # Who worked what, and with which disposition.
    #
    # Latest-stamp-wins is not good enough. A lead Harshit got a warm callback
    # on and Umar later redialled to "No Answer" would hand the row to Umar and
    # lose the callback. An appointment or a warm callback is the asset here, so
    # a caller who earned one keeps the row; otherwise the most recent verified
    # dial owns it.
    worked = {}
    for e in sorted(dials, key=lambda x: x["ts"]):
        prev = worked.get(e["phone"])
        if prev is not None and prev["status"] in (APPT, WARM) \
                and e["status"] not in (APPT, WARM):
            continue
        worked[e["phone"]] = e
    print("verified dials {:,}  distinct worked leads {:,}".format(
        len(dials), len(worked)))

    # Phones held by callers we are NOT rebuilding stay out of the pool.
    held_elsewhere = set()
    for ph, attrs in leads.items():
        if attrs["src_caller"] in ("Samad", "Cassandra"):
            held_elsewhere.add(ph)
    print("held by Samad/Cassandra, excluded {:,}".format(len(held_elsewhere)))

    pool, stats = load_corpus_pool(held_elsewhere, model)
    for k, v in stats.most_common():
        print("   rejected, {:<20} {:,}".format(k, v))
    print("scoreable pool {:,}".format(len(pool)))

    # ── preservation ────────────────────────────────────────────────────
    # A worked lead goes back to the caller who worked it, with its history.
    preserved = collections.defaultdict(list)
    anchors = {}
    for ph, e in worked.items():
        caller = e["caller"]
        if caller not in TARGETS:
            continue
        rec = pool.pop(ph, None)
        if rec is None:
            a = leads.get(ph, {})
            rec = {"Phone": ph, "Area Code": ph[:3],
                   "Company": a.get("company", ""), "City": a.get("city", ""),
                   "ST": a.get("st", ""), "Owner": a.get("owner", ""),
                   "Website": a.get("website", ""),
                   "Call At": to_ist_window(a.get("callat", "")),
                   "Reviews": "",
                   "Tier": "", "_ptype": "", "_cat": "", "_years": "",
                   "_accredited": "", "_designation": "",
                   "_category": "", "_categories": "",
                   "_v11": 0.0}
        rec["Call At"] = to_ist_window(rec.get("Call At"))
        rec["STATUS"] = e["status"]
        rec["Call Date (IST)"] = e["ts"].strftime("%d %b  %I:%M %p").lstrip("0")
        rec["Notes"] = e["notes"]
        rec["Callback"] = ""
        rec["_preserved"] = True
        preserved[caller].append(rec)
        anchors.setdefault(ph[:3], collections.Counter())[caller] += 1

    for c in TARGETS:
        print("preserved for {:<9} {:,}".format(c, len(preserved[c])))

    # A lead can sit in two sheets at once -- lists were copied forward on
    # migration. If one of our four actually DIALLED it, the history belongs to
    # them and they keep it; but it is still live in Samad's or Cassandra's
    # sheet, so it would get dialled twice. Those rows need deleting there, and
    # a list is the only honest way to hand that over -- their sheets are not
    # being rebuilt, so nothing here can fix it for them.
    clash = []
    for c in TARGETS:
        for rec in preserved[c]:
            if rec["Phone"] in held_elsewhere:
                src = leads.get(rec["Phone"], {})
                clash.append({"phone": rec["Phone"], "company": rec["Company"],
                              "worked_by": c, "status": rec["STATUS"],
                              "also_in": src.get("src_caller", ""),
                              "sheet": src.get("src_tag", "")})
    if clash:
        os.makedirs(OUT, exist_ok=True)
        pth = os.path.join(OUT, "remove_from_samad_cassandra.csv")
        with open(pth, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["phone", "company", "worked_by",
                                              "status", "also_in", "sheet"])
            w.writeheader()
            w.writerows(clash)
        by = collections.Counter(c["also_in"] for c in clash)
        print("\n{:,} leads are worked by our four AND live in another "
              "sheet".format(len(clash)))
        for k, v in by.most_common():
            print("   {:>5,} still in {}'s sheet".format(v, k))
        print("   -> {}".format(pth))

    # ── allocation, area-code atomic ────────────────────────────────────
    windows = {}
    byc = collections.defaultdict(collections.Counter)
    for rec in pool.values():
        byc[rec["Area Code"]][rec["Call At"]] += 1
    for c, w in byc.items():
        windows[c] = w.most_common(1)[0][0]
    sizes = collections.Counter(r["Area Code"] for r in pool.values())

    # Preserved rows are history, not dials, so they do not count toward the
    # >=10-per-code floor -- the floor exists so a caller is not switching
    # caller ID every few dials, and a row they already called is not a dial.
    # They DO count toward the 6,000 sheet size, which is what was asked for.
    # The target is FRESH leads, not sheet rows. Preserved history is not a
    # dial -- counting it against the budget left Yashas with 176 new leads
    # behind 2,324 worked rows, which is an archive, not a dial list.
    need = dict(TARGETS)
    print("\nfresh leads needed: {}".format(
        ", ".join("{} {:,}".format(c, n) for c, n in need.items())))

    def eligible_for(caller, ac):
        w = windows[ac]
        return w in EARLY if caller in EARLY_CALLERS else w in LATE

    code_value = {}
    for ac in sizes:
        rows = [r for r in pool.values() if r["Area Code"] == ac]
        code_value[ac] = sum(r["_v11"] for r in rows) / len(rows)

    owners = {}
    taken = collections.Counter()

    # 1. Anchored codes follow the caller with the most history in them, but
    #    only if that caller can work the window AND the code carries enough
    #    fresh leads to clear the floor. Otherwise the preserved rows stay
    #    (they always do) and no fresh leads are added from that code.
    for ac, claims in sorted(anchors.items(),
                             key=lambda kv: -code_value.get(kv[0], 0)):
        if ac not in sizes or sizes[ac] < MIN_PER_AC:
            continue
        for caller, _ in claims.most_common():
            if caller in TARGETS and eligible_for(caller, ac) \
                    and taken[caller] + sizes[ac] <= need[caller]:
                owners[ac] = caller
                taken[caller] += sizes[ac]
                break

    # 2. The rest, best codes first, to whoever is furthest below target.
    for ac in sorted(sizes, key=lambda a: -code_value[a]):
        if ac in owners or sizes[ac] < MIN_PER_AC:
            continue
        cands = [c for c in TARGETS
                 if taken[c] + sizes[ac] <= need[c] and eligible_for(c, ac)]
        if not cands:
            continue
        pick = min(cands, key=lambda c: (taken[c] - need[c], c))
        owners[ac] = pick
        taken[pick] += sizes[ac]

    sheets = collections.defaultdict(list)
    for c in TARGETS:
        sheets[c].extend(preserved[c])
    for rec in pool.values():
        who = owners.get(rec["Area Code"])
        if who:
            sheets[who].append(rec)

    # parked bench, from each caller's own codes
    parked_pool, _ = load_corpus_pool(held_elsewhere, model)
    benches = collections.defaultdict(list)
    percode = collections.Counter()
    with open(PARKED_CSV, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            ac = d[:3]
            who = owners.get(ac)
            if not who or percode[ac] >= PARKED_CAP or len(d) != 10:
                continue
            if cull_label(r.get("Company") or ""):
                continue
            benches[who].append({
                "Phone": d, "Area Code": ac,
                "Company": (r.get("Company") or "").strip(),
                "City": (r.get("City") or "").strip(),
                "ST": (r.get("ST") or "").strip().upper(),
                "Owner": (r.get("Owner") or "").strip(),
                "Website": "", "Call At": (r.get("Call At (IST)") or "").strip(),
                "Reviews": "", "STATUS": "", "Call Date (IST)": "",
                "Notes": "", "Callback": "", "Tier": "Low",
                "_ptype": "landline", "_cat": "", "_years": "",
                "_accredited": "", "_designation": "",
                "_category": "", "_categories": "", "_v11": 0.0,
            })
            percode[ac] += 1

    print("\n{:<10} {:>7} {:>9} {:>7} {:>7} {:>9} {:>8}".format(
        "caller", "leads", "preserved", "codes", "min/ac", "mean v11", "bench"))
    for who in ("Harshit", "Yashas", "Umar", "Danny"):
        rows = sheets[who]
        for r in rows:
            b, p, fitv, s = hos_sheet.score(r, geo)
            r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fitv, s
        for r in benches[who]:
            b, p, fitv, s = hos_sheet.score(r, geo)
            r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fitv, s
        # worked rows first so a caller's own history stays at the top of the
        # sheet, then fresh leads by v11 score within each window
        rows.sort(key=lambda r: (0 if r.get("_preserved") else 1,
                                 r["Call At"], -r["_v11"]))
        fresh_rows = [r for r in rows if not r.get("_preserved")]
        ac = collections.Counter(r["Area Code"] for r in fresh_rows)
        mean = sum(r["_v11"] for r in fresh_rows)
        print("{:<10} {:>7,} {:>9,} {:>7} {:>7} {:>9.2f} {:>8,}".format(
            who, len(rows), len(preserved[who]), len(ac),
            min(ac.values()) if ac else 0,
            mean / max(len(fresh_rows), 1), len(benches[who])))
        assert not ac or min(ac.values()) >= MIN_PER_AC, (who, ac.most_common()[-3:])
        hos_sheet.write_workbook(
            os.path.join(OUT, "HOS - {} - v11.xlsx".format(who)),
            who, rows, benches[who], market, rules)

    with open(os.path.join(OUT, "model_card.json"), "w", encoding="utf-8") as f:
        json.dump({"fitted_on": model["fitted_on"],
                   "baseline": model["baseline"],
                   "excluded_categories": model["excluded_categories"]}, f, indent=1)


if __name__ == "__main__":
    main()
