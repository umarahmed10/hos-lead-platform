# -*- coding: utf-8 -*-
"""Build a workbook the v9/v10 Apps Script can drive without complaint.

The script is not a viewer, it is the application, and it has a contract:

    Active Leads      14 columns, A..N, fixed order. Column A must hold
                      P1/P2/P3/Low -- BUCKET_STYLE and the dashboard's
                      APPOINTMENT RATE BY BUCKET block hardcode those four
                      strings, and the "next call" highlight is
                      =AND($A2="P1",$I2=""). Anything else in column A styles
                      as nothing and reports as zero.
    Lead Scoring      31 columns. rescoreGeography() reads D..L positionally:
                      D ST, E Bucket, F Priority, G Fit, H Maturity, I Service,
                      J Capacity, K Geography, L Contactability. It rewrites
                      K, then G, then F = Fit*0.90 + Contactability*2.0, then
                      E = bucketFor(F). Shift a column and it corrupts scores
                      silently.
    Market Table      A state, E geography points, plus an "(all others)" row.
    Scoring Rules     documentation; the playbook requires every component be
                      auditable, not just the total.
    Landline - Parked the bench promoteParked() moves rows off.

WHAT CAN HONESTLY BE SCORED HERE
The scrape collected company, phone, city, state, BBB primary category and
(87% of the time) an owner name. It did not collect years in business,
accreditation or website quality, because those live on the profile page and
skipping profile pages is what made the sweep 14x faster.

So Maturity and Capacity fall to the bands the model ALREADY defines for
missing data -- maturity "unknown" = 8 ("conservative: scored as worst known
band"), capacity "no signal" = 0 ("playbook 5D: do not invent capacity").
That is the model's own handling, not a workaround. Service, Geography and
Contactability are computed for real.

The arithmetic consequence, stated plainly rather than buried: a lead with no
maturity or capacity signal caps at Fit 55 and Priority 59, which is P3. New
leads therefore cannot reach P1 or P2 no matter how good they are. The bucket
column on these sheets separates "we know things about this lead" from "we do
not" more than it separates good from bad. The Insufficient Data column says
so per row.
"""
import collections
import datetime as dt

from openpyxl import Workbook
from openpyxl.utils import get_column_letter as CL

ACTIVE_HEADER = ["Tier", "Company", "Reviews", "City", "Area Code", "ST",
                 "Owner", "Phone", "STATUS", "Call Date (IST)", "Notes",
                 "Call At", "Callback", "Website"]
ACTIVE_WIDTHS = [7.0, 40.57, 9.0, 18.0, 11.0, 6.0, 21.0, 18.86, 27.43, 20.0,
                 47.29, 14.0, 12.0, 34.0]

SCORING_HEADER = [
    "Lead ID", "Phone", "Company", "ST", "Bucket", "Outreach Priority",
    "HOS Fit Score", "Maturity", "Service", "Capacity", "Geography",
    "Contactability", "Reputation", "Marketing Opportunity",
    "Years in Business", "Maturity Band", "Service Class", "Capacity Basis",
    "Geography Basis", "Contactability Basis", "Review Count",
    "Google Rating", "BBB Rating", "BBB Accredited", "Website Quality",
    "Phone Type", "Insufficient Data", "Attempts", "Prior Status",
    "Last Attempt", "Assigned To",
]

PARKED_HEADER = ACTIVE_HEADER

# ── Measured point bands (HOS - Cold Call - Umar - v6.xlsx, Scoring Rules) ──
MATURITY_UNKNOWN = 8          # "conservative: scored as worst known band"
CAPACITY_NO_SIGNAL = 0        # "playbook 5D: do not invent capacity"
SERVICE_POINTS = {
    "Flooring + Remodel": 32,     # measured 1.74 appt/100
    "Flooring only": 24,          # measured 1.39
    "Remodel / GC only": 19,      # measured 1.29
    "Other": 8,                   # measured 1.49
}
CONTACT_POINTS = {
    "owner/principal": 5,
    "named": 4,
    "business only": 2,
    "unknown": 1,
}
GEO_FALLBACK = 8

