# -*- coding: utf-8 -*-
"""Rebuild ONE flooring caller after the others stopped.

Danny, Harshit, Samad and Cassandra have stopped working, which changes what
the pool is. Their sheets are no longer being dialled, so every unworked lead
sitting in them is dead inventory -- it is held by nobody. Those release back
into the pool. That is the whole reason a 10,000-lead sheet is defensible here
where it was not for four callers: the pool got bigger and the number of
sheets dividing it went from four to one.

THREE CLASSES OF ROW FROM A STOPPED CALLER, AND THEY ARE NOT THE SAME
  unworked            released into the pool, allocated on merit
  worked, APPT/WARM   TRANSFERRED to the active caller with their history.
                      An appointment or a warm callback is live pipeline. Left
                      in a sheet nobody opens it is just lost -- 37 of them.
  worked, anything else   stays excluded. It was dialled; dialling it again
                      because the caller quit is how a business gets called
                      twice and starts saying so.

UMAR IS NOT A STOPPED CALLER. He is picking up basement work on a separate
sheet, and nothing here says he is off flooring, so his flooring sheet stands
and every phone in it stays out of this pool. If he IS coming off flooring,
add him to RELEASE and his unworked leads join the pool and his appointments
and warm callbacks transfer -- one line, but it is not a guess to make
unprompted, because getting it wrong puts two callers on 36 appointments.
"""
import collections
import csv
import json
import os

from analysis.events import APPT, WARM, build
from analysis.model_v11 import fit, score
from analysis.build_v11 import (OWNERS, CORPUS, digits, load_corpus_pool,
                                to_ist_window, yrs_band)
from scripts import hos_sheet
from scripts.build_hires_oct import PARKED_CSV, load_config
from scripts.cull_offniche import cull_label

OUT = os.path.join("data", "out", "sheets_solo")

# Sheets issued by another build in this same round. A niche sheet is built
# from a much scarcer pool -- 6,287 basement leads against 48,803 flooring --
# so when both builds want the same phone the niche sheet keeps it and
# flooring backfills from its reserve, which has 38,811 rows to spare.
#
# This exists because the first run of these two builds put 1,525 phones in
# both Yashas's flooring sheet and Umar's basement sheet. Each build correctly
# excluded every LIVE sheet; neither knew about the other's output.
ISSUED_DIRS = (os.path.join("data", "out", "sheets_basement"),)

CALLER = "Yashas"
RELEASE = ("Danny", "Harshit", "Samad", "Cassandra")
HOLD = ("Umar",)
TARGET = 10_000           # fresh leads, not sheet rows
MIN_PER_AC = 10
PARKED_CAP = 40

# Yashas is IST. Eastern and Central land at 6:30/7:30 PM his time; Mountain
# and Pacific are 8:30-11:30 PM. With four callers Danny took the late zones
# from Lagos, which is no longer an option, so the late windows are his or
# nobody's. They are included and ordered last -- a 10,000-lead sheet cannot
# be built out of two windows alone, and the alternative is leaving the whole
# Mountain/Pacific half of the country undialled.
EARLY = {"6:30 PM IST", "7:30 PM IST"}


