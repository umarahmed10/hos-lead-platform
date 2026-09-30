"""
dashboard_builder.py — Business-grade Cold Calling Dashboard generator.

One builder powers both:
  • the standalone fixed dashboard (preserving the user's existing data)
  • the platform's "Build / Update Cold Calling Dashboard" export

Design goals (from user feedback):
  • Reviews are OPTIONAL — building never fails just because reviews are blank.
  • Consistent STATUS dropdown everywhere (the old sheet had an inconsistent F7).
  • No Google-Sheets __xludf.DUMMYFUNCTION artifacts — native Excel formulas.
  • Conditional formatting that makes the call sheet scannable at a glance.
  • A Dashboard tab with real KPIs + data bars.
  • A Callbacks tab that auto-pulls callback leads sorted by date.
  • A "Call Queue" tab: the prioritized list to work through next.
"""

from typing import List, Dict, Optional, Set
import io

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.formatting.rule import CellIsRule, FormulaRule, DataBarRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

try:
    import tz_resolver
except Exception:
    tz_resolver = None


# ── Canonical schema ───────────────────────────────────────────────────────

COLUMNS = [
    "Company", "Phone", "First Name", "Last Name", "Designation", "STATUS",
    "Call Date", "Callback Date", "Notes", "Reviews", "Website",
    "Google Maps", "BBB URL", "Attempts", "Call At (IST)",
]
# 0-based column index map
COL = {name: i for i, name in enumerate(COLUMNS)}
# 1-based Excel column letters
LET = {name: get_column_letter(i + 1) for i, name in enumerate(COLUMNS)}

# Single source of truth for statuses (fixes the inconsistent F7 dropdown)
STATUS_LIST = [
    "No Answer",
    "Voicemail Left",
    "Gatekeeper Block",
    "Gatekeeper - Callback",
    "Owner not reachable",
    "Owner - Callback",
    "Owner - Send Info",
    "Owner - Appointment Set",
    "Owner - Not Interested",
    "Wrong Number",
    "Outside TA",
]

# Status → semantic color (for conditional formatting on the STATUS cell)
STATUS_COLORS = {
    "Owner - Appointment Set": "C6EFCE",   # green  (win)
    "Owner - Send Info":       "D9EAD3",   # light green
    "Owner - Callback":        "FFF2CC",   # amber  (pipeline)
    "Gatekeeper - Callback":   "FCE5CD",   # light orange
    "No Answer":               "F2F2F2",   # grey   (neutral)
    "Voicemail Left":          "EFEFEF",
    "Owner not reachable":     "EAEAEA",
    "Owner - Not Interested":  "F4CCCC",   # red    (dead)
    "Wrong Number":            "F4CCCC",
    "Outside TA":              "E6B8AF",
    "Gatekeeper Block":        "FCE5CD",
}

MAX_DATA_ROW = 5000   # dynamically resized per build to fit the lead count


def _set_extent(n_leads: int):
    """Size formula/validation ranges to the actual data plus headroom.
    Fixes the bug where a fixed 5000-row cap made COUNTA top out at 4999."""
    global MAX_DATA_ROW
    MAX_DATA_ROW = max(n_leads + 500, 2000)

# ── Styling primitives ──────────────────────────────────────────────────────

FONT_NAME = "Calibri"
HEADER_FONT = Font(name=FONT_NAME, bold=True, color="FFFFFF", size=11)
HEADER_FILL = PatternFill("solid", fgColor="1F3864")        # deep navy
TITLE_FONT = Font(name=FONT_NAME, bold=True, size=20, color="1F3864")
SUB_FONT = Font(name=FONT_NAME, size=10, color="7F7F7F")
SECTION_FONT = Font(name=FONT_NAME, bold=True, size=11, color="FFFFFF")
SECTION_FILL = PatternFill("solid", fgColor="2E5496")
KPI_LABEL_FONT = Font(name=FONT_NAME, size=9, color="7F7F7F")
KPI_VALUE_FONT = Font(name=FONT_NAME, bold=True, size=22, color="1F3864")
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _city_state_from_bbb_url(url: str):
    """BBB URLs look like .../us/fl/hollywood/profile/... → ('Hollywood','FL')."""
    try:
        u = str(url or "")
        if "/us/" not in u:
            return "", ""
        tail = u.split("/us/", 1)[1].split("/profile/", 1)[0]
        parts = [p for p in tail.split("/") if p]
        if len(parts) >= 2:
            state = parts[0].upper()
            city = parts[1].replace("-", " ").title()
            return city, state
    except Exception:
        pass
    return "", ""