FLOOR_TOKENS = ("floor", "carpet", "tile", "hardwood", "laminate", "linoleum",
                "terrazzo", "marble", "granite", "grout", "stone")
REMODEL_TOKENS = ("remodel", "renovat", "kitchen", "bathroom", "bath",
                  "basement", "cabinet", "countertop", "addition", "shower",
                  "contractor", "construction", "carpenter", "improvement",
                  "millwork", "design")


def service_class(category, categories_blob=""):
    """Flooring, remodel, both, or neither -- from BBB's own category text."""
    text = " ".join([str(category or ""), str(categories_blob or "")]).lower()
    floor = any(t in text for t in FLOOR_TOKENS)
    remod = any(t in text for t in REMODEL_TOKENS)
    if floor and remod:
        return "Flooring + Remodel"
    if floor:
        return "Flooring only"
    if remod:
        return "Remodel / GC only"
    return "Other"


def contactability(owner, designation=""):
    """The model keys this off who you can ask for, not the phone's type."""
    d = str(designation or "").lower()
    if not str(owner or "").strip():
        return "business only", CONTACT_POINTS["business only"]
    if any(w in d for w in ("owner", "principal", "president", "founder",
                            "ceo", "proprietor", "partner")):
        return "owner/principal", CONTACT_POINTS["owner/principal"]
    return "named", CONTACT_POINTS["named"]


def bucket_for(priority):
    if priority >= 85:
        return "P1"
    if priority >= 70:
        return "P2"
    if priority >= 55:
        return "P3"
    return "Low"


def score(rec, geo_points):
    """Return the Lead Scoring row values this lead earns, and its bucket.

    Mirrors the Apps Script exactly: Fit is the sum of the five scored
    components and Priority is Fit*0.90 + Contactability*2.0. Anything else
    and rescoreGeography() would disagree with the sheet it was handed.
    """
    maturity = MATURITY_UNKNOWN
    maturity_band = "unknown"
    years = ""
    if rec.get("_years"):
        try:
            y = float(rec["_years"])
            years = y
            for lo, hi, pts, band in ((1, 3, 24, "1-2 yrs"), (3, 5, 20, "3-4 yrs"),
                                      (5, 10, 13, "5-9 yrs"), (10, 1e9, 8, "10+ yrs")):
                if lo <= y < hi:
                    maturity, maturity_band = pts, band
                    break
            else:
                if y < 1:
                    maturity, maturity_band = 12, "<1 yr"
        except (TypeError, ValueError):
            pass

    svc_class = service_class(rec.get("_category"), rec.get("_categories"))
    service = SERVICE_POINTS[svc_class]

    capacity, cap_basis = CAPACITY_NO_SIGNAL, "no signal"
    if str(rec.get("_accredited") or "").strip().lower() in ("1", "true", "yes"):
        capacity, cap_basis = 14, "BBB accredited"

    st = (rec.get("ST") or "").upper()
    geography = geo_points.get(st, GEO_FALLBACK)
    geo_basis = "measured" if st in geo_points else "(all others)"

    contact_basis, contact = contactability(rec.get("Owner"),
                                            rec.get("_designation"))

    fit = maturity + service + capacity + geography
    priority = round(fit * 0.90 + contact * 2.0)
    bucket = bucket_for(priority)

    missing = []
    if maturity_band == "unknown":
        missing.append("maturity")
    if cap_basis == "no signal":
        missing.append("capacity")
    missing += ["reputation", "marketing"]      # never scored, by design

    return bucket, priority, fit, {
        "maturity": maturity, "service": service, "capacity": capacity,
        "geography": geography, "contactability": contact,
        "maturity_band": maturity_band, "service_class": svc_class,
        "capacity_basis": cap_basis, "geo_basis": geo_basis,
        "contact_basis": contact_basis, "years": years,
        "missing": ", ".join(missing),
    }


