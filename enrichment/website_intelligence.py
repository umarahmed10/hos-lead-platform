"""
Website intelligence — fetches a lead's website and extracts hiring,
financing, booking, and membership signals, plus a coarse quality rating.
These are among the strongest buying-intent signals per CLAUDE.md.
"""

import json
import re
from typing import Optional, Tuple
from urllib.parse import urlparse

import aiohttp
from bs4 import BeautifulSoup

from scoring.classifier import classify_company

_PLACEHOLDER_DOMAINS = (
    "bbbmarketplacetrust.org", "facebook.com", "yellowpages.com",
    "angi.com", "homeadvisor.com",
)

_HIRING_SIGNALS = (
    "join our team", "we're hiring", "we are hiring", "now hiring", "join the team",
    "career", "careers", "apply now", "apply online", "employment opportunities",
    "job openings", "open positions", "work with us", "work for us",
)

_FINANCING_SIGNALS = (
    "goodleap", "good leap", "wisetack", "wise tack", "service finance",
    "synchrony", "greensky", "green sky", "enerbank", "hearth financing",
    "financing available", "0% financing", "zero percent", "monthly payments",
    "apply for financing", "finance your", "hvac financing", "plumbing financing",
)

_BOOKING_PLATFORM_SIGNALS = (
    ("servicetitan", "ServiceTitan"),
    ("housecall pro", "HousecallPro"),
    ("jobber", "Jobber"),
    ("fieldedge", "FieldEdge"),
    ("razorsync", "RazorSync"),
    ("workiz", "Workiz"),
    ("successware", "Successware"),
    ("serv-suite", "ServSuite"),
    ("book online", "Generic"),
    ("schedule online", "Generic"),
    ("schedule service", "Generic"),
    ("book service", "Generic"),
)

_MEMBERSHIP_SIGNALS = (
    "maintenance plan", "maintenance agreement", "service plan", "service agreement",
    "vip membership", "vip club", "vip plan", "protection plan", "annual plan",
    "priority service", "club membership", "comfort club", "peace of mind plan",
)

_EMPTY_RESULT = {
    "website_has_hiring": 0, "website_has_financing": 0, "website_has_membership": 0,
    "website_has_booking": 0, "booking_platform": "", "website_quality": "none",
    "pct_residential": 0, "pct_commercial": 0, "pct_emergency": 0, "pct_industrial": 0,
}


def _is_placeholder(url: str) -> bool:
    netloc = urlparse(url).netloc.lower()
    return any(d in netloc for d in _PLACEHOLDER_DOMAINS)


# Owner-name extraction. YP SERP cards carry no owner name, which caps every
# YP lead's reachability and (previously) excluded them from the call sheet.
# A contractor homepage very often names the owner ("Owner, Mike Reyes",
# "Founded by the Reyes family", schema.org founder). Best-effort: a hit
# meaningfully lifts reachability; a miss costs nothing.
# Name groups stay case-sensitive (real names are Capitalized); the trigger
# keywords are scoped-case-insensitive with (?i:...) so "Owner,", "Founded By",
# and "Meet" all match without IGNORECASE leaking onto the name groups.
_NAME = r"([A-Z][a-z]{1,15})\s+([A-Z][a-z]{1,20})"
_OWNER_PATTERNS = [
    re.compile(p) for p in (
        rf"(?i:owner|founder|president|proprietor)[,:]?\s+(?:is\s+)?{_NAME}",
        rf"{_NAME},?\s+(?i:the\s+)?(?i:owner|founder|president|proprietor)",
        rf"(?i:founded|started|established|owned)\s+(?i:by)\s+{_NAME}",
        rf"(?i:meet|hi,?\s*i['’]?m|my name is)\s+{_NAME}",
    )
]
_NAME_STOPWORDS = {
    "Our", "The", "We", "Your", "About", "Contact", "Home", "Service", "Services",
    "Plumbing", "Heating", "Cooling", "Air", "Family", "Owned", "Operated", "Quality",
    "Emergency", "Water", "Drain", "Sewer", "Repair", "Company", "Team", "Local",
    # short function words that the prose patterns can otherwise grab as a
    # "name" ("Me At", "By Us") — a real first+last name won't be one of these
    "Me", "At", "Hi", "Us", "My", "By", "An", "Of", "In", "On", "To", "Is", "It",
    "As", "Or", "If", "So", "Up", "No", "Do", "Be", "He", "Am", "A", "I",
    "Call", "Get", "Now", "New", "Best", "Free", "Top", "All", "Welcome",
}


