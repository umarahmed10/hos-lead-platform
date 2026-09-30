"""
Local final export (Phase 7, 2026-06-28) — the call-list deliverable.

Auto-push to Google Sheets is disabled (see core/scheduler.py); output is now
two local files in data/exports/, branded with the HOS palette, that Yashas
injects into Sheets manually once the Sheet itself is designed:

  1. hos_call_list_<ts>.xlsx — multi-sheet workbook:
       Tier A | Tier B | By State | Top Cities | Source Coverage
  2. hos_call_list_<ts>.csv  — flat Tier A + Tier B (UTF-8 w/ BOM for Excel)

Plain sqlite3 (read-only) so it never collides with the async runtime.

    python -m scripts.export_final
"""

import csv
import json
import os
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# ── HOS brand palette ────────────────────────────────────────────────────
HEADER_BG = "111111"   # Matte Black
HEADER_FG = "F3F1EC"   # Bone White
TIER_A_BG = "FDFAF5"   # warm cream
TIER_B_BG = "F7FAFE"   # very subtle blue
BRONZE = "8B6B3E"      # Deep Bronze accent
BRAND_FONT = "Space Grotesk"   # falls back to Arial on machines without it

EXPORT_DIR = os.path.join("data", "exports")

# Lead-detail columns shared by the Tier A / Tier B sheets and the CSV.
# Phone Type + Reviews sit between the phone block and Website (FIX 2 A/B).
LEAD_HEADERS = [
    "Company", "Owner", "Phone", "Phone (Secondary)", "Phone Type", "Reviews",
    "Website", "City", "State", "ZIP", "Tier", "Reach", "Signal",
    "BBB Accredited", "BBB Rating", "License #", "License Expiration",
    "Years in Business", "Call At IST", "Source(s)", "All Sources",
]

# Tier A gets one extra trailing column: WHY it's Tier A (FIX 2 C).
TIER_A_HEADERS = LEAD_HEADERS + ["Tier Reason"]

# Toll-free NPAs — a business main line that is toll-free is never a cell.
_TOLLFREE_NPAS = {"800", "833", "844", "855", "866", "877", "888"}

# Human labels for reachability-breakdown keys, for the Tier Reason string.
# Only positive signals appear; penalties (franchise/generic) are skipped.
_REACH_LABELS = {
    "owner_name_in_company": "Owner name in company",
    "bbb_accredited": "BBB accredited",
    "license_number_known": "Licensed",
    "owner_identified": "Owner identified",
    "established_business": "Established (5+ yrs)",
    "single_location": "Single location",
    "non_generic_name": "Specific name",
    "has_secondary_phone": "Second line",
    "license_active": "License current",
}


def _owner(r: dict) -> str:
    return f"{r.get('owner_first') or ''} {r.get('owner_last') or ''}".strip()


def _phone_type(r: dict) -> str:
    """Rule-based phone-type inference — no API call (FIX 2 A).

    LSA listings run on a verified business landline; an owner surname echoed
    in the company name biases toward a personal cell; toll-free NPAs are
    never cells; everything else defaults to landline (most contractor main
    lines are)."""
    digits = (r.get("phone_normalized") or "").strip()
    npa = digits[:3] if len(digits) >= 10 else ""
    if npa in _TOLLFREE_NPAS:
        return "toll-free"
    if r.get("is_lsa") == 1:
        return "landline"
    owner_last = (r.get("owner_last") or "").strip().lower()
    company = (r.get("company_name") or "").lower()
    if len(owner_last) >= 3 and owner_last in company:
        return "cell"
    return "landline"


def _reviews(r: dict):
    """review_count_best as an int, blank for no review data (FIX 2 B).
    -1 is the backfill sentinel for 'Places had no match' — render it blank,
    identically to NULL/0, so the sheet never shows a literal -1."""
    v = r.get("review_count_best")
    return v if (v and v > 0) else ""


def _tier_reason(r: dict) -> str:
    """Top 3 positive reachability signals as a readable string (FIX 2 C).
    Read from the already-persisted score_breakdown column — no separate
    reach_breakdown migration/rescore needed, the data is already there."""
    try:
        bd = json.loads(r.get("score_breakdown") or "{}").get("reachability", {})
    except (TypeError, ValueError):
        return ""
    ranked = sorted(
        ((k, v) for k, v in bd.items() if isinstance(v, (int, float)) and v > 0),
        key=lambda kv: -kv[1],
    )
    labels = [_REACH_LABELS.get(k, k) for k, _ in ranked[:3]]
    # Append years-in-business as colour when present, matching the Sheet hover.
    yrs = r.get("years_in_business")
    if yrs:
        labels.append(f"{yrs} yrs")
    return " • ".join(labels)


def _all_sources(r: dict) -> str:
    try:
        srcs = json.loads(r.get("all_sources") or "[]")
        return ", ".join(srcs) if isinstance(srcs, list) else (r.get("all_sources") or "")
    except (TypeError, ValueError):
        return r.get("all_sources") or ""