def _lead_row(lead: Dict) -> List:
    """Map a lead dict → a dashboard row (operator fields left blank)."""
    reviews = lead.get("Reviews", "")
    try:
        reviews = int(reviews) if str(reviews).strip() not in ("", "None") else ""
    except (ValueError, TypeError):
        reviews = ""

    # Compute the IST clock time that equals 7 AM in the lead's local zone.
    # If a value was preserved from an existing dashboard, keep it.
    call_at = lead.get("_call_at_ist", "")
    if not call_at and tz_resolver is not None:
        city = lead.get("City", "") or lead.get("Search City", "")
        state = lead.get("State", "") or lead.get("Search State", "")
        if not state:
            city, state = _city_state_from_bbb_url(lead.get("BBB URL", ""))
        try:
            call_at = tz_resolver.call_time_ist(city, state)
        except Exception:
            call_at = ""

    return [
        lead.get("Company", ""),
        lead.get("Phone Number", "") or lead.get("Phone", ""),
        lead.get("First Name", ""),
        lead.get("Last Name", ""),
        lead.get("Designation", ""),
        lead.get("_status", ""),       # STATUS (blank for fresh leads)
        lead.get("_call_date", ""),    # Call Date
        lead.get("_callback_date", ""),# Callback Date
        lead.get("_notes", ""),        # Notes
        reviews,                       # Reviews (may be blank — that's fine)
        lead.get("Website", ""),
        lead.get("Google Maps Link", "") or lead.get("Google Maps", ""),
        lead.get("BBB URL", ""),
        lead.get("_attempts", 0) or 0, # Attempts
        call_at,                       # Call At (IST) — 7AM local in IST
    ]


# ── Active Leads sheet ──────────────────────────────────────────────────────

def _build_active_leads(wb: Workbook, leads: List[Dict]):
    ws = wb.active
    ws.title = "Active Leads"

    # Header
    for i, col in enumerate(COLUMNS, 1):
        c = ws.cell(row=1, column=i, value=col)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = BORDER

    # Data
    for r, lead in enumerate(leads, start=2):
        row = _lead_row(lead)
        for ci, val in enumerate(row, 1):
            cell = ws.cell(row=r, column=ci, value=val if val != "" else None)
            cell.font = Font(name=FONT_NAME, size=10)
            cell.alignment = Alignment(vertical="center")

    n = len(leads)
    last = max(n + 1, 2)

    # Column widths
    widths = {
        "Company": 38, "Phone": 16, "First Name": 13, "Last Name": 13,
        "Designation": 18, "STATUS": 22, "Call Date": 12, "Callback Date": 13,
        "Notes": 40, "Reviews": 9, "Website": 26, "Google Maps": 16,
        "BBB URL": 26, "Attempts": 9, "Call At (IST)": 14,
    }
    for name, w in widths.items():
        ws.column_dimensions[LET[name]].width = w

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{LET['Call At (IST)']}{max(last, 2)}"

    # Highlight the Call At column header so it stands out as the key field
    cat = ws[f"{LET['Call At (IST)']}1"]
    cat.fill = PatternFill("solid", fgColor="C8531F")

    # Reviews + Attempts as integers
    for r in range(2, last + 1):
        ws[f"{LET['Reviews']}{r}"].number_format = "0"
        ws[f"{LET['Attempts']}{r}"].number_format = "0"
        ws[f"{LET['Call Date']}{r}"].number_format = "yyyy-mm-dd"
        ws[f"{LET['Callback Date']}{r}"].number_format = "yyyy-mm-dd"

    # STATUS dropdown — ONE consistent list across the whole column
    dv = DataValidation(
        type="list",
        formula1='"' + ",".join(STATUS_LIST) + '"',
        allow_blank=True, showErrorMessage=True,
        errorTitle="Invalid status",
        error="Pick a status from the dropdown.",
    )
    dv.add(f"{LET['STATUS']}2:{LET['STATUS']}{MAX_DATA_ROW}")
    ws.add_data_validation(dv)

    # ── Conditional formatting ──────────────────────────────────────────
    status_range = f"{LET['STATUS']}2:{LET['STATUS']}{MAX_DATA_ROW}"
    for status, color in STATUS_COLORS.items():
        ws.conditional_formatting.add(
            status_range,
            CellIsRule(operator="equal", formula=[f'"{status}"'],
                       fill=PatternFill("solid", fgColor=color)),
        )

    # Overdue callbacks: Callback Date in the past AND status is a callback
    cb_range = f"{LET['Callback Date']}2:{LET['Callback Date']}{MAX_DATA_ROW}"
    ws.conditional_formatting.add(
        cb_range,
        FormulaRule(
            formula=[f'AND({LET["Callback Date"]}2<>"",{LET["Callback Date"]}2<TODAY())'],
            fill=PatternFill("solid", fgColor="FF7C80"),
            font=Font(name=FONT_NAME, size=10, bold=True, color="7F0000"),
        ),
    )
    # Callback due today: highlight green
    ws.conditional_formatting.add(
        cb_range,
        FormulaRule(
            formula=[f'{LET["Callback Date"]}2=TODAY()'],
            fill=PatternFill("solid", fgColor="C6EFCE"),
        ),
    )
    # High-value leads: Reviews >= 100 → bold the review cell
    rev_range = f"{LET['Reviews']}2:{LET['Reviews']}{MAX_DATA_ROW}"
    ws.conditional_formatting.add(
        rev_range,
        CellIsRule(operator="greaterThanOrEqual", formula=["100"],
                   font=Font(name=FONT_NAME, size=10, bold=True, color="1F7A1F")),
    )

    return ws, n


