"""
Offline BBB parser coverage test (Phase 1e).

Loads every saved fixture under fixtures/bbb/**, runs the live extractor
against it, and prints a per-fixture coverage matrix plus a summary. No
network — re-tests run instantly against the captured HTML.

    python -m scripts.test_bbb_parser
"""

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bs4 import BeautifulSoup

from agents.bbb import (
    extract_company_from_url,
    extract_principal_contact_and_designation,
    extract_phone,
    extract_website,
    extract_city_state,
    extract_street_address,
    extract_zip,
    extract_bbb_details,
)

FIELDS = [
    "company_name", "owner_first", "owner_last", "designation",
    "phone_biz", "website", "city", "state", "zip", "address",
    "bbb_accredited", "bbb_rating", "years_in_business",
    "business_started_year", "license_number", "license_issuer",
    "secondary_phone", "fax_phone", "alternate_names", "business_categories",
]


def parse_fixture(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    company = extract_company_from_url(url) or ""
    first, last, desig = extract_principal_contact_and_designation(soup)
    city, state = extract_city_state(soup)
    rec = {
        "company_name": company,
        "owner_first": first or "",
        "owner_last": last or "",
        "designation": desig or "",
        "phone_biz": extract_phone(soup) or "",
        "website": extract_website(soup) or "",
        "city": city or "",
        "state": state or "",
        "zip": extract_zip(soup),
        "address": extract_street_address(soup) or "",
    }
    rec.update(extract_bbb_details(soup))
    return rec


def _populated(v) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return v.strip() not in ("", "[]")
    if isinstance(v, int):
        return True  # 0/1 flags count as populated once extracted
    return bool(v)


def main() -> int:
    fixtures = sorted(glob.glob("fixtures/bbb/**/*.html", recursive=True))
    if not fixtures:
        print("No fixtures found under fixtures/bbb/. Run a scrape first.")
        return 1

    # header
    short = [f[:4] for f in FIELDS]
    print("Fixture".ljust(40), " ".join(s.ljust(4) for s in short))

    total_cells = 0
    filled_cells = 0
    per_field = {f: 0 for f in FIELDS}
    for path in fixtures:
        url_path = path[:-5] + ".url"
        url = open(url_path).read().strip() if os.path.exists(url_path) else path
        rec = parse_fixture(open(path, encoding="utf-8").read(), url)
        marks = []
        for f in FIELDS:
            ok = _populated(rec.get(f))
            marks.append(("Y" if ok else ".").ljust(4))
            total_cells += 1
            if ok:
                filled_cells += 1
                per_field[f] += 1
        name = os.path.basename(path)[:38]
        print(name.ljust(40), " ".join(marks))

    n = len(fixtures)
    print()
    print(f"{filled_cells}/{total_cells} field-cells populated across {n} fixtures")
    print("\nPer-field population:")
    for f in FIELDS:
        print(f"  {f:24} {per_field[f]}/{n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
