"""
North Carolina (NC) contractor-license agent — public.nclicensing.org.

NC was first marked BLOCKED in Phase 2 (the marketing site nclicensing.org puts
its lookup behind reCAPTCHA). The Task-C retry (2026-06-28) found the real search
app at **public.nclicensing.org is captcha-free** and fully scrapable — no login,
no JS challenge, plain form POST returning an HTML table.

Recipe (all via curl_cffi impersonate="chrome124"):

  1. Prime cookies: GET /Public/Search
  2. Listing: POST /Public/_Search/ with form fields
        ClassificationDefinitionIdnt = <classification id>   (see CLASS_IDS)
        City                         = <city>                 (>=1 text input required)
     -> HTML table, one row per licensee:
        <a onclick="ShowAccountDetails( '<urlenc-token>' );" ...>L.02112</a>  (license #)
        <td>License</td>  <td>Company Name</td>
  3. Detail (stateless, no cookies needed): GET /Public/_ShowAccountDetails/?key=<token>
     -> Contact Name (owner/qualifier), Company, Address, Phone, License #,
        Expiration Date, Active Classifications.

The detail page is the high-value part: it carries the **owner name AND a phone
number AND expiration date** — exactly the reachability + ICP signals we want,
and the phone joins NC licensees directly onto BBB leads (Phase 3 dedup).

Coverage: NC's contractor portal only filters by exact City, so we sweep a
curated list of NC metros (NC_CITIES) rather than the sparse NC subset of
TARGET_CITIES (which misses Charlotte/Raleigh/Greensboro entirely). Within a
license_type we dedup by license number, so a company holding two classes is
fetched once.
"""

import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from curl_cffi import requests as cffi_requests

from agents.state_licenses.base import StateLicenseAgent

BASE = "https://public.nclicensing.org"
SEARCH_PRIME = f"{BASE}/Public/Search"
SEARCH_POST = f"{BASE}/Public/_Search/"
DETAIL_URL = f"{BASE}/Public/_ShowAccountDetails/?key={{key}}"

ISSUER = "North Carolina State Board of Examiners of Plumbing, Heating & Fire Sprinkler Contractors"

# Classification dropdown ids (verified live against the search form). We take
# only *Contractor* classes (business licenses) for our ICP, not the technician
# classes (individuals) nor Fuel-Piping / Fire-Sprinkler.
CLASS_IDS = {
    "plumbing": ["16", "17", "20"],          # Plumbing Class I / II, Restricted Limited
    "hvac": ["8", "9", "11", "13", "14"],    # Heating Group 1 I/II, Group 2, Group 3 I/II
}

# Curated NC metros / population centers — exact-City filter coverage.
NC_CITIES = [
    "Charlotte", "Raleigh", "Greensboro", "Durham", "Winston-Salem",
    "Fayetteville", "Cary", "Wilmington", "High Point", "Concord",
    "Greenville", "Asheville", "Gastonia", "Jacksonville", "Chapel Hill",
    "Rocky Mount", "Huntersville", "Burlington", "Wilson", "Kannapolis",
    "Apex", "Hickory", "Wake Forest", "Indian Trail", "Mooresville",
    "Goldsboro", "Monroe", "Salisbury", "Holly Springs", "Matthews",
    "New Bern", "Sanford", "Cornelius", "Garner", "Thomasville",
    "Statesville", "Asheboro", "Mint Hill", "Kernersville", "Morrisville",
]

# detail fan-out concurrency (stateless GETs) — polite but not glacial
DETAIL_WORKERS = 8

_TOKEN_RE = re.compile(r"ShowAccountDetails\(\s*'([^']+)'\s*\)")
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_PAIR_RE = re.compile(
    r'<div class="display-label">(.*?)</div>\s*'
    r'<div class="display-field"[^>]*>(.*?)</div>',
    re.S | re.I,
)
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_CITYLINE_RE = re.compile(r"^(.*),\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)$")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", html or "")).strip()


def _unescape(s: str) -> str:
    return (
        s.replace("&amp;", "&").replace("&#39;", "'").replace("&quot;", '"')
        .replace("&lt;", "<").replace("&gt;", ">")
    )


_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "jr.", "sr."}


def _split_name(name: str):
    """'Tony Chad Woodall' -> ('Tony', 'Woodall'). First token + last real
    surname token, skipping trailing generational suffixes (Jr/Sr/III) so a
    'Charles Earnhardt Jr' doesn't land surname='Jr'."""
    toks = (name or "").strip().split()
    # drop trailing suffix tokens
    while len(toks) > 1 and toks[-1].lower().strip(".,") in _SUFFIXES:
        toks.pop()
    if not toks:
        return "", ""
    if len(toks) == 1:
        return "", toks[0].title()
    return toks[0].title(), toks[-1].title()