def _secondary_phone(r: dict) -> str:
    return r.get("secondary_phone") or r.get("fax_phone") or ""


def _lead_row(r: dict, include_reason: bool = False) -> list:
    row = [
        r.get("company_name") or "",
        _owner(r),
        r.get("phone_biz") or r.get("phone_best") or "",
        _secondary_phone(r),
        _phone_type(r),
        _reviews(r),
        r.get("website") or "",
        r.get("city") or "",
        r.get("state") or "",
        r.get("zip") or "",
        r.get("tier") or "",
        r.get("reachability_score") if r.get("reachability_score") is not None else "",
        r.get("signal_score") if r.get("signal_score") is not None else "",
        "TRUE" if r.get("bbb_accredited") == 1 else "FALSE",
        r.get("bbb_rating") or "",
        r.get("license_number") or "",
        r.get("license_expiration_date") or "",
        r.get("years_in_business") if r.get("years_in_business") else "",
        r.get("call_at_ist") or "",
        r.get("primary_source") or "",
        _all_sources(r),
    ]
    if include_reason:
        row.append(_tier_reason(r))
    return row


# ── styling helpers ──────────────────────────────────────────────────────
def _style_header(ws, ncols: int) -> None:
    fill = PatternFill(start_color=HEADER_BG, end_color=HEADER_BG, fill_type="solid")
    font = Font(name=BRAND_FONT, color=HEADER_FG, bold=True)
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"


def _autofit(ws, headers: list) -> None:
    for ci, header in enumerate(headers, start=1):
        longest = max(
            [len(str(header))]
            + [len(str(ws.cell(row=r, column=ci).value or "")) for r in range(2, ws.max_row + 1)]
        )
        ws.column_dimensions[get_column_letter(ci)].width = min(45, max(10, longest + 2))


def _tier_sheet(wb: Workbook, title: str, leads: list, tier: str) -> None:
    ws = wb.create_sheet(title)
    headers = TIER_A_HEADERS if tier == "A" else LEAD_HEADERS
    ws.append(headers)
    _style_header(ws, len(headers))

    bg = TIER_A_BG if tier == "A" else TIER_B_BG
    fill = PatternFill(start_color=bg, end_color=bg, fill_type="solid")
    bronze_left = Border(left=Side(style="thick", color=BRONZE)) if tier == "A" else None
    body_font = Font(name=BRAND_FONT)

    for r in leads:
        ws.append(_lead_row(r, include_reason=(tier == "A")))
        ri = ws.max_row
        for ci in range(1, len(headers) + 1):
            cell = ws.cell(row=ri, column=ci)
            cell.fill = fill
            cell.font = body_font
        if bronze_left:
            ws.cell(row=ri, column=1).border = bronze_left
    _autofit(ws, headers)


def _agg_sheet(wb: Workbook, title: str, headers: list, rows: list) -> None:
    ws = wb.create_sheet(title)
    ws.append(headers)
    _style_header(ws, len(headers))
    body_font = Font(name=BRAND_FONT)
    for row in rows:
        ws.append(row)
        ri = ws.max_row
        for ci in range(1, len(headers) + 1):
            ws.cell(row=ri, column=ci).font = body_font
    _autofit(ws, headers)


# ── aggregations ─────────────────────────────────────────────────────────
def _by_state(all_leads: list) -> list:
    agg: dict[str, dict] = {}
    for r in all_leads:
        st = r.get("state") or "?"
        d = agg.setdefault(st, {"total": 0, "A": 0, "B": 0, "bbb": 0, "FL": 0, "NC": 0, "TX": 0})
        d["total"] += 1
        if r.get("tier") in ("A", "B"):
            d[r["tier"]] += 1
        src = r.get("primary_source") or ""
        if src == "bbb":
            d["bbb"] += 1
        elif src == "state_license_FL":
            d["FL"] += 1
        elif src == "state_license_NC":
            d["NC"] += 1
        elif src == "state_license_TX":
            d["TX"] += 1
    out = []
    for st in sorted(agg, key=lambda s: -agg[s]["total"]):
        d = agg[st]
        out.append([st, d["total"], d["A"], d["B"], d["bbb"], d["FL"], d["NC"], d["TX"]])
    return out


def _top_cities(all_leads: list) -> list:
    agg: dict[tuple, dict] = {}
    for r in all_leads:
        key = (r.get("city") or "?", r.get("state") or "?")
        d = agg.setdefault(key, {"A": 0, "B": 0, "phone": 0})
        if r.get("tier") == "A":
            d["A"] += 1
        elif r.get("tier") == "B":
            d["B"] += 1
        if r.get("phone_normalized"):
            d["phone"] += 1
    ranked = sorted(agg.items(), key=lambda kv: (-kv[1]["A"], -kv[1]["B"]))[:30]
    return [[c, s, d["A"], d["B"], d["phone"]] for (c, s), d in ranked]


