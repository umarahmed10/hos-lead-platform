"""
BBB Agent — async port of bbb_search_scraper.py + bbb_profile_parser.py.

Ported behaviors (see CLAUDE.md Phase 2):
  - curl_cffi with Chrome impersonation bypasses BBB's Cloudflare TLS
    fingerprinting (JA3/JA4). Sessions rotate on binary-garbage rejection.
  - Two-stage flow per (city, state, query): search pages -> profile pages.
  - Profile extraction falls back to search-context city/state when the
    page itself doesn't expose it (this was the #1 cause of missing
    city/state in v2 production data).

BaseAgent's run_one()/run() drive concurrency; this class only supplies
fetch_one() / parse() / targets(), per the "never implement concurrency
primitives in agent subclasses" rule.
"""

import asyncio
import json
import os
import random
import re
import time
import urllib.parse
from typing import Any, AsyncIterator, List, Optional, Set
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests

import config
from agents.base import BaseAgent
from config import TARGET_CITIES
from core.dedup import company_key as _company_key

IMPERSONATE_TARGETS = ["chrome124", "chrome120", "chrome116", "edge101", "safari17_2_ios"]

SUSPECT_TOKENS = [
    "verify you are human", "just a moment...",
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "access denied", "ddos-guard", "px-captcha",
]

SKIP_SUFFIXES = (
    "/details", "/leave-a-review", "/customer-reviews",
    "/complaints", "/accreditation-information", "/reviews",
)

_MIN_REAL_PAGE_BYTES = 20_000

# Save up to this many raw profile HTMLs per state into fixtures/bbb/{state}/
# so the parser can be regression-tested offline (Phase 1e). Counts are
# process-local; existing files on disk are never overwritten.
FIXTURE_DIR = "fixtures/bbb"
FIXTURE_CAP_PER_STATE = 3
_fixture_counts: dict = {}


def _save_fixture(state: str, url: str, html: str) -> None:
    """Best-effort: persist a raw profile HTML for offline parser tests.
    Never raises — fixture capture must not affect scraping."""
    try:
        st = (state or "XX").upper()
        if _fixture_counts.get(st, 0) >= FIXTURE_CAP_PER_STATE:
            return
        slug = url.rstrip("/").split("/")[-1] or "profile"
        slug = re.sub(r"[^A-Za-z0-9_-]", "", slug)[:80]
        out_dir = os.path.join(FIXTURE_DIR, st)
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{slug}.html")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(html)
            # only count fixtures we actually wrote
            _fixture_counts[st] = sum(
                1 for n in os.listdir(out_dir) if n.endswith(".html")
            )
    except Exception:
        pass


def _make_session() -> cffi_requests.Session:
    s = cffi_requests.Session(impersonate=random.choice(IMPERSONATE_TARGETS))
    s.headers.update({
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "max-age=0",
    })
    return s


def _looks_like_binary(html: str) -> bool:
    if not html:
        return False
    head = html[:2000]
    if not head:
        return False
    if head.count("<") >= 10:
        return False
    fffd = head.count("�")
    ctrl = sum(1 for c in head if c < " " and c not in "\r\n\t")
    return (fffd + ctrl) / len(head) > 0.10


def _is_shell_page(html: str) -> bool:
    if not html:
        return True
    if len(html) < _MIN_REAL_PAGE_BYTES:
        return True
    return html.count("<a ") < 5


def _detect_suspect_page(html: str) -> List[str]:
    if not html:
        return []
    lower = html.lower()
    return [t for t in SUSPECT_TOKENS if t in lower]


def _has_no_results_page(html: str) -> bool:
    if not html:
        return False
    head = html.lower()[:5000]
    return "no results found" in head or "search again" in head


def build_search_url(city: str, state: str, query: str, page: int = 1) -> str:
    parts = ["find_country=USA"]
    loc = f"{city}, {state}"
    parts.append(f"find_loc={urllib.parse.quote(loc, safe='')}")
    pretty_query = query.strip().title()
    parts.append(f"find_text={urllib.parse.quote(pretty_query, safe='')}")
    parts.append("find_type=Category")
    parts.append(f"page={page}")
    return "https://www.bbb.org/search?" + "&".join(parts)


