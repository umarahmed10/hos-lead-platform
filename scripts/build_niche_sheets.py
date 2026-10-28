# -*- coding: utf-8 -*-
"""Turn one niche sweep into Apps-Script-ready caller workbooks.

    python -m scripts.build_niche_sheets basement --callers Yashas,Umar
    python -m scripts.build_niche_sheets basement --callers A,B --per-caller 10000
    python -m scripts.build_niche_sheets basement --callers A,B --windows early

WHAT GETS DROPPED, AND WHY
  non-geographic NPA   toll-free/premium. npa_timezone has no 800/888 entry and
                       falls back to Eastern, so these look like ordinary
                       Eastern leads. 581 reached a dial list before this check.
  company-name cull    CULL_RULES, ported verbatim from the live Apps Script so
                       an offline cull and the in-sheet menu cannot disagree.
  already dialled      any phone carrying a status in any of the 12 caller
                       sheets, stamped or not.
  already assigned     any phone sitting in somebody's live sheet. "Never
                       called" and "unassigned" are different things, and
                       issuing an unworked row from another sheet puts two
                       callers on one number.
  landline             NANPA block-level verdict. Parked on the bench tab, not
                       deleted -- the verdict is ~70% right and a quarter of
                       them are real mobiles that ported.

ALLOCATION
Area-code-atomic: one code goes to exactly one caller, whole. That is what
makes the >=10-per-code floor hold, so a caller is not switching caller ID
every few dials. It costs roughly 4% of expected win rate against an
unconstrained slice, because a whole code arrives with its weak members
attached. Measured on the v11 build: reserve top-10,000 projected 3.04
wins/100 where the allocated sheets projected 2.92.

ORDER
By Call At window, then v11 score descending inside it. Row order is the
session plan: the top of the block is the best lead available at that hour.
"""
import argparse
import collections
import csv
import os
import re

from analysis.model_v11 import fit, score
from analysis.build_v11 import to_ist_window, yrs_band
from analysis.events import build as build_events
from scoring.niche import is_in_niche
from scripts import hos_sheet
from scripts.build_hires_oct import NON_GEOGRAPHIC_NPA, load_config
from scripts.cull_offniche import cull_label
from scripts.niche_sweep import load_spec

NICHE_DIR = os.path.join("data", "out", "niches")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")
MASTER = os.path.join("data", "out", "master_sheet.csv")
SCORED = os.path.join("data", "out", "scored", "scored_all.csv")

EARLY = {"6:30 PM IST", "7:30 PM IST"}
PARKED_PER_CODE_CAP = 40


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


