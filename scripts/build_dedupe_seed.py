# -*- coding: utf-8 -*-
"""Emit a privacy-safe dedupe seed from the local leads.db.

The cloud scraper needs to know which of the 32,952 corpus leads it has
already got, but it does not need to know WHO they are. Truncated SHA-256 of
the normalised phone and of the company key answers "have I seen this?"
exactly, and carries no phone number, name or address off this machine.

16 hex chars = 64 bits. At ~10^5 keys the collision probability is on the
order of 10^-10 -- a false "already have it" would cost one lead, once.

Run from the repo root:  python -m scripts.build_dedupe_seed  <path/to/leads.db>
"""
import gzip
import hashlib
import os
import re
import sqlite3
import sys

OUT = os.path.join("data", "dedupe_seed.txt.gz")


def h(prefix, value):
    return prefix + ":" + hashlib.sha256(value.encode()).hexdigest()[:16]


def main(db_path):
    conn = sqlite3.connect(db_path)
    keys = set()
    rows = conn.execute(
        "SELECT phone_normalized, company_key, phone_biz FROM leads"
    )
    for phone_norm, company_key, phone_biz in rows:
        digits = re.sub(r"\D", "", str(phone_norm or phone_biz or ""))[-10:]
        if len(digits) == 10:
            keys.add(h("p", digits))
        if company_key:
            keys.add(h("c", str(company_key).strip().lower()))

    os.makedirs("data", exist_ok=True)
    with gzip.open(OUT, "wt") as f:
        f.write("\n".join(sorted(keys)))
    print(f"{len(keys)} hashes -> {OUT} ({os.path.getsize(OUT):,} bytes)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "leads.db"))