def _normalize_profile_url(href: str) -> Optional[str]:
    if not href:
        return None
    href = href.strip()
    if href.startswith("/"):
        href = "https://www.bbb.org" + href
    href = href.split("?")[0].split("#")[0]
    if "/profile/" not in href:
        return None
    if not href.startswith("https://www.bbb.org/"):
        return None
    for suf in SKIP_SUFFIXES:
        if href.endswith(suf):
            href = href[: -len(suf)]
    href = re.sub(r"/addressId/\d+$", "", href, flags=re.IGNORECASE)
    href = re.sub(r"/locationId/\d+$", "", href, flags=re.IGNORECASE)
    if not re.match(r"^https://www\.bbb\.org/[a-z]{2}/.+/profile/.+/.+", href):
        return None
    return href


def extract_profile_links(html: str) -> List[str]:
    soup = BeautifulSoup(html, "lxml")
    anchors = [a.get("href", "") for a in soup.select('a[href*="/profile/"]')]
    abs_urls = re.findall(r'https://www\.bbb\.org/[a-z]{2}/[^"\' <>]+/profile/[^"\' <>]+', html)
    rel_urls = re.findall(r'/[a-z]{2}/[^"\' <>]+/profile/[^"\' <>]+', html)

    seen: Set[str] = set()
    out: List[str] = []
    for raw in anchors + abs_urls + rel_urls:
        norm = _normalize_profile_url(raw)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(norm)
    return out


def clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def extract_bbb_category(url: str) -> str:
    m = re.search(r"/profile/([^/]+)/", url or "")
    return m.group(1).lower() if m else ""


