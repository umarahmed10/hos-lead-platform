"""
Phase 1d regression test for the BBB ZIP extractor.

The old extractor returned the first 5-digit run in any text node, which for
addresses like "12920 Walsingham Rd Ste B" returned the *street number*
(12920) instead of the real ZIP (33774). These cases anchor the ZIP on the
2-letter state abbreviation so the street number can never win.

    python -m scripts.test_zip_extraction
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bs4 import BeautifulSoup

from agents.bbb import extract_zip

# (html, expected_zip, label)
CASES = [
    (
        # The Slaughter Plumbing case: street starts with 12920, real ZIP 33774.
        '<div><span>12920 Walsingham Rd Ste B</span><span>Largo, FL 33774-3535</span></div>',
        "33774-3535",
        "Slaughter Plumbing — street number 12920 must not win",
    ),
    (
        # JSON-LD postalCode should be preferred when present.
        '<script type="application/ld+json">'
        '{"address":{"streetAddress":"12920 Walsingham Rd","addressLocality":"Largo",'
        '"addressRegion":"FL","postalCode":"33774"}}</script>'
        '<span>12920 Walsingham Rd</span>',
        "33774",
        "JSON-LD postalCode preferred",
    ),
    (
        # City/state/zip on one line, high street number.
        '<span>98765 Industrial Blvd, Houston, TX 77002</span>',
        "77002",
        "Houston — 5-digit ZIP after state",
    ),
    (
        # Multiple address blocks (page chrome first, business last) — last wins.
        '<span>Mailing PO Box, Tampa, FL 33601</span>'
        '<span>4501 W Kennedy Blvd, Tampa, FL 33609-2447</span>',
        "33609-2447",
        "Business address (last) wins over chrome",
    ),
]


def main() -> int:
    failures = 0
    for html, expected, label in CASES:
        soup = BeautifulSoup(html, "lxml")
        got = extract_zip(soup)
        ok = got == expected
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: got={got!r} expected={expected!r}")
        if not ok:
            failures += 1
    print(f"\n{len(CASES) - failures}/{len(CASES)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
