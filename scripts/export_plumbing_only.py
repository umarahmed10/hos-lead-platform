"""
Phase 4 export — residential-plumbing-only merged call sheet.

Merges the two hand-dialed sheets (Cold Calling Command Center.xlsx +
Cold Calling - ENRICHED.xlsx) with a fresh DB export filtered hard on
industry_class / residential_lean (see scripts/classify_industry.py), so
Yashas gets ONE clean list of plumbing shops with every prior call outcome
preserved and every HVAC / commercial / remodel lead removed.

    python -m scripts.export_plumbing_only

NOTE on phone_type: the spec's phone_type='cell' STRICT filter is disabled
here because cell enrichment (Phase 9) has not run — phone_type is NULL for
all rows, so the strict filter would yield an empty sheet. Per owner
decision, all leads are treated as cell-eligible and tagged phone-type
UNVERIFIED. Re-enable the strict filter once Phase 9 populates phone_type.

Does NOT touch scoring, config tiers, or re-scrape. Additive only.
"""

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlite3

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import config
from core.dedup import normalize_phone

CC_FILE = os.path.join(config.BASE_DIR, "Cold Calling Command Center.xlsx") \
    if hasattr(config, "BASE_DIR") else "Cold Calling Command Center.xlsx"
EN_FILE = "Cold Calling - ENRICHED.xlsx"

# Statuses that mean "don't bother revisiting" — dialed rows with these are
# NOT treated as warm leads for prioritization.
COLD_STATUSES = {"Owner - Not Interested", "Wrong Number", "Outside TA"}

# Default manual pin: Randys Contracting LLC — booked appointment ("Owner -
# Appointment Set") that the industry filter drops ("Contracting" => reject)
# and whose phone isn't in the DB. Yashas wants it force-kept at the top.
DEFAULT_PIN_PHONE = "9375205380"

OUTPUT_HEADERS = [
    "Tier", "Company", "Owner", "Phone", "Reviews", "Call At", "City", "ST",
    "Yrs", "R/S", "Why", "Industry Tag", "Diagnose", "Fit", "Desire",
    "Service", "STATUS", "Call Date", "Callback", "Attempts", "Notes",
    "Website", "Prior Sheet",
]

# Sheet column layouts (0-indexed) -----------------------------------------
CC_COLS = dict(company=0, phone=1, first=2, last=3, diagnose=6, fit=7,
               desire=8, service=9, status=10, call_date=11, notes=12,
               callback=13, attempts=18)
EN_COLS = dict(company=1, diagnose=9, fit=10, desire=11, service=12, phone=13,
               owner=14, status=15, call_date=16, notes=17, callback=18,
               attempts=19)

DATE_FORMATS = ("%d %b, %Y", "%d %b %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d")