def _extract_owner(soup: BeautifulSoup, page_text: str) -> Tuple[str, str]:
    # 1) schema.org founder/owner — highest confidence
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict):
                continue
            for key in ("founder", "owner"):
                val = node.get(key)
                name = ""
                if isinstance(val, dict):
                    name = val.get("name", "")
                elif isinstance(val, str):
                    name = val
                parts = name.split()
                if len(parts) >= 2 and parts[0] not in _NAME_STOPWORDS:
                    return parts[0], parts[-1]

    # 2) prose patterns over the first ~6k chars (About/hero copy lives early)
    head = page_text[:6000]
    for pat in _OWNER_PATTERNS:
        m = pat.search(head)
        if m:
            first, last = m.group(1), m.group(2)
            if first not in _NAME_STOPWORDS and last not in _NAME_STOPWORDS:
                return first, last
    return "", ""


async def analyze_website(url: Optional[str], session: aiohttp.ClientSession) -> dict:
    """
    Fetches `url` and returns a dict of intelligence signals. Returns an
    all-zero / quality="none" dict for empty/placeholder/unreachable URLs
    — never raises, since this runs over thousands of arbitrary contractor
    websites with wildly inconsistent uptime/TLS/markup.
    """
    if not url or _is_placeholder(url):
        return dict(_EMPTY_RESULT)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    # sock_connect caps the DNS+TCP handshake tightly so a dead/black-holed
    # domain fails in ~5s instead of stalling on the OS DNS timeout; total
    # caps the whole fetch. Without sock_connect, total alone cancels the
    # coroutine but the getaddrinfo executor thread keeps running.
    timeout = aiohttp.ClientTimeout(total=9, sock_connect=5, sock_read=6)
    try:
        async with session.get(url, timeout=timeout, ssl=False, headers=headers) as resp:
            if resp.status != 200:
                return dict(_EMPTY_RESULT)
            html = await resp.text(errors="ignore")
    except Exception:
        return dict(_EMPTY_RESULT)

    if not html:
        return dict(_EMPTY_RESULT)

    text_lower = html.lower()
    soup = BeautifulSoup(html, "lxml")
    page_text_cased = soup.get_text(" ", strip=True)
    page_text = page_text_cased.lower()

    has_hiring = 1 if any(sig in page_text for sig in _HIRING_SIGNALS) else 0
    has_financing = 1 if any(sig in page_text for sig in _FINANCING_SIGNALS) else 0
    has_membership = 1 if any(sig in page_text for sig in _MEMBERSHIP_SIGNALS) else 0

    booking_platform = ""
    for sig, platform_name in _BOOKING_PLATFORM_SIGNALS:
        if sig in page_text:
            booking_platform = platform_name
            break
    has_booking = 1 if booking_platform else 0

    size_bytes = len(html.encode("utf-8", errors="ignore"))
    nav_links = len(soup.select("nav a, header a"))
    has_contact_info = bool(soup.select_one('a[href^="tel:"], a[href^="mailto:"]'))

    if size_bytes < 5_000:
        website_quality = "basic"
    elif size_bytes >= 50_000 and (nav_links > 5 or has_booking or has_financing):
        website_quality = "pro"
    elif size_bytes >= 5_000 and has_contact_info:
        website_quality = "mid"
    else:
        website_quality = "basic"

    classification = classify_company({"company_name": "", "website": url}, page_text=page_text)

    result = {
        "website_has_hiring": has_hiring,
        "website_has_financing": has_financing,
        "website_has_membership": has_membership,
        "website_has_booking": has_booking,
        "booking_platform": booking_platform,
        "website_quality": website_quality,
        **classification,
    }

    owner_first, owner_last = _extract_owner(soup, page_text_cased)
    if owner_first and owner_last:
        result["owner_first"] = owner_first
        result["owner_last"] = owner_last
        result["designation"] = "Owner"
    return result
