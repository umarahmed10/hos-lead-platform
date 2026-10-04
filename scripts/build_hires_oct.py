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

Christina is in Nigeria (+234...), four and a half hours behind IST, which
makes every window land inside a normal Lagos working day -- Pacific at 5 PM,
Hawaii at 7 PM. She is the only one of the four who can work the late zones at
a civilised hour, so she takes Mountain/Pacific/Alaska/Hawaii and the three
IST-clock callers split Eastern/Central between them. Nobody works a night
shift and nothing is wasted.

AREA CODE ATOMICITY
The >=10-per-area-code floor cannot be met by splitting a code: a code holding
twelve leads carved across three callers leaves all three under the floor,
which is the number-churn the rule exists to stop. So a code belongs to exactly
ONE sheet and everything in it goes there. Codes holding fewer than 10
available leads are parked rather than stranded in someone's sheet.

An area code maps to a single US timezone, so partitioning codes by window
happens for free.

    python -m scripts.build_hires_oct
"""
import collections
import csv
import os
import re
import sys

from openpyxl import Workbook
from openpyxl.utils import get_column_letter as CL

OUT_DIR = os.path.join("data", "out", "sheets_oct")
MASTER = os.path.join("data", "out", "master_sheet.csv")
OWNERS = os.path.join("data", "out", "fast_sweep_leads_owners.csv")
CORPUS = os.path.join("data", "out", "corpus_existing.csv")
ASSIGNED = r"C:\Users\umara\Downloads\lead analysis\assigned_union.txt"

PER_CALLER = 6_000          # 100/day x 20 days x 3 months
SMS_TARGET = 8_000          # 400/day
MIN_PER_AC = 10             # mandatory

EARLY = {"6:30 PM IST", "7:30 PM IST"}                       # Eastern, Central
LATE = {"8:30 PM IST", "9:30 PM IST",
        "10:30 PM IST", "11:30 PM IST", "5:30 PM IST"}       # MT/PT/AK/HI

IST_CALLERS = ["Harshit", "Yashas", "Umar"]
WAT_CALLER = "Christina"

HEADER = ["Tier", "Company", "Reviews", "City", "Area Code", "ST", "Owner",
          "Phone", "STATUS", "Call Date (IST)", "Notes", "Call At",
          "Callback", "Website"]
WIDTHS = [7.0, 40.57, 9.0, 18.0, 11.0, 6.0, 21.0, 18.86, 27.43, 20.0,
          47.29, 14.0, 12.0, 34.0]


def digits(s):
    return re.sub(r"\D", "", str(s or ""))[-10:]


def load_pool():
    """Everything dialable, never assigned, with the fields the sheet needs.

    master_sheet.csv carries the landline verdict but dropped City and State,
    so it is used only as the keep-list and the phone-type source; the lead
    bodies come from the two files it was merged from.
    """
    keep = {}
    with open(MASTER, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["Phone"])
            if len(d) == 10:
                keep[d] = (r.get("Phone Type") or "", r.get("Tier") or "",
                           r.get("Reviews") or "")

    assigned = set()
    with open(ASSIGNED, encoding="utf-8") as f:
        assigned = {line.strip() for line in f if line.strip()}

    pool = {}

    with open(OWNERS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r["phone_biz"])
            if d not in keep or d in assigned or d in pool:
                continue
            owner = " ".join(x for x in [(r.get("owner_first") or "").strip(),
                                         (r.get("owner_last") or "").strip()]
                             if x)
            pool[d] = {
                "Company": (r.get("company_name") or "").strip(),
                "City": (r.get("city") or "").strip(),
                "ST": (r.get("state") or "").strip().upper(),
                "Owner": owner,
                "Call At": (r.get("call_at_ist") or "").strip(),
                "Website": "",
                "_src": "new",
            }

    with open(CORPUS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = digits(r.get("phone_normalized") or r.get("phone_biz"))
            if d not in keep or d in assigned or d in pool:
                continue
            owner = " ".join(x for x in [(r.get("owner_first") or "").strip(),
                                         (r.get("owner_last") or "").strip()]
                             if x)
            pool[d] = {
                "Company": (r.get("company_name") or "").strip(),
                "City": (r.get("city") or "").strip(),
                "ST": (r.get("state") or "").strip().upper(),
                "Owner": owner,
                "Call At": (r.get("call_at_ist") or "").strip(),
                "Website": (r.get("website") or "").strip(),
                "_src": "corpus",
            }

    for d, rec in pool.items():
        ptype, tier, reviews = keep[d]
        rec["Phone"] = d
        rec["Area Code"] = d[:3]
        rec["_ptype"] = ptype
        rec["Tier"] = tier
        rec["Reviews"] = reviews
        rec["STATUS"] = ""
        rec["Call Date (IST)"] = ""
        rec["Notes"] = ""
        rec["Callback"] = ""
    return pool, len(assigned)


def code_windows(pool):
    """window per area code, by majority (a code is one US timezone anyway)."""
    byc = collections.defaultdict(collections.Counter)
    for rec in pool.values():
        byc[rec["Area Code"]][rec["Call At"]] += 1
    return {c: w.most_common(1)[0][0] for c, w in byc.items()}


def bin_pack(codes, sizes, targets):
    """Largest code first to whoever is furthest below target."""
    held = collections.Counter()
    owners = {}
    for c in sorted(codes, key=lambda x: -sizes[x]):
        pick = min(targets, key=lambda n: (held[n] - targets[n], n))
        if held[pick] >= targets[pick]:
            break
        owners[c] = pick
        held[pick] += sizes[c]
    return owners, held


def write_workbook(name, rows, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Active Leads"
    ws.append(HEADER)
    for i, w in enumerate(WIDTHS, start=1):
        ws.column_dimensions[CL(i)].width = w
    for r in rows:
        ws.append([r.get(h, "") for h in HEADER])
    for i in range(2, len(rows) + 2):
        ws.cell(i, 10).number_format = "d mmm  h:mm am/pm"
        ws.cell(i, 13).number_format = "d mmm yyyy"
    ws.freeze_panes = "C2"

    plan = wb.create_sheet("Area Code Plan")
    plan.append(["Area Code", "ST", "City (most common)", "Leads", "Call At"])
    for i, w in enumerate([11, 6, 22, 8, 16], start=1):
        plan.column_dimensions[CL(i)].width = w
    byc = collections.defaultdict(list)
    for r in rows:
        byc[r["Area Code"]].append(r)
    for code in sorted(byc, key=lambda c: -len(byc[c])):
        g = byc[code]
        city = collections.Counter(x["City"] for x in g).most_common(1)[0][0]
        st = collections.Counter(x["ST"] for x in g).most_common(1)[0][0]
        plan.append([code, st, city, len(g), g[0]["Call At"]])
    plan.append([])
    plan.append(["Every area code here holds at least {} numbers, so the "
                 "caller ID does not need switching mid-block.".format(MIN_PER_AC)])
    plan.freeze_panes = "A2"
    wb.save(path)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    pool, n_assigned = load_pool()
    windows = code_windows(pool)
    sizes = collections.Counter(r["Area Code"] for r in pool.values())

    eligible = {c for c, n in sizes.items() if n >= MIN_PER_AC}
    parked_codes = set(sizes) - eligible

    early_codes = {c for c in eligible if windows[c] in EARLY}
    late_codes = {c for c in eligible if windows[c] in LATE}

    print("available, never assigned   {:,}".format(len(pool)))
    print("  excluded as already held  {:,}".format(n_assigned))
    print("area codes                  {}".format(len(sizes)))
    print("  usable (>= {} leads)       {}".format(MIN_PER_AC, len(eligible)))
    print("  parked (too thin)         {}  ({:,} leads)".format(
        len(parked_codes), sum(sizes[c] for c in parked_codes)))
    print("\nEastern/Central codes       {:>3}  {:>7,} leads".format(
        len(early_codes), sum(sizes[c] for c in early_codes)))
    print("Mountain/Pacific/AK/HI      {:>3}  {:>7,} leads".format(
        len(late_codes), sum(sizes[c] for c in late_codes)))

    # Christina first: she is the only caller who can work the late zones at a
    # reasonable local hour, so she is drawn purely from them. Taking her share
    # before the others removes any contention.
    ch_owners, ch_held = bin_pack(late_codes, sizes, {WAT_CALLER: PER_CALLER})
    ist_owners, ist_held = bin_pack(early_codes, sizes,
                                    {c: PER_CALLER for c in IST_CALLERS})

    owners = dict(ch_owners)
    owners.update(ist_owners)

    sheets = collections.defaultdict(list)
    for d, rec in pool.items():
        who = owners.get(rec["Area Code"])
        if who:
            sheets[who].append(rec)

    print("\n{:<12} {:>7} {:>7} {:>9} {:>9}".format(
        "caller", "leads", "codes", "min/code", "windows"))
    for who in IST_CALLERS + [WAT_CALLER]:
        rows = sheets[who]
        byc = collections.Counter(r["Area Code"] for r in rows)
        wins = sorted({r["Call At"] for r in rows})
        print("{:<12} {:>7,} {:>7} {:>9} {:>9}".format(
            who, len(rows), len(byc), min(byc.values()) if byc else 0,
            len(wins)))
        assert min(byc.values()) >= MIN_PER_AC, who

    # ── SMS pool ──────────────────────────────────────────────────────────
    # Mobile only: an SMS to a landline silently fails and a VoIP number may
    # not accept one either. Disjoint from all four call sheets so nobody is
    # texted and cold-called by two different people in the same week -- there
    # is enough headroom not to have to choose.
    taken = {r["Phone"] for rows in sheets.values() for r in rows}
    sms = [r for d, r in pool.items()
           if d not in taken and r["_ptype"] == "mobile"]
    sms.sort(key=lambda r: (r["ST"], r["Area Code"], r["Company"]))
    print("\nSMS pool available (mobile, unassigned, not in any sheet) {:,}"
          .format(len(sms)))
    sms = sms[:SMS_TARGET]

    for who in IST_CALLERS + [WAT_CALLER]:
        rows = sorted(sheets[who], key=lambda r: (r["Call At"], r["Area Code"],
                                                  r["Company"]))
        path = os.path.join(OUT_DIR, "HOS - {} - 6000.xlsx".format(who))
        write_workbook(who, rows, path)
        print("wrote {}".format(path))

    write_ghl(sms, os.path.join(OUT_DIR, "HOS - GHL SMS - 8000.csv"))
    leftover = len(pool) - len(taken) - len(sms)
    print("\nunallocated remaining {:,}".format(leftover))


def write_ghl(rows, path):
    """GoHighLevel contact import.

    Constraints from HighLevel's own docs: one sheet, a single header row,
    under 20 MB AND under 10,000 rows (whichever comes first -- 8,000 clears
    both), and phones in E.164, which here means +1 and ten digits with no
    brackets, spaces or dashes.

    No DND column on purpose: HighLevel applies a CSV DND flag to EVERY
    channel, so a column meant to protect one would silence calls and email
    too. Channel-specific suppression is a tag plus a workflow, not an import
    field.
    """
    cols = ["first_name", "last_name", "company_name", "phone", "email",
            "city", "state", "postal_code", "country", "tags"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            parts = (r["Owner"] or "").split(None, 1)
            first = parts[0] if parts else ""
            last = parts[1] if len(parts) > 1 else ""
            w.writerow([first, last, r["Company"], "+1" + r["Phone"], "",
                        r["City"], r["ST"], "", "US",
                        "cold-sms-oct,flooring-remodel"])
    size = os.path.getsize(path)
    print("wrote {}  ({:,} rows, {:.1f} MB)".format(path, len(rows),
                                                    size / 1e6))
    assert len(rows) <= 10_000 and size < 20e6


if __name__ == "__main__":
    main()
