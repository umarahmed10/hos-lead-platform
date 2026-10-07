# -*- coding: utf-8 -*-
"""Carve four 6,000-lead caller sheets and an 8,000-number SMS list.

WHO GETS WHAT, AND WHY

The dial windows are fixed by the PROSPECT's business morning, so a caller's
timezone decides which windows they can actually work. Windows are authored in
IST; the offsets below are what each caller sees on their own clock.

    window        US zone     IST      NPT(+5:45)   WAT(+1:00)
    6:30 PM IST   Eastern     18:30    18:45        14:00
    7:30 PM IST   Central     19:30    19:45        15:00
    8:30 PM IST   Mountain    20:30    20:45        16:00
    9:30 PM IST   Pacific     21:30    21:45        17:00
   10:30 PM IST   Alaska      22:30    22:45        18:00
   11:30 PM IST   Hawaii      23:30    23:45        19:00

Harshit (Nepal), Yashas and Umar (India) are all within 15 minutes of each
other, so they compete for exactly the same hours. At 100 dials/day Harshit
needs about two hours, which is Eastern + Central and nothing later.

Christina is in Nigeria, four and a half hours behind IST, which puts every
window inside a normal Lagos working day -- Pacific at 5 PM, Hawaii at 7 PM.
She is the only one of the four who can work the late zones at a civilised
hour, so she takes Mountain/Pacific/Alaska/Hawaii and the three IST-clock
callers split Eastern/Central. Nobody works a night shift.

AREA CODE ATOMICITY
The >=10-per-area-code floor cannot be met by splitting a code: a code holding
twelve leads carved across three callers leaves all three under the floor,
which is the number-churn the rule exists to stop. So a code belongs to
exactly ONE sheet and everything in it goes there, parked landlines included.
Codes holding fewer than 10 available leads are left out rather than stranded.

An area code maps to a single US timezone, so partitioning codes by window
happens for free.

Output shape is the Apps Script's contract -- see scripts/hos_sheet.py.

    python -m scripts.build_hires_oct
"""
import collections
import glob
import csv
import os
import re

from openpyxl import load_workbook

from scoring.niche import is_in_niche
from scripts import hos_sheet
from scripts.cull_offniche import cull_label, slugify

OUT_DIR = os.path.join("data", "out", "sheets_oct")
MASTER = os.path.join("data", "out", "master_sheet.csv")
PARKED_CSV = os.path.join("data", "out", "parked_landlines.csv")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")
ASSIGNED = r"C:\Users\umara\Downloads\lead analysis\assigned_union.txt"
CONFIG_WB = r"C:\Users\umara\Downloads\lead analysis\HOS - Cold Call - Umar - v6.xlsx"

PER_CALLER = 6_000          # 100/day x 20 days x 3 months
SMS_TARGET = 8_000          # 400/day
MIN_PER_AC = 10             # mandatory
PARKED_PER_CODE_CAP = 60    # keep the bench useful, not overwhelming

EARLY = {"6:30 PM IST", "7:30 PM IST"}
LATE = {"8:30 PM IST", "9:30 PM IST", "10:30 PM IST", "11:30 PM IST",
        "5:30 PM IST"}

IST_CALLERS = ["Harshit", "Yashas", "Umar"]
WAT_CALLER = "Christina"


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


# Non-geographic NPAs. These have no timezone, so npa_timezone falls back to
# the Eastern default and they land in the Eastern/Central pool looking like
# ordinary leads -- 581 of them did. Two reasons they do not belong in a dial
# list: the call window is meaningless (a toll-free number is answered from
# wherever the company routes it, not from a local business morning), and the
# number itself is a switchboard or IVR rather than the line an owner picks
# up. They also break the >=10-per-area-code rule's purpose, since "area code
# 888" is not a region a caller ID should match.
NON_GEOGRAPHIC_NPA = {
    "800", "833", "844", "855", "866", "877", "888",   # toll-free
    "900",                                             # premium rate
    "500", "521", "522", "523", "524", "525", "526",   # personal communications
    "527", "528", "529", "533", "544", "566", "577",
    "588",
    "700", "710",                                      # special services
}


def load_config():
    """Market Table and Scoring Rules travel verbatim.

    They are the configuration the scores were produced from, not per-lead
    data. Regenerating them would quietly detach the sheets from the measured
    per-state numbers the model was fitted on.
    """
    wb = load_workbook(CONFIG_WB, read_only=True, data_only=True)
    market = [list(r) for r in wb["Market Table"].iter_rows(values_only=True)
              if any(x is not None for x in r)]
    rules = [list(r) for r in wb["Scoring Rules"].iter_rows(values_only=True)
             if any(x is not None for x in r)]
    wb.close()
    geo = {}
    for r in market[1:]:
        st = str(r[0] or "").strip()
        if not st or r[4] in (None, ""):
            continue
        if st.startswith("("):
            continue
        geo[st.upper()] = float(r[4])
    return market, rules, geo