def issued_elsewhere():
    """Phones already placed in a sheet by another build this round."""
    from openpyxl import load_workbook
    import glob
    out = set()
    for d in ISSUED_DIRS:
        for p in glob.glob(os.path.join(d, "*.xlsx")):
            wb = load_workbook(p, read_only=True)
            for tab in ("Active Leads", "Landline - Parked"):
                if tab not in wb.sheetnames:
                    continue
                for r in list(wb[tab].iter_rows(values_only=True))[1:]:
                    ph = digits(r[7] if len(r) > 7 else "")
                    if len(ph) == 10:
                        out.add(ph)
            wb.close()
            print("   {:>7,} phones issued in {}".format(
                len(out), os.path.basename(p)))
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    model = fit()
    market, rules, geo = load_config()

    ev, appts, leads, counts = build()
    dials = [e for e in ev if not e["desk_screen"]]

    worked = {}
    for e in sorted(dials, key=lambda x: x["ts"]):
        prev = worked.get(e["phone"])
        if prev is not None and prev["status"] in (APPT, WARM) \
                and e["status"] not in (APPT, WARM):
            continue
        worked[e["phone"]] = e
    print("verified dials {:,}   distinct worked leads {:,}".format(
        len(dials), len(worked)))

    # Only the callers still working hold inventory.
    held = set()
    for ph, a in leads.items():
        if a["src_caller"] in HOLD:
            held.add(ph)
    released = {ph for ph, a in leads.items()
                if a["src_caller"] in RELEASE and ph not in worked
                and ph not in held}
    print("held by {} (sheet stands), excluded {:,}".format(
        "/".join(HOLD), len(held)))
    print("released by {} (stopped), back in the pool {:,}".format(
        "/".join(RELEASE), len(released)))

    print("already issued by another build this round:")
    issued = issued_elsewhere()

    pool, stats = load_corpus_pool(held | issued, model)
    for k, v in stats.most_common():
        print("   rejected, {:<20} {:,}".format(k, v))
    print("scoreable pool {:,}".format(len(pool)))

    # ── preservation and transfer ────────────────────────────────────────
    def hydrate(ph, e):
        rec = pool.pop(ph, None)
        if rec is None:
            a = leads.get(ph, {})
            rec = {"Phone": ph, "Area Code": ph[:3],
                   "Company": a.get("company", ""), "City": a.get("city", ""),
                   "ST": a.get("st", ""), "Owner": a.get("owner", ""),
                   "Website": a.get("website", ""),
                   "Call At": to_ist_window(a.get("callat", "")),
                   "Reviews": "", "Tier": "", "_ptype": "", "_cat": "",
                   "_years": "", "_accredited": "", "_designation": "",
                   "_category": "", "_categories": "", "_v11": 0.0}
        rec["Call At"] = to_ist_window(rec.get("Call At"))
        rec["STATUS"] = e["status"]
        rec["Call Date (IST)"] = e["ts"].strftime("%d %b  %I:%M %p").lstrip("0")
        rec["Notes"] = e["notes"]
        rec["Callback"] = ""
        rec["_preserved"] = True
        return rec

    preserved, transferred = [], []
    for ph, e in worked.items():
        if e["caller"] == CALLER:
            preserved.append(hydrate(ph, e))
        elif e["caller"] in RELEASE and e["status"] in (APPT, WARM):
            rec = hydrate(ph, e)
            rec["_from"] = e["caller"]
            # The note has to say who booked it or the new caller opens the
            # call with no idea why this business is warm.
            rec["Notes"] = "[from {}] {}".format(e["caller"], e["notes"]).strip()
            transferred.append(rec)
        else:
            pool.pop(ph, None)      # dialled by someone else: do not re-issue

    anchors = collections.Counter(
        r["Area Code"] for r in preserved + transferred)
    print("\npreserved for {:<8} {:,} worked rows".format(CALLER, len(preserved)))
    tb = collections.Counter(r["_from"] for r in transferred)
    print("transferred in         {:,} live appointments/warm callbacks".format(
        len(transferred)))
    for k, v in tb.most_common():
        print("   {:>4} from {}".format(v, k))
    st = collections.Counter(r["STATUS"] for r in preserved + transferred)
    for k, v in st.most_common(4):
        print("   {:>5,}  {}".format(v, k))

    # ── allocation, area-code atomic ────────────────────────────────────
    windows = {}
    byc = collections.defaultdict(collections.Counter)
    for rec in pool.values():
        byc[rec["Area Code"]][rec["Call At"]] += 1
    for c, w in byc.items():
        windows[c] = w.most_common(1)[0][0]
    sizes = collections.Counter(r["Area Code"] for r in pool.values())

    value = {}
    for ac in sizes:
        rows = [r for r in pool.values() if r["Area Code"] == ac]
        value[ac] = sum(r["_v11"] for r in rows) / len(rows)

    # One caller, so there is no contention. Order is EARLY WINDOW FIRST, then
    # codes he already has history in, then score.
    #
    # The window term is not cosmetic. Sorting on history first produced a
    # sheet that was 77% 8:30-9:30 PM IST, because the released inventory is
    # mostly Danny's -- he worked Mountain and Pacific from Lagos, where those
    # land in the afternoon. In IST they are the middle of the night. There are
    # 29,398 Eastern/Central leads in the pool against a 10,000 target, so the
    # late windows do not have to be touched at all.
    owners, taken = set(), 0
    order = sorted(sizes, key=lambda a: (0 if windows[a] in EARLY else 1,
                                         -anchors.get(a, 0), -value[a]))
    for ac in order:
        if sizes[ac] < MIN_PER_AC or taken + sizes[ac] > TARGET:
            continue
        owners.add(ac)
        taken += sizes[ac]
    print("\nallocated {:,} fresh leads across {} area codes".format(
        taken, len(owners)))

    rows = preserved + transferred + [r for r in pool.values()
                                      if r["Area Code"] in owners]
    for r in rows:
        b, p, fitv, s = hos_sheet.score(r, geo)
        r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fitv, s

    # Worked rows first so his own history and the inherited pipeline sit at
    # the top of the sheet, then fresh leads by score inside each window, with
    # the early windows before the late ones.
    def key(r):
        return (0 if r.get("_preserved") else 1,
                0 if r["Call At"] in EARLY else 1,
                r["Call At"], -r["_v11"])
    rows.sort(key=key)

    bench = []
    percode = collections.Counter()
    with open(PARKED_CSV, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            ac = d[:3]
            # `issued` matters here too: the other build's bench is a dial list
            # the moment someone uses promoteParked(), so a phone benched twice
            # is a double-dial waiting to happen. 350 were, before this.
            if len(d) != 10 or ac not in owners or d in worked or d in held \
                    or d in issued:
                continue
            if percode[ac] >= PARKED_CAP or cull_label(r.get("Company") or ""):
                continue
            rec = {"Phone": d, "Area Code": ac,
                   "Company": (r.get("Company") or "").strip(),
                   "City": (r.get("City") or "").strip(),
                   "ST": (r.get("ST") or "").strip().upper(),
                   "Owner": (r.get("Owner") or "").strip(),
                   "Website": "", "Call At": (r.get("Call At (IST)") or "").strip(),
                   "Reviews": "", "STATUS": "", "Call Date (IST)": "",
                   "Notes": "", "Callback": "", "Tier": "Low",
                   "_ptype": "landline", "_cat": "", "_years": "",
                   "_accredited": "", "_designation": "", "_category": "",
                   "_categories": "", "_v11": 0.0}
            b, p, fitv, s = hos_sheet.score(rec, geo)
            rec["Tier"], rec["_priority"], rec["_fit"], rec["_score"] = b, p, fitv, s
            bench.append(rec)
            percode[ac] += 1

    fresh = [r for r in rows if not r.get("_preserved")]
    ac = collections.Counter(r["Area Code"] for r in fresh)
    print("\n{:<10} {:>8} {:>9} {:>7} {:>7} {:>9} {:>7}".format(
        "caller", "rows", "preserved", "codes", "min/ac", "mean v11", "bench"))
    print("{:<10} {:>8,} {:>9,} {:>7} {:>7} {:>9.2f} {:>7,}".format(
        CALLER, len(rows), len(preserved) + len(transferred), len(ac),
        min(ac.values()) if ac else 0,
        sum(r["_v11"] for r in fresh) / max(len(fresh), 1), len(bench)))
    assert not ac or min(ac.values()) >= MIN_PER_AC

    print("\nfresh leads by window:")
    for w, n in collections.Counter(r["Call At"] for r in fresh).most_common():
        print("   {:>7,}  {}{}".format(n, w, "" if w in EARLY else "   (late)"))

    hos_sheet.write_workbook(
        os.path.join(OUT, "HOS - Flooring - {}.xlsx".format(CALLER)),
        CALLER, rows, bench, market, rules)

    # Everything released but not allocated, ranked, for the next issue.
    res = os.path.join(OUT, "flooring_reserve_ranked.csv")
    left = [r for r in pool.values() if r["Area Code"] not in owners]
    left.sort(key=lambda r: -r["_v11"])
    cols = ["Phone", "Company", "City", "ST", "Area Code", "Call At",
            "_category", "_ptype", "_years", "_v11"]
    with open(res, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(left)
    print("\nreserve {:,} dialable, unallocated -> {}".format(len(left), res))
    print("baseline {:.2f} wins/100 historical; this sheet projects {:.2f}"
          .format(model["baseline"]["win"] * 100,
                  sum(r["_v11"] for r in fresh) / max(len(fresh), 1)))

    with open(os.path.join(OUT, "model_card.json"), "w", encoding="utf-8") as f:
        json.dump({"fitted_on": model["fitted_on"],
                   "baseline": model["baseline"],
                   "caller": CALLER, "target_fresh": TARGET,
                   "released_from": list(RELEASE), "held_by": list(HOLD),
                   "transferred_in": len(transferred),
                   "excluded_categories": model["excluded_categories"]}, f,
                  indent=1)


if __name__ == "__main__":
    main()
