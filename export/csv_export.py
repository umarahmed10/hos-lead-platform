"""
Simple CSV export — same COL 1-30 layout, with optional state/tier filters.
"""

import csv
import io
from typing import List, Optional

from core import database
from export.sheets import _row_for_lead
from export.xlsx import HEADERS


async def export_csv_bytes(tier_filter: Optional[List[str]] = None, state_filter: Optional[str] = None) -> bytes:
    conn = await database.get_conn()
    clauses = []
    params: list = []

    if tier_filter:
        placeholders = ", ".join("?" for _ in tier_filter)
        clauses.append(f"tier IN ({placeholders})")
        params.extend(tier_filter)
    if state_filter:
        clauses.append("state = ?")
        params.append(state_filter)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    cur = await conn.execute(f"SELECT * FROM leads {where} ORDER BY reachability_score DESC", params)
    rows = await cur.fetchall()
    leads = [dict(row) for row in rows]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADERS)
    for lead in leads:
        writer.writerow(_row_for_lead(lead))

    return buf.getvalue().encode("utf-8")
