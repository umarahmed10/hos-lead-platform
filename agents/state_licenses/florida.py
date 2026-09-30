"""
Florida (FL) contractor-license agent — DBPR weekly public-records extract.

Data path: Florida DBPR publishes a free, captcha-free weekly CSV of every
Construction Industry Licensing Board licensee at

    https://www2.myfloridalicense.com/sto/file_download/extracts/CONSTRUCTIONLICENSE_1.csv

(linked from the official Construction Industry "Public Records" page). It is
ASCII, quote/comma delimited, no header row. Positional columns (0-indexed):

    0  board code            (always "06" here)
    1  license type prefix   (CFC=plumbing, CAC=air conditioning, CMC=mechanical, ...)
    2  licensee name         "LAST, FIRST MIDDLE SUFFIX"  (the qualifier/individual)
    3  business / DBA name    (often blank; "T\\A …" = trading-as)
    4  class                  ("", "A", "B")
    5  address line 1
    6  address line 2 (suite)
    7  address line 3
    8  city
    9  state
    10 zip
    11 county code
    12 license sequence
    13 primary status         (C = current)
    14 secondary status       (A = active, I = inactive, "" = none)
    15 original license date   MM/DD/YYYY
    16 status effective date
    17 expiration date
    20 full license number     (e.g. CFC1425599)

We pull the plumbing + HVAC subsets, keep only *current* licenses (col13 == C)
that aren't flagged inactive (col14 != I), and emit the normalized shape.

This is the flagship state and the highest-yield source: ~9k plumbing + ~15k
HVAC/mechanical qualifiers with names, addresses, and license numbers that
join directly onto BBB leads (Phase 3 dedup) via license_number.
"""

import csv
import os
import time
from typing import Optional

from curl_cffi import requests as cffi_requests

from agents.state_licenses.base import StateLicenseAgent

CSV_URL = "https://www2.myfloridalicense.com/sto/file_download/extracts/CONSTRUCTIONLICENSE_1.csv"
CACHE_DIR = os.path.join("data", "state_cache")
CACHE_PATH = os.path.join(CACHE_DIR, "fl_construction.csv")
CACHE_MAX_AGE = 7 * 24 * 3600  # re-download weekly (matches DBPR refresh cadence)

# License-type prefixes grouped by trade. Kept conservative to avoid pulling
# pool (CPC) / general (CGC) / building (CBC) licensees that aren't our ICP.
PREFIXES = {
    "plumbing": {"CFC", "RF"},        # Certified / Registered Plumbing Contractor
    "hvac": {"CAC", "CMC", "RA", "RM"},  # Certified A/C, Certified Mechanical, Registered A/C & Mechanical
}

ISSUER = "Florida Department of Business & Professional Regulation"

# positional column indexes
C_TYPE, C_NAME, C_DBA = 1, 2, 3
C_ADDR1, C_ADDR2, C_CITY, C_STATE, C_ZIP = 5, 6, 8, 9, 10
C_PRIMARY, C_SECONDARY = 13, 14
C_ORIG_DATE, C_EXP_DATE, C_LICNO = 15, 17, 20


def _split_name(name: str):
    """'LAST, FIRST MIDDLE SUFFIX' -> ('First', 'Last'). Falls back to
    'First Last' if there's no comma."""
    name = (name or "").strip()
    if not name:
        return "", ""
    if "," in name:
        last, rest = name.split(",", 1)
        toks = rest.strip().split()
        first = toks[0] if toks else ""
        return first.title(), last.strip().title()
    toks = name.split()
    if len(toks) >= 2:
        return toks[0].title(), toks[-1].title()
    return "", name.title()


def _clean_dba(dba: str) -> str:
    dba = (dba or "").strip()
    if dba.upper().startswith(("T\\A ", "T/A ", "DBA ")):
        dba = dba.split(" ", 1)[1].strip()
    return dba


def _iso_date(mdy: str) -> str:
    mdy = (mdy or "").strip()
    parts = mdy.split("/")
    if len(parts) == 3:
        m, d, y = parts
        return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return ""


class FloridaLicenseAgent(StateLicenseAgent):
    STATE_CODE = "FL"
    STATUS = "active"

    def __init__(self, workers: Optional[int] = None, record_limit: Optional[int] = None):
        super().__init__(workers=workers or 2)
        # When set, cap records returned per license_type (used by the live
        # verification test so it doesn't walk the whole 268k-row file).
        self.record_limit = record_limit

    def _ensure_csv(self) -> str:
        """Download the DBPR extract to the local cache if missing or stale.
        Returns the local path."""
        os.makedirs(CACHE_DIR, exist_ok=True)
        fresh = (
            os.path.exists(CACHE_PATH)
            and (time.time() - os.path.getmtime(CACHE_PATH)) < CACHE_MAX_AGE
            and os.path.getsize(CACHE_PATH) > 1_000_000
        )
        if fresh:
            return CACHE_PATH
        tmp = CACHE_PATH + ".part"
        r = cffi_requests.get(CSV_URL, impersonate="chrome124", timeout=300, stream=True)
        if r.status_code != 200:
            r.close()
            raise RuntimeError(f"FL DBPR extract HTTP {r.status_code}")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=262144):
                f.write(chunk)
        r.close()
        os.replace(tmp, CACHE_PATH)
        return CACHE_PATH

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        import asyncio

        wanted = PREFIXES.get(license_type, set())
        if not wanted:
            return []
        path = await asyncio.to_thread(self._ensure_csv)
        return await asyncio.to_thread(self._parse_csv, path, license_type, wanted)

    def _parse_csv(self, path: str, license_type: str, wanted: set) -> list[dict]:
        out: list[dict] = []
        with open(path, encoding="latin-1") as f:
            for row in csv.reader(f):
                if len(row) < 21:
                    continue
                if row[C_TYPE] not in wanted:
                    continue
                # keep current licenses only, drop flagged-inactive
                if row[C_PRIMARY] != "C" or row[C_SECONDARY] == "I":
                    continue

                first, last = _split_name(row[C_NAME])
                dba = _clean_dba(row[C_DBA])
                company = dba or (f"{first} {last}".strip())
                if not company:
                    continue

                addr = row[C_ADDR1].strip()
                if row[C_ADDR2].strip():
                    addr = f"{addr} {row[C_ADDR2].strip()}".strip()

                out.append({
                    "company_name": company,
                    "owner_first": first,
                    "owner_last": last,
                    "license_number": row[C_LICNO].strip(),
                    "license_type": license_type,
                    "license_status": "active" if row[C_SECONDARY] in ("A", "") else "inactive",
                    "license_issued_date": _iso_date(row[C_ORIG_DATE]),
                    "license_expiration_date": _iso_date(row[C_EXP_DATE]),
                    "license_issuer": ISSUER,
                    "address": addr,
                    "city": row[C_CITY].strip().title(),
                    "state": "FL",
                    "zip": row[C_ZIP].strip(),
                    "phone": "",
                    "email": "",
                })
                if self.record_limit and len(out) >= self.record_limit:
                    break
        return out