# ── Call Queue sheet (prioritized worklist) ─────────────────────────────────

def _match_array_formula(out_col_letter: str, k: int, condition: str) -> str:
    """
    Formula string that returns the k-th value from a column where
    `condition` is true. Must be written to the cell as an ArrayFormula
    (CSE). Works in Excel 2010+ and LibreOffice.
    """
    al = "'Active Leads'"
    rng = f"{al}!$F$2:$F${MAX_DATA_ROW}"
    return (
        f'=IFERROR(INDEX({al}!${out_col_letter}$2:${out_col_letter}${MAX_DATA_ROW},'
        f'SMALL(IF({condition},ROW({rng})-1),{k})),"")'
    )


def _build_call_queue(wb: Workbook):
    """
    Live prioritized worklist: uncalled leads + due/overdue callbacks.
    Uses AGGREGATE/INDEX (robust across Excel versions). Rows appear in
    sheet order; use the AutoFilter to sort by Reviews when you want the
    highest-review leads first (the platform export pre-sorts by reviews).
    """
    ws = wb.create_sheet("Call Queue")
    ws.sheet_view.showGridLines = False

    ws["A1"] = "Call Queue"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:F1")
    ws["A2"] = ("Leads not yet called, plus callbacks due today or overdue. "
                "Click the Reviews filter arrow to sort highest-first.")
    ws["A2"].font = SUB_FONT
    ws.merge_cells("A2:F2")

    out_cols = ["Company", "Phone", "First Name", "Reviews", "Call At (IST)", "Callback Date", "Notes"]
    src_cols = ["Company", "Phone", "First Name", "Reviews", "Call At (IST)", "Callback Date", "Notes"]
    for i, h in enumerate(out_cols, 1):
        c = ws.cell(row=4, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")

    al = "'Active Leads'"
    Fr = f"{al}!$F$2:$F${MAX_DATA_ROW}"
    Hr = f"{al}!$H$2:$H${MAX_DATA_ROW}"
    # uncalled OR (callback status AND callback date <= today and not blank)
    condition = (
        f'(({Fr}="")'
        f'+((({Fr}="Owner - Callback")+({Fr}="Gatekeeper - Callback"))'
        f'*({Hr}<=TODAY())*({Hr}<>"")))'
    )

    QUEUE_ROWS = 400
    for r in range(5, 5 + QUEUE_ROWS):
        k = r - 4   # 1, 2, 3, ...
        for ci, src in enumerate(src_cols, 1):
            coord = f"{get_column_letter(ci)}{r}"
            f = _match_array_formula(LET[src], k, condition)
            ws.cell(row=r, column=ci, value=ArrayFormula(coord, f))
        ws.cell(row=r, column=4).number_format = "0"
        ws.cell(row=r, column=6).number_format = "yyyy-mm-dd"

    for i, w in enumerate([34, 16, 13, 9, 14, 13, 44], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:G{4 + QUEUE_ROWS}"
    return ws


# ── Callbacks sheet ─────────────────────────────────────────────────────────

def _build_callbacks(wb: Workbook):
    """Auto-pulled list of scheduled callbacks (AGGREGATE/INDEX, robust)."""
    ws = wb.create_sheet("Callbacks")
    ws.sheet_view.showGridLines = False

    ws["A1"] = "Scheduled Callbacks"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:F1")
    ws["A2"] = "Auto-filled from Active Leads. Click the Callback Date filter to sort by date."
    ws["A2"].font = SUB_FONT
    ws.merge_cells("A2:F2")

    out_cols = ["Company", "Phone", "First Name", "Callback Date", "Notes", "Call Date"]
    src_cols = ["Company", "Phone", "First Name", "Callback Date", "Notes", "Call Date"]
    for i, h in enumerate(out_cols, 1):
        c = ws.cell(row=4, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")

    al = "'Active Leads'"
    Fr = f"{al}!$F$2:$F${MAX_DATA_ROW}"
    condition = (
        f'(({Fr}="Owner - Callback")+({Fr}="Gatekeeper - Callback"))'
    )

    CB_ROWS = 200
    for r in range(5, 5 + CB_ROWS):
        k = r - 4
        for ci, src in enumerate(src_cols, 1):
            coord = f"{get_column_letter(ci)}{r}"
            f = _match_array_formula(LET[src], k, condition)
            ws.cell(row=r, column=ci, value=ArrayFormula(coord, f))
        ws.cell(row=r, column=4).number_format = "yyyy-mm-dd"
        ws.cell(row=r, column=6).number_format = "yyyy-mm-dd"

    for i, w in enumerate([38, 16, 14, 13, 50, 12], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:F{4 + CB_ROWS}"
    return ws



# ── Dashboard sheet ──────────────────────────────────────────────────────────

def _build_dashboard(wb: Workbook):
    ws = wb.create_sheet("Dashboard", 0)   # first sheet
    al = "'Active Leads'"
    F = f"{al}!{LET['STATUS']}2:{LET['STATUS']}{MAX_DATA_ROW}"
    A = f"{al}!{LET['Company']}2:{LET['Company']}{MAX_DATA_ROW}"
    G = f"{al}!{LET['Call Date']}2:{LET['Call Date']}{MAX_DATA_ROW}"
    H = f"{al}!{LET['Callback Date']}2:{LET['Callback Date']}{MAX_DATA_ROW}"
    N = f"{al}!{LET['Attempts']}2:{LET['Attempts']}{MAX_DATA_ROW}"

    ws["A1"] = "Cold Calling Command Center"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:F1")
    ws["A2"] = "Live metrics — updates as you log calls on the Active Leads tab."
    ws["A2"].font = SUB_FONT
    ws.merge_cells("A2:F2")

    # ── KPI tiles (row 4-6) ─────────────────────────────────────────────
    kpis = [
        ("TOTAL LEADS", f"=COUNTA({A})"),
        ("CALLED", f"=COUNTA({F})"),
        ("NOT YET CALLED", f"=COUNTA({A})-COUNTA({F})"),
        ("OWNERS REACHED", f'=COUNTIF({F},"Owner - *")'),
        ("APPOINTMENTS", f'=COUNTIF({F},"Owner - Appointment Set")'),
        ("CALLBACK PIPELINE", f'=COUNTIF({F},"Owner - Callback")+COUNTIF({F},"Gatekeeper - Callback")'),
    ]
    col = 1
    for label, formula in kpis:
        L = get_column_letter(col)
        lab = ws[f"{L}4"]; lab.value = label
        lab.font = KPI_LABEL_FONT
        lab.alignment = Alignment(horizontal="center")
        val = ws[f"{L}5"]; val.value = formula
        val.font = KPI_VALUE_FONT
        val.alignment = Alignment(horizontal="center")
        val.fill = PatternFill("solid", fgColor="EAF0FA")
        val.border = BORDER
        ws.column_dimensions[L].width = 17
        col += 1

    # ── Status breakdown table with data bars ───────────────────────────
    r0 = 8
    ws[f"A{r0}"] = "STATUS BREAKDOWN"
    ws[f"A{r0}"].font = SECTION_FONT
    ws[f"A{r0}"].fill = SECTION_FILL
    ws.merge_cells(f"A{r0}:C{r0}")
    for j, htxt in enumerate(["Status", "Count", "% of Called"]):
        c = ws.cell(row=r0 + 1, column=1 + j, value=htxt)
        c.font = Font(name=FONT_NAME, bold=True, size=10)
        c.border = BORDER
    rr = r0 + 2
    first_count_row = rr
    for status in STATUS_LIST:
        ws.cell(row=rr, column=1, value=status).font = Font(name=FONT_NAME, size=10)
        ws.cell(row=rr, column=2, value=f'=COUNTIF({F},"{status}")')
        ws.cell(row=rr, column=3,
                value=f'=IFERROR(B{rr}/COUNTA({F}),0)')
        ws.cell(row=rr, column=3).number_format = "0.0%"
        for cc in range(1, 4):
            ws.cell(row=rr, column=cc).border = BORDER
        rr += 1
    last_count_row = rr - 1
    # Data bars on the count column
    ws.conditional_formatting.add(
        f"B{first_count_row}:B{last_count_row}",
        DataBarRule(start_type="num", start_value=0,
                    end_type="max", color="5B9BD5",
                    showValue=True, minLength=None, maxLength=None),
    )

    # ── Conversion funnel + rates ───────────────────────────────────────
    fr = r0
    ws[f"E{fr}"] = "KEY RATES"
    ws[f"E{fr}"].font = SECTION_FONT
    ws[f"E{fr}"].fill = SECTION_FILL
    ws.merge_cells(f"E{fr}:F{fr}")
    rates = [
        ("Contact rate (owners / called)",
         f'=IFERROR(COUNTIF({F},"Owner - *")/COUNTA({F}),0)', "0.0%"),
        ("Appointment rate (appts / owners)",
         f'=IFERROR(COUNTIF({F},"Owner - Appointment Set")/COUNTIF({F},"Owner - *"),0)', "0.0%"),
        ("Not-interested rate",
         f'=IFERROR(COUNTIF({F},"Owner - Not Interested")/COUNTIF({F},"Owner - *"),0)', "0.0%"),
        ("Avg attempts / lead",
         f'=IFERROR(SUM({N})/COUNTA({F}),0)', "0.0"),
    ]
    rrr = fr + 1
    for label, formula, fmt in rates:
        ws.cell(row=rrr, column=5, value=label).font = Font(name=FONT_NAME, size=10)
        cell = ws.cell(row=rrr, column=6, value=formula)
        cell.number_format = fmt
        cell.font = Font(name=FONT_NAME, bold=True, size=10, color="1F3864")
        rrr += 1

    # ── Today block ─────────────────────────────────────────────────────
    tr = rrr + 1
    ws[f"E{tr}"] = "TODAY"
    ws[f"E{tr}"].font = SECTION_FONT
    ws[f"E{tr}"].fill = SECTION_FILL
    ws.merge_cells(f"E{tr}:F{tr}")
    today_rows = [
        ("Calls made today", f"=COUNTIF({G},TODAY())"),
        ("Callbacks due today",
         f'=COUNTIFS({H},TODAY())'),
        ("Callbacks overdue",
         f'=COUNTIFS({H},"<"&TODAY(),{H},">0")'),
        ("Total dial attempts", f"=SUM({N})"),
    ]
    tt = tr + 1
    for label, formula in today_rows:
        ws.cell(row=tt, column=5, value=label).font = Font(name=FONT_NAME, size=10)
        c = ws.cell(row=tt, column=6, value=formula)
        c.font = Font(name=FONT_NAME, bold=True, size=10, color="1F3864")
        tt += 1

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["E"].width = 30
    ws.column_dimensions["F"].width = 12
    ws.sheet_view.showGridLines = False
    return ws


# ── Public builders ──────────────────────────────────────────────────────────

def build_workbook(leads: List[Dict]) -> Workbook:
    """Build a complete dashboard workbook from a list of lead dicts."""
    _set_extent(len(leads))
    wb = Workbook()
    _build_active_leads(wb, leads)   # becomes the active sheet (index 0 initially)
    _build_dashboard(wb)             # inserted at index 0
    _build_call_queue(wb)
    _build_callbacks(wb)
    # Order: Dashboard, Active Leads, Call Queue, Callbacks
    wb.move_sheet("Active Leads", -(wb.sheetnames.index("Active Leads")) + 1)
    return wb


def build_dashboard_bytes(leads: List[Dict]) -> bytes:
    wb = build_workbook(leads)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ── Merge into an existing dashboard (dedup) ──────────────────────────────────

def _norm(s) -> str:
    return str(s or "").strip().lower()


def merge_into_existing(leads_to_add: List[Dict], existing_xlsx: bytes) -> bytes:
    """
    Append new leads to an existing dashboard, deduping by BBB URL and by
    company+phone. Rebuilds Dashboard/Call Queue/Callbacks fresh so the
    formulas are always the current (fixed) versions.
    """
    src = load_workbook(io.BytesIO(existing_xlsx))
    # Find the Active Leads sheet (or first sheet with a Company header)
    al = src["Active Leads"] if "Active Leads" in src.sheetnames else src[src.sheetnames[0]]

    # Pull existing rows into lead dicts
    headers = [c.value for c in al[1]]
    def idx(name):
        return headers.index(name) if name in headers else None
    existing_leads = []
    seen_urls: Set[str] = set()
    seen_cp: Set[str] = set()
    for row in al.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        d = {
            "Company": row[idx("Company")] if idx("Company") is not None else "",
            "Phone Number": row[idx("Phone")] if idx("Phone") is not None else "",
            "First Name": row[idx("First Name")] if idx("First Name") is not None else "",
            "Last Name": row[idx("Last Name")] if idx("Last Name") is not None else "",
            "Designation": row[idx("Designation")] if idx("Designation") is not None else "",
            "_status": row[idx("STATUS")] if idx("STATUS") is not None else "",
            "_call_date": row[idx("Call Date")] if idx("Call Date") is not None else "",
            "_callback_date": row[idx("Callback Date")] if idx("Callback Date") is not None else "",
            "_notes": row[idx("Notes")] if idx("Notes") is not None else "",
            "Reviews": row[idx("Reviews")] if idx("Reviews") is not None else "",
            "Website": row[idx("Website")] if idx("Website") is not None else "",
            "Google Maps Link": row[idx("Google Maps")] if idx("Google Maps") is not None else "",
            "BBB URL": row[idx("BBB URL")] if idx("BBB URL") is not None else "",
            "_attempts": row[idx("Attempts")] if idx("Attempts") is not None else 0,
            "_call_at_ist": row[idx("Call At (IST)")] if idx("Call At (IST)") is not None else "",
        }
        existing_leads.append(d)
        u = _norm(d["BBB URL"]).rstrip("/")
        if u:
            seen_urls.add(u)
        seen_cp.add((_norm(d["Company"]), "".join(ch for ch in str(d["Phone Number"]) if ch.isdigit())))

    # Add new (deduped)
    added = 0
    for lead in leads_to_add:
        u = _norm(lead.get("BBB URL", "")).rstrip("/")
        company = _norm(lead.get("Company", ""))
        phone_digits = "".join(ch for ch in str(lead.get("Phone Number", "")) if ch.isdigit())
        if u and u in seen_urls:
            continue
        if (company, phone_digits) in seen_cp:
            continue
        existing_leads.append(lead)
        if u:
            seen_urls.add(u)
        seen_cp.add((company, phone_digits))
        added += 1

    wb = build_workbook(existing_leads)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), added, len(existing_leads)
