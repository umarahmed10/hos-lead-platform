"""
XLSX export — same COL 1-30 layout as export/sheets.py, styled with the
HOS brand palette (Matte Black header, Bone White text, tier-tinted rows).
"""

import io
from typing import List, Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from core import database
from export.sheets import _row_for_lead

HEADERS = [
    "Company", "Phone", "First Name", "Last Name", "Designation",
    "Diagnose", "Fit", "Desire", "Service", "Status", "Call Date",
    "Callback Date", "Call At (IST)", "Notes", "Reviews", "Website",
    "Google Maps URL", "BBB URL", "Attempts", "Funnel Stage", "Priority",
    "Reachability Score", "Signal Score", "Tier", "Phone Type",
    "Phone Sources", "Yelp URL", "Angi URL", "Is LSA", "Source",
]

HEADER_BG = "111111"   # Matte Black
HEADER_FG = "F3F1EC"   # Bone White
TIER_A_TINT = "E9F5ED"
TIER_B_TINT = "E9EEF5"


async def _fetch_leads(tier_filter: Optional[List[str]]) -> List[dict]:
    conn = await database.get_conn()
    if tier_filter:
        placeholders = ", ".join("?" for _ in tier_filter)
        cur = await conn.execute(
            f"SELECT * FROM leads WHERE tier IN ({placeholders}) ORDER BY reachability_score DESC",
            list(tier_filter),
        )
    else:
        cur = await conn.execute("SELECT * FROM leads ORDER BY reachability_score DESC")
    rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def export_xlsx_bytes(tier_filter: Optional[List[str]] = None) -> io.BytesIO:
    leads = await _fetch_leads(tier_filter)

    wb = Workbook()
    ws = wb.active
    ws.title = "Active Leads"

    ws.append(HEADERS)
    header_fill = PatternFill(start_color=HEADER_BG, end_color=HEADER_BG, fill_type="solid")
    header_font = Font(color=HEADER_FG, bold=True)
    for col_idx in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    tier_a_fill = PatternFill(start_color=TIER_A_TINT, end_color=TIER_A_TINT, fill_type="solid")
    tier_b_fill = PatternFill(start_color=TIER_B_TINT, end_color=TIER_B_TINT, fill_type="solid")

    for lead in leads:
        row = _row_for_lead(lead)
        ws.append(row)
        row_idx = ws.max_row
        tier = lead.get("tier")
        fill = tier_a_fill if tier == "A" else tier_b_fill if tier == "B" else None
        if fill:
            for col_idx in range(1, len(HEADERS) + 1):
                ws.cell(row=row_idx, column=col_idx).fill = fill

    for col_idx, header in enumerate(HEADERS, start=1):
        max_len = max(
            [len(header)] + [len(str(ws.cell(row=r, column=col_idx).value or "")) for r in range(2, ws.max_row + 1)]
        )
        ws.column_dimensions[get_column_letter(col_idx)].width = min(40, max(10, max_len + 2))

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
