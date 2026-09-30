"""
Texas (TX) HVAC contractor-license agent — TDLR daily public CSV.

Data path: TDLR publishes a free, captcha-free daily CSV of every Air
Conditioning & Refrigeration *Contractor* at

    https://www.tdlr.texas.gov/dbproduction2/ltairref.csv

(linked from https://www.tdlr.texas.gov/LicenseSearch/licfile.asp). Has a
header row. Plumbing in TX is regulated by a separate board (TSBPE), whose
portal is not a clean download — so this adapter covers HVAC only.

⚠️ CAVEAT (why this is registered but NOT in ENABLED_SOURCES):
The TDLR public extract REDACTS address and phone — both columns are 100%
empty. It carries owner NAME (100%), BUSINESS NAME (98%), LICENSE NUMBER
(bare, e.g. "103"), county, and expiration, but no street address or phone.
Two consequences:
  1. Records fail the Phase-2 "address" minimum and are not directly
     cold-callable (no phone).
  2. The bare license number ("103") does not exact-match BBB's full TX
     format ("TACLA…"), so the only join onto BBB leads is fuzzy company
     name (company_key) — risky for auto-merge.
It is kept as a working adapter because owner-name + business-name + license
is still useful enrichment to layer onto BBB TX HVAC leads once Yashas
decides how to treat address-less records. Enable in config.ENABLED_SOURCES
only deliberately.
"""

import csv
import io
import os
import time
from typing import Optional

from curl_cffi import requests as cffi_requests

from agents.state_licenses.base import StateLicenseAgent

CSV_URL = "https://www.tdlr.texas.gov/dbproduction2/ltairref.csv"
CACHE_DIR = os.path.join("data", "state_cache")
CACHE_PATH = os.path.join(CACHE_DIR, "tx_acr.csv")
CACHE_MAX_AGE = 24 * 3600  # TDLR refreshes daily

ISSUER = "Texas Department of Licensing and Regulation"


def _split_name(name: str):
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


def _iso_date(mdy: str) -> str:
    mdy = (mdy or "").strip()
    parts = mdy.split("/")
    if len(parts) == 3:
        m, d, y = parts
        return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return ""


class TexasLicenseAgent(StateLicenseAgent):
    STATE_CODE = "TX"
    # Data pulls live, but address/phone are redacted upstream — see module
    # docstring. Treated as active (it produces records); left out of
    # ENABLED_SOURCES by default.
    STATUS = "active"

    def __init__(self, workers: Optional[int] = None, record_limit: Optional[int] = None):
        super().__init__(workers=workers or 2)
        self.record_limit = record_limit

    async def targets(self):
        # TX file is HVAC only — no plumbing extract from TDLR.
        if self.STATUS == "BLOCKED":
            return
        yield "hvac"

    def _ensure_csv(self) -> str:
        os.makedirs(CACHE_DIR, exist_ok=True)
        fresh = (
            os.path.exists(CACHE_PATH)
            and (time.time() - os.path.getmtime(CACHE_PATH)) < CACHE_MAX_AGE
            and os.path.getsize(CACHE_PATH) > 500_000
        )
        if fresh:
            return CACHE_PATH
        tmp = CACHE_PATH + ".part"
        r = cffi_requests.get(CSV_URL, impersonate="chrome124", timeout=180, stream=True)
        if r.status_code != 200:
            r.close()
            raise RuntimeError(f"TDLR ACR extract HTTP {r.status_code}")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=262144):
                f.write(chunk)
        r.close()
        os.replace(tmp, CACHE_PATH)
        return CACHE_PATH

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        import asyncio

        if license_type != "hvac":
            return []
        path = await asyncio.to_thread(self._ensure_csv)
        return await asyncio.to_thread(self._parse_csv, path)

    def _parse_csv(self, path: str) -> list[dict]:
        out: list[dict] = []
        with open(path, encoding="latin-1") as f:
            for row in csv.DictReader(f):
                name = (row.get("NAME") or "").strip()
                business = (row.get("BUSINESS NAME") or "").strip()
                first, last = _split_name(name)
                company = business or f"{first} {last}".strip()
                if not company:
                    continue
                lic = (row.get("LICENSE NUMBER") or "").strip()
                subtype = (row.get("LICENSE SUBTYPE") or "").strip()
                out.append({
                    "company_name": company,
                    "owner_first": first,
                    "owner_last": last,
                    "license_number": lic,
                    "license_type": "hvac",
                    "license_status": "active",
                    "license_issued_date": "",
                    "license_expiration_date": _iso_date(row.get("LICENSE EXPIRATION DATE", "")),
                    "license_issuer": ISSUER,
                    # address/phone are redacted in the TDLR public extract
                    "address": "",
                    "city": "",
                    "state": "TX",
                    "zip": "",
                    "phone": "",
                    "email": "",
                    "_county": (row.get("BUSINESS COUNTY") or row.get("COUNTY") or "").strip(),
                    "_license_subtype": subtype,
                })
                if self.record_limit and len(out) >= self.record_limit:
                    break
        return out
