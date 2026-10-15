# -*- coding: utf-8 -*-
"""Turn the 12 raw sheet dumps into one verified dial ledger.

Implements the read rules from the HOS cold-call data doc verbatim. Every rule
here exists because breaking it made two dashboards disagree, so none of them
are preferences:

 1. A status with no column-J timestamp is NOT a dial. Hand-typed statuses
    carry no onEdit stamp and cannot be verified. (This is the Danny 3-vs-6
    appointment discrepancy.)
 2. Day key is America/New_York, never caller-local. Four caller timezones
    make four incompatible day boundaries; every dial lands in a US business
    morning, so one ET day holds a whole shift.
 3. Stamps before 2026-08-28T00:00:00+05:30 were written in GMT and need
    +5h30m added.
 4. A row whose status is Outside TA landing <15,000 ms after the previous
    stamp is a receptionist screen, not a dial.
 5. Owners reached = status starts with "Owner - ".
 7. Lead key is phone digits. Row indices move when anyone sorts; phones do not.
 8. Ledger window opens 2026-08-25T00:00:00+05:30 -- which is BEFORE the tz
    break, so 25-27 Aug rows need rule 3 applied or they fall out of it.

Google serial timestamps are days since 1899-12-30 in the sheet's own
timezone, which the Apps Script pins to Asia/Kolkata.
"""
import collections
import datetime as dt
import glob
import json
import os
import re

RAW = os.path.join("analysis", "raw")

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
EPOCH = dt.datetime(1899, 12, 30, tzinfo=IST)
TZ_BREAK = dt.datetime(2026, 8, 28, tzinfo=IST)
WINDOW_OPEN = dt.datetime(2026, 8, 25, tzinfo=IST)
DESK_SCREEN_MS = 15_000

LEGACY_ALIAS = {
    "Owner - Callback": "Warm Lead Callback",
    "Owner - Send Info": "Owner - Not Interested",
    "Gatekeeper - Callback": "Gatekeeper Block",
    "Voicemail Left": "No Answer",
}

APPT = "Owner - Appointment Set"
WARM = "Warm Lead Callback"

# Column indices in Active Leads (A..N)
C_TIER, C_COMPANY, C_REVIEWS, C_CITY, C_AC, C_ST = 0, 1, 2, 3, 4, 5
C_OWNER, C_PHONE, C_STATUS, C_TS, C_NOTES, C_CALLAT, C_CB, C_WEB = (
    6, 7, 8, 9, 10, 11, 12, 13)


def digits(v):
    return re.sub(r"\D", "", str(v or ""))


def parse_ts(v):
    """Serial -> aware datetime, with the GMT-era repair applied."""
    if v in (None, ""):
        return None
    try:
        serial = float(v)
    except (TypeError, ValueError):
        return None
    if serial <= 0:
        return None
    ts = EPOCH + dt.timedelta(days=serial)
    if ts < TZ_BREAK:                       # rule 3
        ts += dt.timedelta(hours=5, minutes=30)
    return ts


def cell(row, i):
    return row[i] if i < len(row) else ""


def load():
    sheets = []
    for p in sorted(glob.glob(os.path.join(RAW, "*.json"))):
        with open(p, encoding="utf-8") as f:
            sheets.append(json.load(f))
    return sheets


