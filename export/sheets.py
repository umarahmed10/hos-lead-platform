"""
Google Sheets export — pushes scored leads into the existing Apps Script
dashboard format. COL 1-21 are the legacy fixed columns (never reorder,
per CLAUDE.md); COL 22-30 are new v3 columns.
"""

import os
from typing import List

import config
from core import database


def _row_for_lead(lead: dict) -> list:
    phone = lead.get("phone_best") or lead.get("phone_biz") or ""
    return [
        lead.get("company_name", ""),                       # COL 1
        phone,                                                # COL 2
        lead.get("owner_first", ""),                          # COL 3
        lead.get("owner_last", ""),                           # COL 4
        lead.get("designation", ""),                          # COL 5
        False,                                                # COL 6  Diagnose
        "",                                                   # COL 7  Fit
        False,                                                # COL 8  Desire
        False,                                                # COL 9  Service
        "",                                                   # COL 10 Status
        "",                                                   # COL 11 Call Date
        "",                                                   # COL 12 Callback Date
        lead.get("call_at_ist", "") or "",                    # COL 13
        "",                                                   # COL 14 Notes
        lead.get("review_count_best") or "",                  # COL 15
        lead.get("website") or "",                            # COL 16
        lead.get("google_maps_url") or "",                    # COL 17
        lead.get("bbb_url") or "",                            # COL 18
        0,                                                    # COL 19 Attempts
        "",                                                   # COL 20 Funnel Stage
        "",                                                   # COL 21 Priority
        lead.get("reachability_score", 0),                    # COL 22
        lead.get("signal_score", 0),                          # COL 23
        lead.get("tier", ""),                                 # COL 24
        lead.get("phone_type") or "",                         # COL 25
        lead.get("phone_sources") or "",                      # COL 26
        lead.get("yelp_url") or "",                           # COL 27
        lead.get("angi_url") or "",                           # COL 28
        "TRUE" if lead.get("is_lsa") else "FALSE",            # COL 29
        lead.get("primary_source") or "",                     # COL 30
    ]


async def _fetch_leads(tier_filter: List[str], min_reachability: int) -> List[dict]:
    """Returns call-ready leads ordered exactly the way a rep should dial them:
    confirmed cells first, then likely cells, then unenriched business lines;
    within each band, leads whose owner we know outrank anonymous ones, and
    higher reachability outranks lower. The only hard requirement is a usable
    phone — an owner name is a strong *boost*, never a gate, because the
    dominant source (Yellow Pages) rarely exposes one yet a small-shop business
    line is very often the owner's own cell."""
    conn = await database.get_conn()
    placeholders = ", ".join("?" for _ in tier_filter)
    query = (
        f"SELECT * FROM leads WHERE tier IN ({placeholders}) "
        f"AND reachability_score >= ? "
        f"AND phone_normalized IS NOT NULL AND phone_normalized != '' "
        f"ORDER BY "
        f"  CASE phone_type WHEN 'cell_confirmed' THEN 0 WHEN 'cell_likely' THEN 1 ELSE 2 END, "
        f"  CASE WHEN owner_first IS NOT NULL AND owner_first != '' THEN 0 ELSE 1 END, "
        f"  reachability_score DESC, signal_score DESC"
    )
    cur = await conn.execute(query, list(tier_filter) + [min_reachability])
    rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def push_to_sheets(tier_filter: List[str] = None, min_reachability: int = 0) -> dict:
    """
    Pushes scored leads (filtered by tier, ordered by reachability DESC)
    to the "Active Leads" sheet, appending only rows whose phone isn't
    already present (col B of the existing sheet).
    """
    # A,B,C: every callable tier flows in, ranked best-first by _fetch_leads.
    # "skip"/"unscored"/franchise never qualify (they're not in this list).
    tier_filter = tier_filter or ["A", "B", "C"]

    if not config.GOOGLE_SHEETS_CREDS_PATH or not os.path.exists(config.GOOGLE_SHEETS_CREDS_PATH):
        raise RuntimeError(
            "Google Sheets creds not configured — set GOOGLE_SHEETS_CREDS_PATH in env or config.py"
        )

    import gspread

    gc = gspread.service_account(filename=config.GOOGLE_SHEETS_CREDS_PATH)
    spreadsheet = gc.open_by_key(config.GOOGLE_SHEETS_SPREADSHEET_ID)

    try:
        sheet = spreadsheet.worksheet("Active Leads")
    except gspread.WorksheetNotFound:
        sheet = spreadsheet.add_worksheet(title="Active Leads", rows=1000, cols=30)

    existing_rows = sheet.get_all_values()
    existing_phones = {row[1] for row in existing_rows[1:] if len(row) > 1 and row[1]}

    leads = await _fetch_leads(tier_filter, min_reachability)

    new_rows = []
    skipped = 0
    for lead in leads:
        phone = lead.get("phone_best") or lead.get("phone_biz") or ""
        if phone and phone in existing_phones:
            skipped += 1
            continue
        new_rows.append(_row_for_lead(lead))

    if new_rows:
        sheet.append_rows(new_rows, value_input_option="USER_ENTERED")

    return {"appended": len(new_rows), "skipped_dupes": skipped}