def _source_coverage(all_leads: list) -> list:
    agg: dict[str, dict] = {}
    for r in all_leads:
        src = r.get("primary_source") or "(none)"
        d = agg.setdefault(src, {"total": 0, "A": 0, "B": 0, "reach": 0, "signal": 0,
                                 "phone": 0, "owner": 0, "license": 0})
        d["total"] += 1
        if r.get("tier") in ("A", "B"):
            d[r["tier"]] += 1
        d["reach"] += r.get("reachability_score") or 0
        d["signal"] += r.get("signal_score") or 0
        if r.get("phone_normalized"):
            d["phone"] += 1
        if (r.get("owner_first") or r.get("owner_last")):
            d["owner"] += 1
        if r.get("license_number"):
            d["license"] += 1
    out = []
    for src in sorted(agg, key=lambda s: -agg[s]["total"]):
        d = agg[src]
        n = d["total"] or 1
        out.append([src, d["total"], d["A"], d["B"], round(d["reach"] / n, 1),
                    round(d["signal"] / n, 1), d["phone"], d["owner"], d["license"]])
    return out


# ── main ─────────────────────────────────────────────────────────────────
def main() -> None:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    all_leads = [dict(r) for r in conn.execute("SELECT * FROM leads").fetchall()]
    conn.close()

    raw_total = len(all_leads)

    # Correction 1 (2026-06-28): drop legacy YP-sourced leads from the export.
    # YP was killed for unreliability (0.2% owner rate in the audit); promoting
    # stale-enrichment YP rows to Tier A launders bad data. They stay in the DB
    # (not deleted) so a future BBB re-scrape can revive/merge them.
    yp_dropped = [r for r in all_leads if r.get("primary_source") == "yp"]
    all_leads = [r for r in all_leads if r.get("primary_source") != "yp"]

    # Correction 2 (2026-06-28): drop phoneless leads — a call list with no
    # number isn't callable. This removes the ~280 standalone FL licensees
    # (DBPR publishes no phone); FL rows that MERGED with BBB keep BBB's phone
    # and survive.
    phoneless = [r for r in all_leads if not r.get("phone_normalized")]
    all_leads = [r for r in all_leads if r.get("phone_normalized")]

    # Report what the filters removed, by source.
    def _src_counts(rows):
        agg: dict[str, int] = {}
        for r in rows:
            agg[r.get("primary_source") or "(none)"] = agg.get(r.get("primary_source") or "(none)", 0) + 1
        return ", ".join(f"{s}={n}" for s, n in sorted(agg.items(), key=lambda kv: -kv[1]))

    print(f"Loaded {raw_total:,} leads from DB")
    print(f"  Correction 1 — dropped {len(yp_dropped):,} YP leads")
    print(f"  Correction 2 — dropped {len(phoneless):,} phoneless leads  [{_src_counts(phoneless)}]")
    print(f"  Exporting {len(all_leads):,} callable leads")

    def _sort(rows):
        return sorted(rows, key=lambda r: (-(r.get("reachability_score") or 0),
                                           -(r.get("signal_score") or 0)))

    tier_a = _sort([r for r in all_leads if r.get("tier") == "A"])
    tier_b = _sort([r for r in all_leads if r.get("tier") == "B"])

    os.makedirs(EXPORT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_path = os.path.join(EXPORT_DIR, f"hos_call_list_{ts}.xlsx")
    csv_path = os.path.join(EXPORT_DIR, f"hos_call_list_{ts}.csv")

    # ── workbook ──
    wb = Workbook()
    wb.remove(wb.active)  # drop default sheet
    _tier_sheet(wb, "Tier A", tier_a, "A")
    _tier_sheet(wb, "Tier B", tier_b, "B")
    _agg_sheet(wb, "By State",
               ["State", "Total Leads", "Tier A", "Tier B", "BBB Source",
                "FL License", "NC License", "TX License"],
               _by_state(all_leads))
    _agg_sheet(wb, "Top Cities",
               ["City", "State", "Tier A Count", "Tier B Count", "Has Phone Count"],
               _top_cities(all_leads))
    _agg_sheet(wb, "Source Coverage",
               ["Source", "Total Leads", "Tier A", "Tier B", "Avg Reach",
                "Avg Signal", "With Phone", "With Owner", "With License"],
               _source_coverage(all_leads))
    wb.save(xlsx_path)

    # ── CSV (UTF-8 with BOM so Excel opens it cleanly) ──
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(LEAD_HEADERS)
        for r in tier_a + tier_b:
            w.writerow(_lead_row(r))

    total = len(tier_a) + len(tier_b)
    print(f"Exported {len(tier_a)} Tier A + {len(tier_b)} Tier B = {total} total leads")
    print(f"XLSX: {xlsx_path}")
    print(f"CSV:  {csv_path}")


if __name__ == "__main__":
    main()