def build():
    """Return (events, appointments, lead_index).

    events      one per verified dial, newest status per phone kept separately
    appointments rows off the durable Appointments tab
    lead_index  phone -> the lead's static attributes, live sheet preferred
    """
    events, appts = [], []
    lead_index = {}
    counts = collections.Counter()

    for sh in load():
        caller, tag, live = sh["caller"], sh["tag"], sh["live"]
        rows = sh.get("Active Leads") or []

        staged = []
        for row in rows[1:]:
            phone = digits(cell(row, C_PHONE))[-10:]
            if len(phone) != 10:
                continue
            status = str(cell(row, C_STATUS) or "").strip()
            status = LEGACY_ALIAS.get(status, status)
            ts = parse_ts(cell(row, C_TS))

            # lead attributes: live sheet wins, else first seen
            attrs = {
                "phone": phone,
                "company": str(cell(row, C_COMPANY) or "").strip(),
                "city": str(cell(row, C_CITY) or "").strip(),
                "st": str(cell(row, C_ST) or "").strip().upper(),
                "owner": str(cell(row, C_OWNER) or "").strip(),
                "tier": str(cell(row, C_TIER) or "").strip(),
                "callat": str(cell(row, C_CALLAT) or "").strip(),
                "website": str(cell(row, C_WEB) or "").strip(),
                "notes": str(cell(row, C_NOTES) or "").strip(),
                "src_caller": caller, "src_tag": tag, "src_live": live,
            }
            if phone not in lead_index or (live and not lead_index[phone]["src_live"]):
                lead_index[phone] = attrs

            if not status:
                counts["no_status"] += 1
                continue
            if ts is None:                               # rule 1
                counts["status_without_stamp"] += 1
                continue
            if ts < WINDOW_OPEN:                         # rule 8
                counts["before_window"] += 1
                continue
            staged.append({
                "phone": phone, "caller": caller, "tag": tag, "live": live,
                "status": status, "ts": ts,
                "notes": attrs["notes"], "st": attrs["st"],
                "company": attrs["company"], "owner": attrs["owner"],
                "tier": attrs["tier"],
            })

        # rule 4 -- desk screens, detected on this sheet's own timeline
        staged.sort(key=lambda e: e["ts"])
        prev = None
        for e in staged:
            gap_ms = ((e["ts"] - prev).total_seconds() * 1000
                      if prev is not None else None)
            e["desk_screen"] = bool(
                e["status"] == "Outside TA" and gap_ms is not None
                and gap_ms < DESK_SCREEN_MS)
            if e["desk_screen"]:
                counts["desk_screen"] += 1
            prev = e["ts"]
        events.extend(staged)

        sh["_staged"] = staged

        ap = sh.get("Appointments") or []
        for row in ap[5:]:
            ph = digits(cell(row, 2))[-10:]
            if len(ph) != 10:
                continue
            appts.append({
                "phone": ph, "caller": caller, "tag": tag,
                "company": str(cell(row, 0) or "").strip(),
                "owner": str(cell(row, 1) or "").strip(),
                "st": str(cell(row, 3) or "").strip().upper(),
                "booked_on": parse_ts(cell(row, 4)),
                "appt_date": parse_ts(cell(row, 5)),
                "showed": str(cell(row, 6) or "").strip(),
                "outcome": str(cell(row, 7) or "").strip(),
                "job_value": cell(row, 8),
            })

    # ── cross-sheet duplicate removal ────────────────────────────────────
    # A caller holds several sheets over time and leads are copied forward on
    # migration, carrying their status AND their original timestamp. The same
    # dial therefore appears once per sheet it was copied into: 1,403 of 10,156
    # raw events, and 28.5% of Yashas's, who holds four sheets.
    #
    # Dedupe on (phone, timestamp), not on phone alone. An identical stamp is
    # the same dial seen twice; a different stamp on the same phone is a real
    # second attempt and must survive. The live sheet wins ties so the kept row
    # is the one a caller is actually looking at.
    #
    # Skipping this inflated Yashas to 143 wins over 4,876 dials (2.93/100)
    # when the truth is 62 over 3,487 (1.78/100) -- it would have made the
    # best-performing caller look twice as good as he is and biased every
    # per-state and per-category rate toward whatever his sheets happened to
    # hold.
    seen = set()
    deduped = []
    for e in sorted(events, key=lambda x: (x["phone"], x["ts"],
                                           0 if x["live"] else 1)):
        key = (e["phone"], e["ts"])
        if key in seen:
            counts["cross_sheet_duplicate"] += 1
            continue
        seen.add(key)
        deduped.append(e)
    deduped.sort(key=lambda e: e["ts"])
    return deduped, appts, lead_index, counts


def day_key(ts):
    """rule 2 -- America/New_York. ET is UTC-5, EDT UTC-4; US DST 2026 runs
    8 Mar to 1 Nov, and the whole ledger sits inside EDT."""
    et = dt.timezone(dt.timedelta(hours=-4))
    return ts.astimezone(et).strftime("%Y-%m-%d")


if __name__ == "__main__":
    events, appts, leads, counts = build()
    dials = [e for e in events if not e["desk_screen"]]
    print("rows with no status        {:,}".format(counts["no_status"]))
    print("status without a stamp     {:,}  (rule 1, skipped)".format(
        counts["status_without_stamp"]))
    print("before the ledger window   {:,}  (rule 8)".format(
        counts["before_window"]))
    print("desk screens               {:,}  (rule 4, excluded)".format(
        counts["desk_screen"]))
    print("cross-sheet duplicates     {:,}  (same dial copied forward)".format(
        counts["cross_sheet_duplicate"]))
    print("\nVERIFIED DIALS             {:,}".format(len(dials)))
    print("distinct leads dialled     {:,}".format(len({e["phone"] for e in dials})))
    print("leads indexed              {:,}".format(len(leads)))
    print("appointments tab rows      {:,}".format(len(appts)))
    print("\nstatus mix on verified dials:")
    for s, n in collections.Counter(e["status"] for e in dials).most_common():
        print("   {:>6,}  {:.1f}%  {}".format(n, 100 * n / len(dials), s))
    print("\nper caller:")
    by = collections.Counter(e["caller"] for e in dials)
    ap = collections.Counter(e["caller"] for e in dials if e["status"] == APPT)
    wm = collections.Counter(e["caller"] for e in dials if e["status"] == WARM)
    for c, n in by.most_common():
        print("   {:<10} dials {:>5,}  appt {:>3}  warm {:>3}  "
              "appt/100 {:.2f}".format(c, n, ap[c], wm[c], 100 * ap[c] / n))
