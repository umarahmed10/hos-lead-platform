"""
Build the two cold-calling workbooks (Yashas / Umar) from the mobile leads.

Schema is taken verbatim from "Cold Calling Reference Sheet.xlsx" — 16
columns, same order, same header text, so the existing Apps Script column
map (A..P) keeps working.

Call At = the lead's LOCAL 8:30 AM expressed in IST, resolved from the
phone's area code and computed DST-aware with zoneinfo (not a hardcoded
offset table — those go stale at every DST flip).
"""

import datetime
import json
import os
import re
import sqlite3
import sys
import zoneinfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

OUT_DIR = os.path.join("data", "exports")
IST = zoneinfo.ZoneInfo("Asia/Kolkata")

HEADERS = ["Tier", "Company", "Reviews", "City", "Area Code", "ST",
           "Diagnose", "Fit", "Owner", "Phone", "STATUS", "Call Date",
           "Notes", "Call At", "Callback", "Website"]

# HOS brand v4
K, W, SL, BZ, G2 = "FF111111", "FFF3F1EC", "FF727272", "FF8B6B3E", "FF2A2A2A"

STATUS_LIST = ["Owner - Appointment Set", "Owner - Send Info", "Owner - Callback",
               "Gatekeeper - Callback", "No Answer", "Voicemail Left",
               "Owner not reachable", "Gatekeeper Block", "Owner - Not Interested",
               "Wrong Number", "Outside TA"]


def call_at_ist(npa: str, npa_map: dict, when: datetime.date) -> str:
    """The lead's local 8:30 AM, in IST. Empty when the area code is unknown."""
    rec = npa_map.get(npa)
    if not rec or not rec.get("tz"):
        return ""
    try:
        local = datetime.datetime(when.year, when.month, when.day, 8, 30,
                                  tzinfo=zoneinfo.ZoneInfo(rec["tz"]))
    except Exception:
        return ""
    ist = local.astimezone(IST)
    return ist.strftime("%I:%M %p").lstrip("0") + " IST"


def fmt_phone(d: str) -> str:
    d = re.sub(r"\D", "", d or "")
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else (d or "")


def clean_site(u: str) -> str:
    u = (u or "").strip()
    return "" if ("bbb.org" in u or "bbbaihub" in u) else u


def style(ws, n_rows: int) -> None:
    for i, h in enumerate(HEADERS, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.fill = PatternFill("solid", fgColor=K)
        c.font = Font(name="Arial", bold=True, size=10, color=W)
        c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "C2"

    widths = {"A": 6, "B": 34, "C": 9, "D": 18, "E": 10, "F": 5, "G": 10,
              "H": 10, "I": 20, "J": 16, "K": 22, "L": 12, "M": 30,
              "N": 13, "O": 12, "P": 34}
    for col, wd in widths.items():
        ws.column_dimensions[col].width = wd

    last = n_rows + 1
    if n_rows:
        dv_fit = DataValidation(type="list", formula1='"Fit,Not a Fit"', allow_blank=True)
        ws.add_data_validation(dv_fit)
        dv_fit.add(f"H2:H{last}")

        dv_status = DataValidation(type="list",
                                   formula1='"' + ",".join(STATUS_LIST) + '"',
                                   allow_blank=True)
        ws.add_data_validation(dv_status)
        dv_status.add(f"K2:K{last}")

        for col in ("A", "C", "E", "F", "N"):
            for r in range(2, last + 1):
                ws[f"{col}{r}"].alignment = Alignment(horizontal="center")
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{max(last,1)}"


def main() -> None:
    npa_map = json.load(open("data/npa_timezone.json", encoding="utf-8"))
    today = datetime.date.today()

    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT tier, company_name, review_count_google, city, state,
               owner_first, owner_last, phone_biz, phone_normalized, website,
               reachability_score
        FROM leads
        WHERE phone_type='mobile' AND length(phone_normalized)=10
        ORDER BY state, city, company_name
    """).fetchall()
    conn.close()
    print(f"mobile leads: {len(rows):,}")

    built = []
    for r in rows:
        npa = r["phone_normalized"][:3]
        owner = " ".join(x for x in (r["owner_first"], r["owner_last"]) if x).strip()
        built.append([
            r["tier"] or "", r["company_name"] or "",
            r["review_count_google"] if r["review_count_google"] else None,
            r["city"] or "", npa, r["state"] or "",
            False, None, owner, fmt_phone(r["phone_biz"]),
            None, None, None,
            call_at_ist(npa, npa_map, today), None, clean_site(r["website"]),
        ])

    # Alternate rows off a state/city-sorted list so both callers get the
    # same geographic and tier mix — a straight top/bottom split would give
    # one person every eastern state and the other every western one.
    halves = {"Yashas": built[0::2], "Umar": built[1::2]}

    os.makedirs(OUT_DIR, exist_ok=True)
    for name, data in halves.items():
        wb = Workbook()
        ws = wb.active
        ws.title = "Active Leads"
        for row in data:
            ws.append(row)
        for row in ws.iter_rows(min_row=2, max_row=len(data) + 1,
                                max_col=len(HEADERS)):
            for c in row:
                c.font = Font(name="Arial", size=10, color=G2)
        style(ws, len(data))

        path = os.path.join(OUT_DIR, f"HOS_Cold_Call_{name}.xlsx")
        wb.save(path)
        states = len({r[5] for r in data})
        tier_a = sum(1 for r in data if r[0] == "A")
        print(f"{name:8s} {len(data):>6,} leads · {states} states · Tier A {tier_a:,} · {path}")

    from collections import Counter
    print("\nCall At distribution:")
    for k, v in Counter(r[13] for r in built).most_common():
        print(f"   {k or '(unknown area code)':22s} {v:>6,}")


if __name__ == "__main__":
    main()