def in_niche(rec):
    """Two gates, and the corpus needs both.

    scoring/niche.py runs inside fast_sweep at collection time, so it only ever
    saw the 79,169 new leads. The 32,952-lead corpus predates it and arrives
    unfiltered -- that is where the landscapers, janitors and concrete crews
    came from. Both gates run here so neither source gets a free pass.

    Category is judged on the LEADING entry only. Matching anywhere was tried
    before and culled 1,551 rows including general contractors, the
    best-converting segment; restricting it to the leading category took that
    to 306.
    """
    if cull_label(rec.get("Company")):
        return False
    blob = rec.get("_category") or rec.get("_categories") or ""
    lead = str(blob).split(",")[0]
    slug = slugify(lead)
    return is_in_niche(slug) if slug else False


def _read(path, phone_field, mapper, keep, assigned, pool, counts):
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r.get(phone_field))
            if len(d) != 10 or d not in keep or d in assigned or d in pool:
                continue
            if d[:3] in NON_GEOGRAPHIC_NPA:
                counts["non_geographic"] += 1
                continue
            rec = mapper(r)
            if not in_niche(rec):
                counts["off_niche"] += 1
                continue
            pool[d] = rec


def load_pool(keep_path, assigned, counts=None):
    counts = counts if counts is not None else collections.Counter()
    keep = {}
    with open(keep_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            if len(d) == 10:
                keep[d] = (r.get("Phone Type") or "", r.get("Reviews") or "")

    pool = {}

    def from_new(r):
        owner = " ".join(x for x in [(r.get("owner_first") or "").strip(),
                                     (r.get("owner_last") or "").strip()] if x)
        return {"Company": (r.get("company_name") or "").strip(),
                "City": (r.get("city") or "").strip(),
                "ST": (r.get("state") or "").strip().upper(),
                "Owner": owner, "Website": "",
                "Call At": (r.get("call_at_ist") or "").strip(),
                "_category": r.get("bbb_category") or "",
                "_categories": "", "_years": "", "_accredited": "",
                "_designation": r.get("designation") or ""}

    def from_corpus(r):
        owner = " ".join(x for x in [(r.get("owner_first") or "").strip(),
                                     (r.get("owner_last") or "").strip()] if x)
        return {"Company": (r.get("company_name") or "").strip(),
                "City": (r.get("city") or "").strip(),
                "ST": (r.get("state") or "").strip().upper(),
                "Owner": owner,
                "Website": (r.get("website") or "").strip(),
                "Call At": (r.get("call_at_ist") or "").strip(),
                "_category": "", "_categories": r.get("business_categories") or "",
                "_years": r.get("years_in_business") or "",
                "_accredited": r.get("bbb_accredited") or "",
                "_designation": r.get("designation") or ""}

    _read(OWNERS, "phone_biz", from_new, keep, assigned, pool, counts)
    _read(CORPUS, "phone_normalized", from_corpus, keep, assigned, pool, counts)

    for d, rec in pool.items():
        ptype, reviews = keep[d]
        rec.update({"Phone": d, "Area Code": d[:3], "_ptype": ptype,
                    "Reviews": reviews, "STATUS": "", "Call Date (IST)": "",
                    "Notes": "", "Callback": "", "Tier": ""})
    return pool


def bin_pack(codes, sizes, targets):
    held = collections.Counter()
    owners = {}
    for c in sorted(codes, key=lambda x: -sizes[x]):
        pick = min(targets, key=lambda n: (held[n] - targets[n], n))
        if held[pick] >= targets[pick]:
            break
        owners[c] = pick
        held[pick] += sizes[c]
    return owners


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    market, rules, geo = load_config()
    print("market table: {} states measured\n".format(len(geo)))

    with open(ASSIGNED, encoding="utf-8") as f:
        assigned = {line.strip() for line in f if line.strip()}

    # SMS batches already handed over are immovable: those contacts are in
    # GoHighLevel and may already have been texted. A rebuild shifts which
    # leads land in which sheet -- the toll-free fix moved 113 of Umar's rows
    # onto numbers batch 1 already owned -- so without this a caller ends up
    # cold-calling someone the SMS campaign has. The sheets yield to the
    # batches, never the other way round.
    sms_issued = set()
    for p in sorted(glob.glob(os.path.join(OUT_DIR, "*SMS*.csv"))):
        with open(p, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = digits(r.get("phone"))
                if len(d) == 10:
                    sms_issued.add(d)
    if sms_issued:
        print("excluding {:,} numbers already issued to SMS".format(
            len(sms_issued)))
        assigned |= sms_issued

    counts = collections.Counter()
    pool = load_pool(MASTER, assigned, counts)
    parked_pool = load_pool(PARKED_CSV, assigned, counts)
    print("rejected as off-niche      {:,}".format(counts["off_niche"]))
    print("rejected, non-geographic   {:,}".format(counts["non_geographic"]))

    windows = {}
    byc = collections.defaultdict(collections.Counter)
    for rec in pool.values():
        byc[rec["Area Code"]][rec["Call At"]] += 1
    for c, w in byc.items():
        windows[c] = w.most_common(1)[0][0]

    sizes = collections.Counter(r["Area Code"] for r in pool.values())
    eligible = {c for c, n in sizes.items() if n >= MIN_PER_AC}
    early = {c for c in eligible if windows[c] in EARLY}
    late = {c for c in eligible if windows[c] in LATE}

    print("available, never assigned  {:,}".format(len(pool)))
    print("  excluded as already held {:,}".format(len(assigned)))
    print("parked landlines available {:,}".format(len(parked_pool)))
    print("area codes usable          {} of {}".format(len(eligible), len(sizes)))
    print("  Eastern/Central          {:>3}  {:>7,}".format(
        len(early), sum(sizes[c] for c in early)))
    print("  Mountain/Pacific/AK/HI   {:>3}  {:>7,}".format(
        len(late), sum(sizes[c] for c in late)))

    owners = bin_pack(late, sizes, {WAT_CALLER: PER_CALLER})
    owners.update(bin_pack(early, sizes, {c: PER_CALLER for c in IST_CALLERS}))

    sheets = collections.defaultdict(list)
    for rec in pool.values():
        who = owners.get(rec["Area Code"])
        if who:
            sheets[who].append(rec)

    benches = collections.defaultdict(list)
    percode = collections.Counter()
    for rec in sorted(parked_pool.values(), key=lambda r: r["Company"]):
        who = owners.get(rec["Area Code"])
        if who and percode[rec["Area Code"]] < PARKED_PER_CODE_CAP:
            benches[who].append(rec)
            percode[rec["Area Code"]] += 1

    print("\n{:<12} {:>7} {:>6} {:>9} {:>7} {:>26}".format(
        "caller", "leads", "codes", "min/code", "bench", "buckets"))
    for who in IST_CALLERS + [WAT_CALLER]:
        rows = sheets[who]
        for r in rows:
            b, p, fit, s = hos_sheet.score(r, geo)
            r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fit, s
        for r in benches[who]:
            b, p, fit, s = hos_sheet.score(r, geo)
            r["Tier"], r["_priority"], r["_fit"], r["_score"] = b, p, fit, s

        rows.sort(key=lambda r: (r["Call At"], -r["_priority"], r["Area Code"]))
        ac = collections.Counter(r["Area Code"] for r in rows)
        dist = collections.Counter(r["Tier"] for r in rows)
        assert min(ac.values()) >= MIN_PER_AC, who
        print("{:<12} {:>7,} {:>6} {:>9} {:>7,} {:>26}".format(
            who, len(rows), len(ac), min(ac.values()), len(benches[who]),
            " ".join("{} {}".format(k, v) for k, v in
                     sorted(dist.items(), key=lambda x: -x[1]))))

        path = os.path.join(OUT_DIR, "HOS - {} - 6000.xlsx".format(who))
        hos_sheet.write_workbook(path, who, rows, benches[who], market, rules)

    taken = {r["Phone"] for rows in sheets.values() for r in rows}
    sms = [r for d, r in pool.items()
           if d not in taken and r["_ptype"] == "mobile"]
    sms.sort(key=lambda r: (r["ST"], r["Area Code"], r["Company"]))
    # Deliberately does NOT write an SMS file. Batch 1 is already imported into
    # GoHighLevel, and regenerating it from a changed pool silently swaps the
    # numbers underneath a campaign that is running. New batches come from
    # scripts.build_sms_batch, which excludes everything already issued.
    print("\nSMS pool still available {:,}".format(len(sms)))
    print("SMS batches not regenerated -- use scripts.build_sms_batch")


def write_ghl(rows, path):
    """GoHighLevel contact import.

    HighLevel's own limits: one sheet, one header row, under 20 MB AND under
    10,000 rows (whichever hits first), phones in E.164.

    No DND column on purpose -- HighLevel applies a CSV DND flag to EVERY
    channel, so a column meant to hold back SMS would silence calls and email
    too. Channel-specific suppression is a tag plus a workflow.
    """
    cols = ["first_name", "last_name", "company_name", "phone", "email",
            "city", "state", "postal_code", "country"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            parts = (r["Owner"] or "").split(None, 1)
            w.writerow([parts[0] if parts else "",
                        parts[1] if len(parts) > 1 else "",
                        r["Company"], "+1" + r["Phone"], "",
                        r["City"], r["ST"], "", "US"])
    size = os.path.getsize(path)
    print("wrote {}  ({:,} rows, {:.1f} MB)".format(path, len(rows), size / 1e6))
    assert len(rows) <= 10_000 and size < 20e6


if __name__ == "__main__":
    main()