def _style_header(ws, widths):
    ws.freeze_panes = "A2"
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[CL(i)].width = w


def write_workbook(path, caller, rows, parked, market_rows, rules_rows,
                   extra_tabs=None):
    """One workbook, in the order the Apps Script expects to find things."""
    wb = Workbook()

    ws = wb.active
    ws.title = "Active Leads"
    ws.append(ACTIVE_HEADER)
    for r in rows:
        ws.append([r.get(h, "") for h in ACTIVE_HEADER])
    _style_header(ws, ACTIVE_WIDTHS)
    for i in range(2, len(rows) + 2):
        ws.cell(i, 10).number_format = "d mmm  h:mm am/pm"
        ws.cell(i, 13).number_format = "d mmm yyyy"
    ws.freeze_panes = "C2"

    sc = wb.create_sheet("Lead Scoring")
    sc.append(SCORING_HEADER)
    for i, r in enumerate(rows, start=1):
        s = r["_score"]
        sc.append([
            "{}-{:05d}".format(caller[:3].upper(), i), r["Phone"], r["Company"],
            r["ST"], r["Tier"], r["_priority"], r["_fit"],
            s["maturity"], s["service"], s["capacity"], s["geography"],
            s["contactability"], 0, 0,
            s["years"], s["maturity_band"], s["service_class"],
            s["capacity_basis"], s["geo_basis"], s["contact_basis"],
            r.get("Reviews", ""), "", "", "", "", r.get("_ptype", ""),
            s["missing"], "", "", "", caller,
        ])
    _style_header(sc, [12, 14, 34, 6, 8, 9, 9] + [8] * 7 + [10, 12, 18, 16, 14,
                                                            16, 8, 8, 8, 8, 8,
                                                            10, 28, 8, 16, 12, 11])
    sc.freeze_panes = "C2"

    mt = wb.create_sheet("Market Table")
    for row in market_rows:
        mt.append(list(row))
    _style_header(mt, [8, 9, 14, 13, 16, 12, 12])

    sr = wb.create_sheet("Scoring Rules")
    for row in rules_rows:
        sr.append(list(row))
    _style_header(sr, [22, 28, 9, 78])

    pk = wb.create_sheet("Landline - Parked")
    pk.append(PARKED_HEADER)
    for r in parked:
        pk.append([r.get(h, "") for h in PARKED_HEADER])
    _style_header(pk, ACTIVE_WIDTHS)
    pk.append([])
    pk.append(["NANPA says these are landline blocks. Measured against 308",
               "provider-labelled numbers that verdict is right 70% of the",
               "time -- about a quarter are real mobiles that ported off a",
               "landline block, which no public dataset records. Select rows",
               "and use HOS Tools > Promote parked leads to move them into",
               "the dial list."])

    ap = wb.create_sheet("Area Code Plan")
    ap.append(["Area Code", "ST", "City (most common)", "Leads", "Parked",
               "Call At"])
    byc = collections.defaultdict(list)
    for r in rows:
        byc[r["Area Code"]].append(r)
    pbyc = collections.Counter(r["Area Code"] for r in parked)
    for code in sorted(byc, key=lambda c: -len(byc[c])):
        g = byc[code]
        ap.append([code,
                   collections.Counter(x["ST"] for x in g).most_common(1)[0][0],
                   collections.Counter(x["City"] for x in g).most_common(1)[0][0],
                   len(g), pbyc.get(code, 0), g[0]["Call At"]])
    _style_header(ap, [11, 6, 22, 8, 8, 16])

    # Optional extra tabs. The Apps Script addresses its tabs by name and
    # ignores any it does not know, so this cannot break the contract -- it is
    # the only safe place to carry per-lead provenance that does not fit the
    # fixed 14-column Active Leads header.
    for title, trows in (extra_tabs or {}).items():
        xt = wb.create_sheet(title[:31])
        for row in trows:
            xt.append(list(row))
        _style_header(xt, [18, 40, 24, 18])

    wb.save(path)
    return {"active": len(rows), "parked": len(parked)}