def blocked_phones(release=()):
    """Phones that must not appear in a new sheet, with the reason.

    `release` names callers who have stopped working. A lead sitting unworked
    in a sheet nobody opens is held by nobody, so it goes back in the pool. A
    lead they actually DIALLED stays blocked regardless -- the business was
    called, and calling it again because the caller quit is how a business
    starts telling people it gets called twice.
    """
    release = set(release)
    out = {}
    dialled = set()
    csv.field_size_limit(10 ** 7)
    with open(SCORED, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["called"] == "yes":
                out[r["phone"]] = "called by " + (r["called_by"] or "?")
                dialled.add(r["phone"])
            elif r["assigned_to"] and r["assigned_to"] not in release:
                out[r["phone"]] = "in " + r["assigned_to"] + "'s sheet"
    # the live sheets are the authority on who is holding what
    ev, appts, leads, counts = build_events()
    for e in ev:
        if not e["desk_screen"]:
            dialled.add(e["phone"])
            out.setdefault(e["phone"], "called by " + e["caller"])
    for ph, a in leads.items():
        if a["src_caller"] in release and ph not in dialled:
            out.pop(ph, None)
            continue
        out.setdefault(ph, "in " + a["src_caller"] + "'s sheet")
    return out


def phone_types():
    t = {}
    with open(MASTER, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            if len(d) == 10:
                t[d] = (r.get("Phone Type") or "").lower()
    return t


def nanpa_table():
    """The packed NANPA block index, from the carrier-lookup tool.

    master_sheet.csv already carries a verdict for the 111,665 corpus leads,
    but a niche sweep is mostly net-new numbers that were never classified, so
    the table has to be loaded rather than looked up. 100% precision on
    "mobile"; the false-negative rate on landline is ~28% because number
    portability is not in any public dataset.
    """
    import sys
    sys.path.insert(0, r"C:\Users\umara\Desktop\hos\Tools\hos-carrier-lookup")
    import nanpa_index as ix
    return ix, ix.load()


def nanpa_type(phone, known, tbl):
    if phone in known and known[phone]:
        return known[phone]
    ix, table = tbl
    try:
        return ix.line_type(phone, table) or "unknown"
    except Exception:
        return "unknown"


def niche_rows(slug):
    """Net-new leads and corpus-confirmed leads, as one stream.

    Both files describe the same thing -- a business BBB returned for this
    niche's queries. The only difference is whether we already held the phone.
    A confirmed row is not a lesser lead; for a saturated corpus it is the
    ONLY way to know the business does this work, because BBB has no primary
    category for it at volume.
    """
    out = {}
    for fn, src in ((slug + "_leads.csv", "new"),
                    (slug + "_confirmed.csv", "confirmed")):
        path = os.path.join(NICHE_DIR, fn)
        if not os.path.exists(path):
            print("   (no {})".format(fn))
            continue
        n = 0
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = digits(r.get("phone_biz"))
                if len(d) != 10:
                    continue
                n += 1
                prev = out.get(d)
                if prev:
                    # same business matched by more than one term -- keep every
                    # term, it is the evidence the pitch is built on
                    if r.get("query") not in prev["_terms"]:
                        prev["_terms"].append(r.get("query") or "")
                    continue
                out[d] = {
                    "phone": d,
                    "company": (r.get("company_name") or "").strip(),
                    "city": (r.get("city") or "").strip(),
                    "state": (r.get("state") or "").strip().upper(),
                    "cat": r.get("bbb_category") or "",
                    "call_at": (r.get("call_at_ist") or "").strip(),
                    "_src": src,
                    "_terms": [r.get("query") or ""],
                }
        print("   {:>8,} rows from {}".format(n, fn))
    return out


def corpus_attrs():
    """years_in_business and the call window, for leads we already hold.

    The confirmed file comes off the search page, which does not carry years.
    The corpus does, for the 32,952 original leads, and years is a real
    predictor -- 1-2 yrs wins 4.52/100 against 2.56 at 10+.
    """
    at = {}
    csv.field_size_limit(10 ** 7)
    for path, pcol in ((SCORED, "phone"), (CORPUS, "phone_normalized")):
        if not os.path.exists(path):
            continue
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = digits(r.get(pcol) or r.get("phone_biz"))
                if len(d) != 10 or d in at:
                    continue
                at[d] = {
                    "years": r.get("years_in_business") or "",
                    "call_at": (r.get("call_at_ist")
                                or r.get("Call At (IST)") or "").strip(),
                    "owner": (r.get("owner") or "").strip(),
                    "website": (r.get("website") or "").strip(),
                }
    return at


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--callers", required=True,
                    help="comma-separated, in priority order")
    ap.add_argument("--per-caller", type=int, default=10000)
    ap.add_argument("--min-per-ac", type=int, default=10)
    ap.add_argument("--include-landline", action="store_true",
                    help="dial NANPA-landline numbers instead of benching "
                         "them. For a B2B cold call a landline IS the office "
                         "line, and the verdict is only ~70% right -- about a "
                         "quarter are mobiles that ported. Roughly doubles the "
                         "dialable pool. Off by default because the corpus was "
                         "split on the mobile-preferred rule.")
    ap.add_argument("--release", default="",
                    help="comma-separated callers who have STOPPED working. "
                         "Their unworked leads return to the pool; anything "
                         "they actually dialled stays excluded.")
    ap.add_argument("--parked-per-code", type=int, default=PARKED_PER_CODE_CAP,
                    help="cap on benched landlines per area code. The default "
                         "keeps a bench browsable next to a big Active Leads "
                         "tab; raise it when the dialable pool is small and "
                         "the bench is the runway.")
    ap.add_argument("--windows", choices=["all", "early"], default="all",
                    help="early = 6:30/7:30 PM IST only (Eastern+Central). "
                         "all = every window, so Mountain and Pacific rows "
                         "sit at 8:30-11:30 PM IST.")
    args = ap.parse_args()

    callers = [c.strip() for c in args.callers.split(",") if c.strip()]
    spec = load_spec(args.slug)
    market, rules, geo = load_config()
    model = fit()
    excluded_cats = set(model["excluded_categories"])

    ptypes = phone_types()
    tbl = nanpa_table()
    release = [c.strip() for c in args.release.split(",") if c.strip()]
    if release:
        print("released (stopped working): {}".format(", ".join(release)))
    blocked = blocked_phones(release)
    print("blocked (called or already assigned): {:,}".format(len(blocked)))
    print("")
    print("niche sources:")
    found = niche_rows(args.slug)
    attrs = corpus_attrs()
    print("   {:,} distinct businesses matched by this niche".format(len(found)))

    drop = collections.Counter()
    pool, parked = {}, {}
    for d, r in found.items():
        if d[:3] in NON_GEOGRAPHIC_NPA:
            drop["non-geographic area code"] += 1
            continue
        if d in blocked:
            drop[blocked[d]] += 1
            continue
        cat = r["cat"]
        if not is_in_niche(cat):
            drop["off-niche category"] += 1
            continue
        if cat in excluded_cats:
            drop["high-disqualification category: " + cat] += 1
            continue
        lab = cull_label(r["company"])
        if lab:
            drop["company name: " + lab] += 1
            continue
        a = attrs.get(d, {})
        win = to_ist_window(r["call_at"] or a.get("call_at") or "")
        if not win:
            from core import npa_timezone
            win = npa_timezone.get_call_window(d)
        if args.windows == "early" and win not in EARLY:
            drop["outside early windows"] += 1
            continue
        years = a.get("years") or ""
        rec = {
            "Tier": "", "Company": r["company"], "Reviews": "",
            "City": r["city"], "Area Code": d[:3], "ST": r["state"],
            "Owner": a.get("owner", ""), "Phone": d, "STATUS": "",
            "Call Date (IST)": "", "Notes": "", "Call At": win,
            "Callback": "", "Website": a.get("website", ""),
            "_category": cat, "_categories": cat, "_years": years,
            "_accredited": "", "_designation": "",
            "_src": r["_src"], "_terms": ", ".join(t for t in r["_terms"] if t),
            "_ptype": nanpa_type(d, ptypes, tbl),
            "_v11": score(model, cat, r["state"], yrs_band(years)),
        }
        if rec["_ptype"] == "landline" and not args.include_landline:
            parked[d] = rec
        else:
            pool[d] = rec

    print("\nafter filtering:")
    for k, n in drop.most_common(14):
        print("   dropped {:>7,}  {}".format(n, k))
    if len(drop) > 14:
        print("   dropped {:>7,}  (+{} smaller reasons)".format(
            sum(n for _, n in drop.most_common()[14:]), len(drop) - 14))
    print("   DIALABLE {:>6,}   parked landline {:,}".format(
        len(pool), len(parked)))

    windows = {}
    for r in pool.values():
        windows.setdefault(r["Area Code"], r["Call At"])
    print("\nby call window:")
    for w, n in collections.Counter(r["Call At"] for r in pool.values()).most_common():
        print("   {:>7,}  {}".format(n, w))

    # ── area-code-atomic allocation ──────────────────────────────────────
    sizes = collections.Counter(r["Area Code"] for r in pool.values())
    value = {}
    for ac in sizes:
        rows = [r for r in pool.values() if r["Area Code"] == ac]
        value[ac] = sum(r["_v11"] for r in rows) / len(rows)

    owners, taken = {}, collections.Counter()
    for ac in sorted(sizes, key=lambda a: -value[a]):
        if sizes[ac] < args.min_per_ac:
            continue
        cands = [c for c in callers
                 if taken[c] + sizes[ac] <= args.per_caller]
        if not cands:
            continue
        pick = min(cands, key=lambda c: (taken[c], callers.index(c)))
        owners[ac] = pick
        taken[pick] += sizes[ac]

    sheets = collections.defaultdict(list)
    for rec in pool.values():
        who = owners.get(rec["Area Code"])
        if who:
            sheets[who].append(rec)

    benches = collections.defaultdict(list)
    percode = collections.Counter()
    for rec in sorted(parked.values(), key=lambda r: -r["_v11"]):
        who = owners.get(rec["Area Code"])
        if who and percode[rec["Area Code"]] < args.parked_per_code:
            benches[who].append(rec)
            percode[rec["Area Code"]] += 1

    out = os.path.join("data", "out", "sheets_" + args.slug)
    os.makedirs(out, exist_ok=True)

    print("\n{:<10} {:>8} {:>7} {:>7} {:>9} {:>7}".format(
        "caller", "leads", "codes", "min/ac", "mean v11", "bench"))
    for who in callers:
        rows = sheets[who]
        if not rows:
            print("{:<10} {:>8}  -- no codes allocated".format(who, 0))
            continue
        for r in rows + benches[who]:
            b, p, fitv, s = hos_sheet.score(r, geo)
            r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fitv, s
        rows.sort(key=lambda r: (r["Call At"], -r["_v11"]))
        ac = collections.Counter(r["Area Code"] for r in rows)
        print("{:<10} {:>8,} {:>7} {:>7} {:>9.2f} {:>7,}".format(
            who, len(rows), len(ac), min(ac.values()),
            sum(r["_v11"] for r in rows) / len(rows), len(benches[who])))
        assert min(ac.values()) >= args.min_per_ac, (who, ac.most_common()[-3:])
        # The pitch hook, carried per lead: which of this niche's queries BBB
        # returned this business for. It cannot go in Active Leads -- that
        # header is a fixed 14 columns the Apps Script addresses positionally
        # -- so it gets its own tab, which the script ignores.
        ev = [["Phone", "Company", "Matched BBB query", "Source"]]
        ev += [[r["Phone"], r["Company"], r["_terms"],
                "net-new" if r["_src"] == "new" else "in corpus, niche-confirmed"]
               for r in rows]
        hos_sheet.write_workbook(
            os.path.join(out, "HOS - {} - {}.xlsx".format(
                spec.get("label", args.slug).split()[0], who)),
            who, rows, benches[who], market, rules,
            extra_tabs={"Niche Evidence": ev})

    allocated = {r["Phone"] for who in callers for r in sheets[who]}
    leftover = [r for r in pool.values() if r["Phone"] not in allocated]
    leftover.sort(key=lambda r: -r["_v11"])
    res = os.path.join(out, args.slug + "_reserve.csv")
    cols = ["Phone", "Company", "City", "ST", "Area Code", "Call At",
            "_category", "_ptype", "_src", "_terms", "_v11"]
    with open(res, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(leftover)
    print("\nreserve   {:,} dialable, unallocated -> {}".format(len(leftover), res))

    # Landlines whose area code no caller owns. They cannot go on a bench --
    # a bench belongs to the caller holding that code -- but they are real
    # in-niche businesses and dropping them silently is not an option.
    benched = {r["Phone"] for who in callers for r in benches[who]}
    lspill = [r for r in parked.values() if r["Phone"] not in benched]
    lspill.sort(key=lambda r: -r["_v11"])
    if lspill:
        lres = os.path.join(out, args.slug + "_landline_reserve.csv")
        with open(lres, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(lspill)
        print("landline  {:,} parked in codes no caller owns -> {}".format(
            len(lspill), lres))

    print("baseline  {:.2f} wins/100 historical; these sheets project {:.2f}"
          .format(model["baseline"]["win"] * 100,
                  sum(r["_v11"] for who in callers for r in sheets[who])
                  / max(len(allocated), 1)))


if __name__ == "__main__":
    main()