def extract_company_from_url(url: str) -> Optional[str]:
    path = urlparse(url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if not parts:
        return None
    skip_segments = {
        "addressid", "locationid", "customerreviews",
        "reviews", "complaints", "details", "accreditation-information",
    }
    slug = None
    for part in reversed(parts):
        if part.lower() in skip_segments or re.fullmatch(r"\d+", part):
            continue
        slug = part
        break
    if not slug:
        return None
    slug = re.sub(r"-\d{4,}-\d+$", "", slug)
    slug = re.sub(r"-\d+$", "", slug)
    slug = slug.strip("- ")
    if not slug:
        return None
    words = [w for w in slug.split("-") if w]
    lowercase_words = {"and", "of", "the", "for", "in", "on", "at", "to", "by", "a", "an"}
    acronym_words = {"llc": "LLC", "ac": "AC", "hvac": "HVAC", "usa": "USA",
                      "lp": "LP", "pc": "PC", "inc": "Inc", "co": "Co"}
    formatted = []
    for i, word in enumerate(words):
        wl = word.lower()
        if wl in acronym_words:
            formatted.append(acronym_words[wl])
        elif i > 0 and wl in lowercase_words:
            formatted.append(wl)
        else:
            formatted.append(word.capitalize())
    return " ".join(formatted)


def extract_phone(soup: BeautifulSoup) -> Optional[str]:
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("tel:"):
            digits = re.sub(r"\D", "", href)
            if len(digits) >= 10:
                if len(digits) == 11 and digits[0] == "1":
                    digits = digits[1:]
                if len(digits) == 10:
                    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
                return digits
    text = soup.get_text(" ", strip=True)
    m = re.search(r"\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}", text)
    return clean_whitespace(m.group(0)) if m else None


def extract_website(soup: BeautifulSoup) -> Optional[str]:
    for a in soup.find_all("a", href=True):
        text = clean_whitespace(a.get_text()).lower()
        href = a["href"].strip()
        if "visit website" in text and href.startswith("http"):
            return href
    skip_domains = {
        "facebook.com", "twitter.com", "instagram.com", "linkedin.com",
        "youtube.com", "yelp.com", "google.com", "maps.google.com",
        "scamsurvivaltoolkit.bbbmarketplacetrust.org",
    }
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("http") and "bbb.org" not in href:
            netloc = urlparse(href).netloc.lower()
            if any(d in netloc for d in skip_domains):
                continue
            return href
    return None


def strip_prefixes(name: str) -> str:
    prefixes = ["mr.", "mr ", "mrs.", "mrs ", "ms.", "ms ", "dr.", "dr ", "sir ", "prof.", "prof "]
    lowered = name.lower().strip()
    for p in prefixes:
        if lowered.startswith(p):
            return name[len(p):].strip()
    return name.strip()


def split_first_last(full_name: str):
    full_name = clean_whitespace(full_name)
    if not full_name:
        return None, None
    full_name = strip_prefixes(full_name)
    parts = full_name.split()
    if len(parts) == 1:
        return parts[0], None
    return parts[0], parts[-1]


def parse_contact_and_designation(raw_text: str):
    raw_text = clean_whitespace(raw_text)
    if not raw_text:
        return None, None, None
    if "," in raw_text:
        name_part, designation = raw_text.split(",", 1)
        designation = clean_whitespace(designation)
    else:
        name_part, designation = raw_text, None
    first, last = split_first_last(name_part)
    return first, last, designation


def extract_principal_contact_and_designation(soup: BeautifulSoup):
    text_nodes = [clean_whitespace(t) for t in soup.stripped_strings if clean_whitespace(t)]
    principal_stop = {"customer contacts", "additional email addresses", "social media",
                       "business categories", "business management", "licensing information",
                       "additional information"}
    bm_stop = {"principal contacts", "customer contacts", "additional email addresses",
               "social media", "business categories", "licensing information",
               "additional information"}

    def norm(t):
        return clean_whitespace(t).lower().rstrip(":")

    for i, text in enumerate(text_nodes):
        if norm(text) == "principal contacts":
            for j in range(i + 1, min(i + 8, len(text_nodes))):
                candidate = text_nodes[j]
                if norm(candidate) in principal_stop:
                    break
                if re.search(r"[A-Za-z]", candidate) and len(candidate) > 3:
                    return parse_contact_and_designation(candidate)
    for i, text in enumerate(text_nodes):
        if norm(text) == "business management":
            for j in range(i + 1, min(i + 8, len(text_nodes))):
                candidate = text_nodes[j]
                if norm(candidate) in bm_stop:
                    break
                if re.search(r"[A-Za-z]", candidate) and len(candidate) > 3:
                    return parse_contact_and_designation(candidate)
    return None, None, None


def extract_city_state(soup: BeautifulSoup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            if isinstance(data, list):
                data = data[0] if data else {}
            if isinstance(data, dict):
                addr = data.get("address", {})
                if isinstance(addr, dict):
                    city = addr.get("addressLocality") or addr.get("city")
                    state = addr.get("addressRegion") or addr.get("state")
                    if city and state:
                        return clean_whitespace(city), clean_whitespace(state)[:2].upper()
        except Exception:
            continue

    text_nodes = [clean_whitespace(t) for t in soup.stripped_strings if clean_whitespace(t)]
    zip_pattern = re.compile(r"^([A-Za-z .'\-]{2,40}),\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?$")
    city_state_pattern = re.compile(r"^([A-Za-z .'\-]{2,40}),\s*([A-Z]{2})$")
    for t in text_nodes:
        if len(t) > 60:
            continue
        m = zip_pattern.match(t)
        if m:
            return clean_whitespace(m.group(1)), m.group(2)
    for t in text_nodes:
        if len(t) > 40:
            continue
        m = city_state_pattern.match(t)
        if m:
            return clean_whitespace(m.group(1)), m.group(2)

    full_text = " ".join(text_nodes)
    m = re.search(r"\b([A-Z][a-zA-Z .'\-]{1,30}),\s*([A-Z]{2})\s+\d{5}\b", full_text)
    if m:
        return m.group(1).strip(), m.group(2)
    return None, None


# A bare \d{5} grabbed street numbers ("12920 Walsingham Rd" -> "12920").
# The real ZIP always follows the 2-letter state abbreviation in a
# "<city>, <ST> <ZIP>" address tail, so anchor on the state.
_ZIP_AFTER_STATE_RE = re.compile(r"\b[A-Z]{2}\s+(\d{5}(?:-\d{4})?)\b")


def extract_zip(soup: BeautifulSoup) -> str:
    # 1) JSON-LD postalCode is the highest-confidence source when present.
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict):
                continue
            addr = node.get("address", {})
            if isinstance(addr, dict):
                pc = addr.get("postalCode")
                if pc and re.match(r"^\d{5}(?:-\d{4})?$", str(pc).strip()):
                    return str(pc).strip()

    # 2) Otherwise take the ZIP that follows a state abbreviation. Use the
    #    LAST such match — the business address block sits below page chrome.
    text_nodes = [clean_whitespace(t) for t in soup.stripped_strings if clean_whitespace(t)]
    found = ""
    for t in text_nodes:
        if len(t) > 80:
            continue
        m = _ZIP_AFTER_STATE_RE.search(t)
        if m:
            found = m.group(1)
    return found


def extract_street_address(soup: BeautifulSoup) -> Optional[str]:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            if isinstance(data, list):
                data = data[0] if data else {}
            if isinstance(data, dict):
                addr = data.get("address", {})
                if isinstance(addr, dict):
                    street = addr.get("streetAddress", "")
                    if street:
                        return clean_whitespace(street)
        except Exception:
            continue

    text_nodes = [clean_whitespace(t) for t in soup.stripped_strings if clean_whitespace(t)]
    street_pattern = re.compile(
        r"^\d{1,6}\s+[A-Za-z0-9 .'\-]{2,60}\s+"
        r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Dr|Drive|Rd|Road|"
        r"Ln|Lane|Way|Ct|Court|Pl|Place|Pkwy|Parkway|Cir|Circle|"
        r"Hwy|Highway|Trail|Trl|Loop|Pike|Run|Pass|Ter|Terrace|"
        r"Row|Path|Walk|Sq|Square|Ste|Suite)[A-Za-z0-9 .#,\-]*$",
        re.IGNORECASE,
    )
    po_pattern = re.compile(r"^P\.?O\.?\s*Box\s+\d+", re.IGNORECASE)
    for t in text_nodes:
        if len(t) < 8 or len(t) > 120:
            continue
        if street_pattern.match(t) or po_pattern.match(t):
            return t
    return None


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


# ── Extra BBB profile fields (Phase 1c) ──────────────────────────────────
# BBB renders most facts as label/value pairs that BeautifulSoup splits into
# separate stripped_strings ("Years in Business:" then "30"), but sometimes
# inline ("Years in Business: 30"). _label_value handles both forms.
_RATING_RE = re.compile(r"^(A\+|A-|A|B\+|B-|B|C\+|C-|C|D\+|D-|D|F|NR)$")
_PHONE_FIELD_RE = re.compile(r"\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
_LICENSE_LABEL = "license number of"
_ISSUER_RE = re.compile(
    r"Department|Board|County|Licensing|Regulation|Commission|Division|Bureau|Authority"
)
_CAT_STOP = {
    "products and services", "about this business", "business details",
    "read more", "show less", "alternate names", "business management",
    "additional contact information", "hours of operation", "latest reviews",
    "customer reviews", "photos and videos", "principal contacts",
    "customer contacts", "licensing information", "social media",
}


def _text_nodes(soup: BeautifulSoup) -> List[str]:
    return [clean_whitespace(t) for t in soup.stripped_strings if clean_whitespace(t)]


def _label_value(nodes: List[str], label: str, max_lookahead: int = 3, pred=None) -> str:
    """Return the value associated with `label`. Matches both inline
    ("Label: value") and split ("Label:" + next node) layouts. `pred`, if
    given, filters candidate values; the first passing one wins."""
    lab = label.lower().rstrip(":")
    for i, n in enumerate(nodes):
        head = n.lower().split(":", 1)[0].strip()
        if ":" in n and head == lab:
            inline = n.split(":", 1)[1].strip()
            if inline and (pred is None or pred(inline)):
                return inline
        if n.lower().rstrip(":") == lab:
            for j in range(i + 1, min(i + 1 + max_lookahead, len(nodes))):
                v = nodes[j].strip()
                if not v or v == ",":
                    continue
                if pred is None or pred(v):
                    return v
                break
    return ""


def _extract_license(nodes: List[str]):
    """First license number + its issuing agency from the
    'BBB records show a license number of X ... issued by Y' block."""
    for i, n in enumerate(nodes):
        if _LICENSE_LABEL not in n.lower():
            continue
        lic_num = ""
        m = re.search(r"license number of\s+([A-Za-z0-9\-]+)", n)
        if m:
            lic_num = m.group(1)
        else:
            for j in range(i + 1, min(i + 3, len(nodes))):
                cand = nodes[j].strip()
                if re.match(r"^[A-Za-z0-9\-]{4,}$", cand) and any(c.isdigit() for c in cand):
                    lic_num = cand
                    break
        # strip a county "I-" reissue prefix so the state license # is canonical
        lic_num = re.sub(r"^I-", "", lic_num)
        issuer = ""
        for j in range(i, min(i + 10, len(nodes))):
            if "issued by" in nodes[j].lower():
                for k in range(j + 1, min(j + 6, len(nodes))):
                    cand = nodes[k].strip()
                    if cand.startswith(".") or not cand:
                        continue
                    if _ISSUER_RE.search(cand):
                        issuer = cand
                        break
                break
        if lic_num:
            return lic_num, issuer
    return "", ""


def _extract_list_section(nodes: List[str], heading: str) -> List[str]:
    """Collect the values under a heading (Business Categories, Alternate
    Names) until the next label/heading or a paragraph node. BBB renders
    each value as its own text node with standalone ',' separator nodes —
    so we append whole nodes and skip the commas (splitting inside a node
    would shred DBA names like 'JDCAB, LLC')."""
    hl = heading.lower().rstrip(":")
    out: List[str] = []
    for i, n in enumerate(nodes):
        if n.lower().rstrip(":") != hl:
            continue
        for j in range(i + 1, min(i + 60, len(nodes))):
            v = nodes[j].strip()
            vl = v.lower().rstrip(":")
            if vl in _CAT_STOP or v.startswith("BBB ") or v.endswith(":"):
                break
            if len(v) > 45:  # ran into a prose paragraph -> section ended
                break
            if v == "," or not v:
                continue
            out.append(v)
        break
    return out


def extract_bbb_details(soup: BeautifulSoup) -> dict:
    nodes = _text_nodes(soup)
    joined = " ".join(nodes)

    accredited = 1 if (
        re.search(r"is BBB Accredited\b", joined)
        and not re.search(r"is not BBB Accredited", joined)
    ) else 0

    rating = _label_value(nodes, "BBB Rating", pred=lambda v: bool(_RATING_RE.match(v)))

    yib_raw = _label_value(nodes, "Years in Business", pred=lambda v: v.replace(",", "").isdigit())
    years_in_business = int(yib_raw.replace(",", "")) if yib_raw else None

    started_raw = _label_value(nodes, "Business Started", pred=lambda v: bool(re.search(r"\d{4}", v)))
    started_year = None
    if started_raw:
        ym = re.search(r"(\d{4})", started_raw)
        if ym:
            started_year = int(ym.group(1))

    fax = _label_value(nodes, "Primary Fax", pred=lambda v: bool(_PHONE_FIELD_RE.search(v)))
    secondary = _label_value(nodes, "Other Phone", pred=lambda v: bool(_PHONE_FIELD_RE.search(v)))

    lic_num, lic_issuer = _extract_license(nodes)
    alternate_names = _extract_list_section(nodes, "Alternate Names")
    business_categories = _extract_list_section(nodes, "Business Categories")

    return {
        "bbb_accredited": accredited,
        "bbb_rating": rating,
        "years_in_business": years_in_business,
        "business_started_year": started_year,
        "license_number": lic_num,
        "license_issuer": lic_issuer,
        "secondary_phone": secondary,
        "fax_phone": fax,
        "alternate_names": json.dumps(alternate_names) if alternate_names else "",
        "business_categories": json.dumps(business_categories) if business_categories else "",
    }



# ── Target-level resume (added 2026-08-24) ────────────────────────────────
# BaseAgent.run() queues every (city, state, query) target upfront and has no
# checkpoint, so any interruption used to restart the whole 6,000-target
# sweep from city #1.
#
# Checkpoints go to a plain append-only text file, NOT to leads.db. The DB
# commits in batches of PERSIST_BATCH, which holds a write transaction open
# across many inserts; a second writer then blocks on it for the full
# busy_timeout and stalls every worker behind the semaphore. Measured: 2.7
# leads/sec -> 0.04 leads/sec. An append to a text file takes no lock.
_TARGETS_DONE_PATH = os.path.join(os.path.dirname(config.DB_PATH), "bbb_targets_done.txt")


def _load_done(source: str) -> Set[str]:
    try:
        with open(_TARGETS_DONE_PATH, encoding="utf-8") as f:
            return {line.rstrip("\n") for line in f if line.strip()}
    except FileNotFoundError:
        return set()
    except Exception:
        return set()


def _mark_done(source: str, key: str) -> None:
    try:
        os.makedirs(os.path.dirname(_TARGETS_DONE_PATH), exist_ok=True)
        with open(_TARGETS_DONE_PATH, "a", encoding="utf-8") as f:
            f.write(key + "\n")
    except Exception:
        pass


class BBBAgent(BaseAgent):
    name = "bbb"

    def __init__(self, workers: Optional[int] = None):
        super().__init__(workers=workers or config.WORKERS["bbb"])
        self._search_session: Optional[cffi_requests.Session] = None
        self._profile_session: Optional[cffi_requests.Session] = None
        self._global_seen_slugs: Set[str] = set()
        self._since_metrics_emit = 0

    async def __aenter__(self) -> "BBBAgent":
        await super().__aenter__()
        self._search_session = _make_session()
        self._profile_session = _make_session()
        return self

    async def __aexit__(self, *exc) -> None:
        self._search_session = None
        self._profile_session = None
        await super().__aexit__(*exc)

    async def targets(self) -> AsyncIterator[Any]:
        """Yields (city, state, query) for the full v2 TARGET_CITIES list,
        skipping targets already completed in a previous run."""
        done = _load_done("bbb")
        skipped = 0
        for city, state in TARGET_CITIES:
            for query in config.BBB_QUERIES:
                key = f"{city}|{state}|{query}"
                if key in done:
                    skipped += 1
                    continue
                yield (city, state, query)
        if skipped:
            print(f"[bbb] resume: skipped {skipped:,} targets already done")

    async def fetch_one(self, target: Any) -> Optional[str]:
        """
        target is either:
          - (city, state, query): fetch page 1 of the search results
          - a profile URL string: fetch the profile page
        Returns raw HTML, or None on failure / Cloudflare rejection.
        """
        import asyncio

        if isinstance(target, str):
            return await asyncio.to_thread(self._fetch_profile_sync, target)
        city, state, query = target
        return await asyncio.to_thread(self._fetch_search_sync, city, state, query)

    def _fetch_search_sync(self, city: str, state: str, query: str) -> Optional[str]:
        """Fetches and paginates a (city, state, query) search, concatenating
        profile-bearing pages' HTML with a delimiter the parser splits on."""
        pages_html = []
        empty_streak = 0
        max_pages = getattr(config, "MAX_SEARCH_PAGES", 5)

        for page in range(1, max_pages + 1):
            if self._should_stop:
                break
            url = build_search_url(city, state, query, page)
            html = self._get_with_session(self._search_session, url, is_search=True)
            if html is None:
                self._search_session = _make_session()
                html = self._get_with_session(self._search_session, url, is_search=True)
                if html is None:
                    break

            if _is_shell_page(html) or _detect_suspect_page(html):
                self._search_session = _make_session()
                time.sleep(random.uniform(2.0, 4.0))
                html = self._get_with_session(self._search_session, url, is_search=True)
                if html is None or _is_shell_page(html):
                    break

            if _has_no_results_page(html) and page == 1:
                break

            links = extract_profile_links(html)
            if not links:
                empty_streak += 1
                if empty_streak >= getattr(config, "EMPTY_PAGE_STREAK_LIMIT", 2):
                    break
            else:
                empty_streak = 0
                pages_html.append(html)

            time.sleep(random.uniform(config.REQUEST_DELAY_MIN, config.REQUEST_DELAY_MAX))

        if not pages_html:
            return None
        return "\n<!--PAGE_BREAK-->\n".join(pages_html)

    def _fetch_profile_sync(self, url: str) -> Optional[str]:
        time.sleep(random.uniform(0.8, 1.5))

        html = self._get_with_session(self._profile_session, url, is_search=False)

        # Shell/challenge page -> rotate session and retry once
        if html is not None and (_is_shell_page(html) or bool(_detect_suspect_page(html))):
            time.sleep(random.uniform(4.0, 7.0))
            self._profile_session = _make_session()
            html = self._get_with_session(self._profile_session, url, is_search=False)

        if html is None:
            self._profile_session = _make_session()
            html = self._get_with_session(self._profile_session, url, is_search=False)

        # Still blocked after retry -> give up
        if html is not None and (_is_shell_page(html) or bool(_detect_suspect_page(html))):
            return None

        return html

    def _get_with_session(self, session, url: str, is_search: bool) -> Optional[str]:
        timeout_val = float(config_v2_timeout())
        for attempt in range(3):
            try:
                resp = session.get(url, timeout=timeout_val, allow_redirects=True)
            except Exception:
                time.sleep(random.uniform(2.0, 4.0))
                continue
            if resp.status_code == 200:
                text = resp.text
                if _looks_like_binary(text):
                    return None
                return text
            if resp.status_code in (403, 429, 500, 502, 503, 504):
                time.sleep(random.uniform(3.0, 6.0) * (attempt + 1))
                continue
            return None
        return None

    async def parse(self, raw: str, target: Any) -> list[dict]:
        """
        For search-page targets: extract profile URLs, fetch + parse each
        profile inline (this keeps run_one() returning fully-formed leads
        that callers can insert directly).
        """
        import asyncio
        import core.database as database

        if isinstance(target, str):
            # Shouldn't normally hit this path directly — profiles are
            # fetched as part of a search target's parse() below.
            return []

        city, state, query = target
        pages = raw.split("\n<!--PAGE_BREAK-->\n")
        profile_urls: List[str] = []
        seen = set()
        for page_html in pages:
            for link in extract_profile_links(page_html):
                slug = link.rstrip("/").split("/")[-1]
                if slug in self._global_seen_slugs or slug in seen:
                    continue
                seen.add(slug)
                self._global_seen_slugs.add(slug)
                profile_urls.append(link)

        leads = []
        for url in profile_urls:
            if self._should_stop:
                break
            profile_html = await asyncio.to_thread(self._fetch_profile_sync, url)
            if profile_html is None:
                continue
            lead = self._extract_lead(profile_html, url, city, state)
            if lead is None:
                continue
            # Capped per-state fixture capture for offline parser tests.
            _save_fixture(lead.get("state") or state, url, profile_html)
            leads.append(lead)

            self._since_metrics_emit += 1
            if self._since_metrics_emit >= 50:
                self._since_metrics_emit = 0
                self._emit_metrics()

            # This runs directly in the parse() coroutine (not inside a
            # to_thread-wrapped sync helper) — a blocking time.sleep() here
            # freezes the *entire* event loop for every concurrent target,
            # not just this one. await asyncio.sleep() yields instead.
            await asyncio.sleep(random.uniform(config.REQUEST_DELAY_MIN, config.REQUEST_DELAY_MAX))

        # Checkpoint: this (city, state, query) is finished. A restart skips it.
        if not self._should_stop:
            await asyncio.to_thread(_mark_done, "bbb", f"{city}|{state}|{query}")

        return leads

    def _extract_lead(self, html: str, url: str, search_city: str, search_state: str) -> Optional[dict]:
        soup = BeautifulSoup(html, "lxml")
        company = extract_company_from_url(url) or ""
        if not company:
            return None

        first_name, last_name, designation = extract_principal_contact_and_designation(soup)
        phone = extract_phone(soup) or ""
        website = extract_website(soup) or ""
        city, state = extract_city_state(soup)
        city = city or search_city
        state = state or search_state
        street_address = extract_street_address(soup) or ""
        zip_code = extract_zip(soup)

        phone_normalized = normalize_phone(phone)
        call_at_ist = ""
        if phone_normalized:
            try:
                import core.npa_timezone as npa_timezone
                call_at_ist = npa_timezone.get_call_window(phone_normalized)
            except ImportError:
                call_at_ist = ""  # Phase 3 builds this module

        details = extract_bbb_details(soup)

        lead = {
            "company_name": company,
            "owner_first": first_name or "",
            "owner_last": last_name or "",
            "designation": designation or "",
            "phone_biz": phone,
            "phone_normalized": phone_normalized,
            "address": street_address,
            "city": city or "",
            "state": state or "",
            "zip": zip_code,
            "call_at_ist": call_at_ist,
            "primary_source": "bbb",
            "all_sources": json.dumps(["bbb"]),
            "bbb_url": url,
            "website": website,
            "review_count_bbb": None,
            "company_key": _company_key(company, state or ""),
            "pipeline_stage": "collected",
        }
        lead.update(details)
        return lead

    def _emit_metrics(self) -> None:
        super()._emit_metrics()


def config_v2_timeout() -> float:
    return float(getattr(config, "CONNECT_TIMEOUT", 8) + getattr(config, "READ_TIMEOUT", 15))