def _truthy(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes") if v is not None else False


def _parse_date(v):
    if not v:
        return None
    if isinstance(v, datetime):
        return v
    s = str(v).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None  # unparseable free-text (e.g. "Friday, 3rd July")


def _more_recent(a, b):
    """Return the more-recent of two raw date cells (keeps raw string)."""
    da, db = _parse_date(a), _parse_date(b)
    if da and db:
        return a if da >= db else b
    if da:
        return a
    if db:
        return b
    return a or b or ""


def _read_sheet(path, cols, tag):
    """Return {normalized_phone: record} for rows with STATUS or Notes."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["Active Leads"]
    out = {}
    kept = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row:
            continue

        def g(key):
            i = cols.get(key)
            return row[i] if i is not None and i < len(row) else None

        status = (g("status") or "")
        status = str(status).strip() if status else ""
        notes = (g("notes") or "")
        notes = str(notes).strip() if notes else ""
        if not status and not notes:
            continue
        phone = g("phone")
        key = normalize_phone(str(phone) if phone is not None else "")
        if not key:
            continue

        if "owner" in cols:
            owner = str(g("owner") or "").strip()
        else:
            owner = " ".join(
                x for x in (str(g("first") or "").strip(), str(g("last") or "").strip()) if x
            )
        rec = dict(
            company=str(g("company") or "").strip(),
            owner=owner,
            status=status,
            notes=notes,
            call_date=g("call_date") or "",
            callback=g("callback") or "",
            attempts=g("attempts") or 0,
            diagnose=_truthy(g("diagnose")),
            desire=_truthy(g("desire")),
            service=_truthy(g("service")),
            fit=str(g("fit") or "").strip(),
            sheet=tag,
        )
        kept += 1
        # Merge if this phone already seen within the same sheet
        out[key] = _merge(out.get(key), rec)
    wb.close()
    return out, kept


def _merge(a, b):
    """Merge two dialed records for the same phone. b is the newer/last."""
    if a is None:
        rec = dict(b)
        rec["sheets"] = {b["sheet"]}
        rec["attempts"] = _to_int(b["attempts"])
        return rec
    rec = dict(a)
    rec["sheets"] = set(a.get("sheets", {a.get("sheet")})) | {b["sheet"]}
    # STATUS: last non-blank wins
    if b["status"]:
        rec["status"] = b["status"]
    # Notes: concatenate distinct
    notes = [n for n in (a.get("notes", ""), b.get("notes", "")) if n]
    rec["notes"] = "; ".join(dict.fromkeys(notes))
    rec["call_date"] = _more_recent(a.get("call_date"), b.get("call_date"))
    rec["callback"] = _more_recent(a.get("callback"), b.get("callback"))
    rec["attempts"] = _to_int(a.get("attempts")) + _to_int(b.get("attempts"))
    rec["diagnose"] = a.get("diagnose") or b.get("diagnose")
    rec["desire"] = a.get("desire") or b.get("desire")
    rec["service"] = a.get("service") or b.get("service")
    fits = [f for f in (a.get("fit", ""), b.get("fit", "")) if f]
    rec["fit"] = "Fit" if any(f.lower() == "fit" for f in fits) else (fits[-1] if fits else "")
    # keep the company/owner from whichever had them
    rec["company"] = a.get("company") or b.get("company")
    rec["owner"] = a.get("owner") or b.get("owner")
    return rec


def _to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _why_from_breakdown(raw):
    """Compact human 'why' from score_breakdown JSON reachability factors."""
    if not raw:
        return ""
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return ""
    reach = d.get("reachability", {}) or {}
    if not reach:
        return ""
    top = sorted(reach.items(), key=lambda kv: kv[1], reverse=True)[:3]
    return ", ".join(k.replace("_", " ") for k, _ in top)


def _build_pin_row(pin_phone, dialed, db_by_phone):
    """Build a top-of-sheet pinned row from dialed history for a phone that is
    NOT in the DB export. Returns (cells, hist) or (None, reason)."""
    hist = dialed.get(pin_phone)
    if not hist:
        return None, f"phone {pin_phone} not found in dialed history"
    if pin_phone in db_by_phone:
        return None, f"phone {pin_phone} already in DB export (no pin needed)"
    cells = [
        "A",                                        # Tier
        hist.get("company") or "(pinned)",          # Company
        hist.get("owner") or "",                    # Owner
        pin_phone,                                  # Phone
        "",                                         # Reviews
        "",                                         # Call At
        "", "",                                     # City, ST
        "",                                         # Yrs
        "",                                         # R/S
        "MANUAL PIN — booked appt",                 # Why
        "MANUAL_PIN",                               # Industry Tag
        "TRUE" if hist.get("diagnose") else "FALSE",
        hist.get("fit") or "",
        "TRUE" if hist.get("desire") else "FALSE",
        "TRUE" if hist.get("service") else "FALSE",
        hist.get("status") or "",                   # STATUS
        str(hist.get("call_date") or ""),
        str(hist.get("callback") or ""),
        hist.get("attempts") or 0,
        hist.get("notes") or "",
        "",                                         # Website
        "+".join(t for t in ("CC", "EN") if t in hist.get("sheets", set())),
    ]
    return cells, hist


def main(pin_phone: str = DEFAULT_PIN_PHONE) -> int:
    # --- load dialed history ---------------------------------------------
    cc_map, cc_kept = _read_sheet(CC_FILE, CC_COLS, "CC")
    en_map, en_kept = _read_sheet(EN_FILE, EN_COLS, "EN")
    print(f"Dialed rows preserved  — CC: {cc_kept}  EN: {en_kept}", file=sys.stderr)

    overlap = set(cc_map) & set(en_map)
    dialed = {}
    for k, v in cc_map.items():
        dialed[k] = v
    for k, v in en_map.items():
        dialed[k] = _merge(dialed.get(k), v)  # EN processed last => wins on STATUS
    print(f"Phones in both sheets (merged): {len(overlap)}", file=sys.stderr)

    # --- DB export --------------------------------------------------------
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    total_scanned = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]

    # full phone->row map for annotating dropped dialed rows
    db_by_phone = {}
    for r in conn.execute(
        "SELECT company_name, phone_normalized, industry_class, residential_lean "
        "FROM leads WHERE phone_normalized IS NOT NULL AND phone_normalized!=''"
    ):
        db_by_phone.setdefault(r["phone_normalized"], r)

    q = """
        SELECT * FROM leads
        WHERE industry_class IN ('plumbing_pure','plumbing_hybrid')
          AND residential_lean != 'commercial'
          AND owner_first IS NOT NULL AND owner_first != ''
          AND phone_normalized IS NOT NULL AND phone_normalized != ''
    """
    db_rows = conn.execute(q).fetchall()
    conn.close()

    pure_ct = sum(1 for r in db_rows if r["industry_class"] == "plumbing_pure")
    hybrid_ct = sum(1 for r in db_rows if r["industry_class"] == "plumbing_hybrid")
    rejected_ct = total_scanned - len(db_rows)

    # --- build output rows, attaching dialed history ---------------------
    matched_keys = set()
    out_rows = []
    for r in db_rows:
        key = r["phone_normalized"]
        hist = dialed.get(key)
        if hist:
            matched_keys.add(key)
        tier = "A" if r["industry_class"] == "plumbing_pure" else "B"
        owner = " ".join(
            x for x in (str(r["owner_first"] or "").strip(),
                        str(r["owner_last"] or "").strip()) if x
        )
        reviews = r["review_count_best"]
        reviews = "" if reviews in (None, -1) else reviews
        phone = r["phone_best"] or r["phone_biz"] or ""

        status = hist["status"] if hist else ""
        warm = bool(hist and status and status not in COLD_STATUSES)
        prior = ""
        if hist:
            s = hist.get("sheets", set())
            prior = "+".join(t for t in ("CC", "EN") if t in s)

        out_rows.append({
            "sort": (0 if tier == "A" else 1,
                     0 if warm else 1,
                     -(r["reachability_score"] or 0),
                     -(r["signal_score"] or 0)),
            "cells": [
                tier,
                r["company_name"] or "",
                owner,
                phone,
                reviews,
                r["call_at_ist"] or "",
                r["city"] or "",
                r["state"] or "",
                r["years_in_business"] if r["years_in_business"] not in (None, -1) else "",
                f'{r["reachability_score"] or 0}/{r["signal_score"] or 0}',
                _why_from_breakdown(r["score_breakdown"]),
                r["industry_class"],
                "TRUE" if (hist and hist["diagnose"]) else "FALSE",
                hist["fit"] if hist else "",
                "TRUE" if (hist and hist["desire"]) else "FALSE",
                "TRUE" if (hist and hist["service"]) else "FALSE",
                status,
                str(hist["call_date"]) if hist and hist["call_date"] else "",
                str(hist["callback"]) if hist and hist["callback"] else "",
                hist["attempts"] if hist else 0,
                hist["notes"] if hist else "",
                r["website"] or "",
                prior,
            ],
        })

    out_rows.sort(key=lambda x: x["sort"])

    # --- manual pin: force a dialed-but-not-in-DB phone to the very top ---
    pin_note = None
    pin_norm = normalize_phone(pin_phone or "")
    if pin_norm:
        cells, info = _build_pin_row(pin_norm, dialed, db_by_phone)
        if cells is not None:
            out_rows.insert(0, {"sort": (-1, -1, 0, 0), "cells": cells})
            matched_keys.add(pin_norm)  # so it isn't also reported as dropped
            pin_note = f"PINNED to top: {cells[1]} ({pin_norm}) as MANUAL_PIN"
        else:
            pin_note = f"pin skipped — {info}"

    # --- dropped dialed rows (had history, didn't pass filter) -----------
    dropped = []
    for key, hist in dialed.items():
        if key in matched_keys:
            continue
        dbrow = db_by_phone.get(key)
        if dbrow is not None:
            reason = f'{dbrow["industry_class"]}/{dbrow["residential_lean"]}'
            company = hist.get("company") or dbrow["company_name"]
        else:
            reason = "not_in_db"
            company = hist.get("company") or "(unknown)"
        dropped.append((company, hist.get("status", ""), reason, hist.get("notes", "")))

    # --- CRITICAL: surface dropped appointment-set rows ------------------
    appts_dropped = [d for d in dropped if d[1] == "Owner - Appointment Set"]

    # --- write workbook ---------------------------------------------------
    os.makedirs(os.path.join("data", "exports"), exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join("data", "exports", f"hos_plumbing_merged_{ts}.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Active Leads"
    hdr_fill = PatternFill("solid", fgColor="1F4E78")
    hdr_font = Font(bold=True, color="FFFFFF")
    for c, h in enumerate(OUTPUT_HEADERS, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center")
    for r_i, row in enumerate(out_rows, 2):
        for c_i, val in enumerate(row["cells"], 1):
            ws.cell(row=r_i, column=c_i, value=val)
    ws.freeze_panes = "A2"
    widths = [5, 34, 20, 15, 7, 12, 16, 4, 5, 8, 30, 16, 9, 9, 8, 8, 24, 13, 14, 8, 40, 34, 10]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    wb.save(out_path)

    # --- REPORT -----------------------------------------------------------
    R = sys.stderr
    print("\n" + "=" * 70, file=R)
    print("EXPORT REPORT", file=R)
    print("=" * 70, file=R)
    print(f"Total DB leads scanned          : {total_scanned}", file=R)
    print(f"Passed plumbing_pure (Tier A)   : {pure_ct}", file=R)
    print(f"Passed plumbing_hybrid (Tier B) : {hybrid_ct}", file=R)
    print(f"Total exported rows             : {len(out_rows)}", file=R)
    print(f"Rejected (HVAC/remodel/comm/etc): {rejected_ct}", file=R)
    print(f"Dialed rows preserved w/ history: {len(matched_keys)}", file=R)
    print(f"Dialed rows DROPPED (filtered)  : {len(dropped)}", file=R)

    from collections import Counter
    pres_status = Counter(
        row["cells"][16] for row in out_rows if row["cells"][16]
    )
    print("\nPreserved STATUS distribution:", file=R)
    for st, ct in pres_status.most_common():
        print(f"  {ct:4d}  {st}", file=R)

    print(f"\nTop 20 DROPPED dialed rows (company | STATUS | reason):", file=R)
    for company, st, reason, _ in sorted(dropped, key=lambda d: (d[1] == "", d[1]))[:20]:
        print(f"  {company[:40]:40s} | {st[:26]:26s} | {reason}", file=R)

    if appts_dropped:
        print("\n" + "!" * 70, file=R)
        print(f"STOP — {len(appts_dropped)} DROPPED row(s) have STATUS "
              f"'Owner - Appointment Set'. These plumbing-filter fails hold "
              f"BOOKED appointments. Review before relying on this sheet:", file=R)
        for company, st, reason, notes in appts_dropped:
            print(f"  >> {company} | dropped as [{reason}] | notes: {notes}", file=R)
        print("!" * 70, file=R)

    if pin_note:
        print(f"\n{pin_note}", file=R)

    print(f"\nSaved: {out_path}", file=R)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Export residential-plumbing-only merged call sheet")
    ap.add_argument(
        "--pin-phone", default=DEFAULT_PIN_PHONE,
        help="Normalized 10-digit phone to force-pin at the top of Tier A if "
             "it exists in dialed history but not in the DB export. Pass an "
             "empty string to disable pinning.",
    )
    args = ap.parse_args()
    raise SystemExit(main(pin_phone=args.pin_phone))