def _iso_date(mdy: str) -> str:
    mdy = (mdy or "").strip()
    parts = mdy.split("/")
    if len(parts) == 3:
        m, d, y = parts
        return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return ""


def _get(url: str, session=None, attempts: int = 3, **kw):
    """GET/POST with retry on transient curl_cffi errors."""
    last = None
    for i in range(attempts):
        try:
            caller = session if session is not None else cffi_requests
            if kw.get("_post"):
                return caller.post(url, data=kw["data"], impersonate="chrome124", timeout=60)
            return caller.get(url, impersonate="chrome124", timeout=60)
        except Exception as e:  # noqa: BLE001 - transient network, retry
            last = e
    raise last


class NorthCarolinaLicenseAgent(StateLicenseAgent):
    STATE_CODE = "NC"
    STATUS = "active"

    def __init__(self, workers: Optional[int] = None, record_limit: Optional[int] = None,
                 cities: Optional[list] = None):
        super().__init__(workers=workers or 4)
        # cap unique licensees returned per license_type (used by the live test)
        self.record_limit = record_limit
        self.cities = cities or NC_CITIES

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        class_ids = CLASS_IDS.get(license_type, [])
        if not class_ids:
            return []
        return await asyncio.to_thread(self._scrape, license_type, class_ids)

    # ── sync worker (runs in a thread) ────────────────────────────────────
    def _scrape(self, license_type: str, class_ids: list) -> list[dict]:
        session = cffi_requests.Session(impersonate="chrome124", timeout=60)
        _get(SEARCH_PRIME, session=session)  # prime cookies

        # Collect unique (token, license_number, company) across cities×classes.
        seen: dict[str, dict] = {}
        for city in self.cities:
            for cid in class_ids:
                for tok, lic, company in self._listing(session, city, cid):
                    if lic and lic not in seen:
                        seen[lic] = {"token": tok, "license_number": lic, "company": company}
            if self.record_limit and len(seen) >= self.record_limit:
                break

        rows = list(seen.values())
        if self.record_limit:
            rows = rows[: self.record_limit]

        # Fan out detail fetches (stateless GETs).
        out: list[dict] = []
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            for rec in pool.map(self._detail, rows):
                if rec:
                    rec["license_type"] = license_type
                    out.append(rec)
        return out

    def _listing(self, session, city: str, cid: str):
        """Yield (token, license_number, company) for one city×classification."""
        try:
            r = _get(SEARCH_POST, session=session, _post=True,
                     data={"ClassificationDefinitionIdnt": cid, "City": city})
        except Exception:
            return
        if r.status_code != 200:
            return
        for row_html in _ROW_RE.findall(r.text):
            if "ShowAccountDetails" not in row_html:
                continue
            m = _TOKEN_RE.search(row_html)
            tds = _TD_RE.findall(row_html)
            if not m or not tds:
                continue
            lic = _text(tds[0])
            company = _unescape(_text(tds[2])) if len(tds) > 2 else ""
            yield m.group(1), lic, company

    def _detail(self, rec: dict) -> Optional[dict]:
        """Fetch + parse one licensee detail page into a normalized record."""
        try:
            r = _get(DETAIL_URL.format(key=rec["token"]))
        except Exception:
            r = None
        fields = {}
        if r is not None and r.status_code == 200:
            for label, val_html in _PAIR_RE.findall(r.text):
                fields[_text(label).lower()] = val_html

        name = _text(fields.get("name", ""))
        first, last = _split_name(_unescape(name))
        company = _unescape(_text(fields.get("company", ""))) or rec["company"]

        # Address: "110 Fortune Way<br />Raleigh, NC  27609"
        addr_parts = [p.strip() for p in _BR_RE.split(fields.get("address", "")) if _text(p)]
        street, city, state, zipc = "", "", "NC", ""
        if addr_parts:
            street = _unescape(_text(addr_parts[0]))
        if len(addr_parts) > 1:
            cm = _CITYLINE_RE.match(_text(addr_parts[-1]))
            if cm:
                city, state, zipc = cm.group(1).strip().title(), cm.group(2), cm.group(3)

        phone = _text(fields.get("phone", ""))
        exp = _iso_date(_text(fields.get("expiration date", "")))
        lic = _text(fields.get("license #", "")) or rec["license_number"]

        if not company:
            return None
        return {
            "company_name": company,
            "owner_first": first,
            "owner_last": last,
            "license_number": lic,
            "license_status": "active",  # search only returns active licensees
            "license_issued_date": "",
            "license_expiration_date": exp,
            "license_issuer": ISSUER,
            "address": street,
            "city": city,
            "state": state,
            "zip": zipc,
            "phone": phone,
            "email": "",
        }
