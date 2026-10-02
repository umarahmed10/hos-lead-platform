# -*- coding: utf-8 -*-
"""Locate the existing lead corpus on this machine and export it for merging.

WHY
The 32,952-lead corpus is not in this repo -- build_dedupe_seed.py takes the
DB path as an argument, so it was passed in from elsewhere. On a machine with
several v2 copies in Downloads, "which leads.db is the real one" is a row
count, not a guess.

    python -m scripts.find_corpus                     # list candidates + counts
    python -m scripts.find_corpus --export "<path>"   # dump that one to CSV

Export lands in data/out/corpus_existing.csv (a tracked folder, unlike
data/leads.db which is gitignored), so it can be committed and pushed.
Handles both leads.db (sqlite) and leads.json (v2 format).
"""
import argparse
import csv
import json
import os
import sqlite3
import sys

OUT = os.path.join("data", "out", "corpus_existing.csv")
NAMES = ("leads.db", "leads.json")


def candidates(roots):
    seen = []
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
            dirnames[:] = [d for d in dirnames
                           if d not in (".git", "__pycache__", "node_modules")]
            for fn in filenames:
                if fn in NAMES:
                    seen.append(os.path.join(dirpath, fn))
    return seen


def describe(path):
    """-> (rows, note). rows is None when the file cannot be read."""
    try:
        if path.endswith(".db"):
            con = sqlite3.connect("file:%s?mode=ro" % path.replace("?", ""), uri=True)
            try:
                tables = [r[0] for r in con.execute(
                    "select name from sqlite_master where type='table'")]
                if "leads" not in tables:
                    return None, "no leads table (tables: %s)" % ",".join(tables[:4])
                n = con.execute("select count(*) from leads").fetchone()[0]
                cols = [d[1] for d in con.execute("pragma table_info(leads)")]
                has_url = any(c in cols for c in ("bbb_url", "url"))
                owners = 0
                if "owner_first" in cols:
                    owners = con.execute(
                        "select count(*) from leads where owner_first is not null "
                        "and trim(owner_first)<>''").fetchone()[0]
                return n, "bbb_url=%s  with_owner=%d" % ("yes" if has_url else "NO", owners)
            finally:
                con.close()
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        rows = data if isinstance(data, list) else data.get("leads", [])
        keys = set(rows[0].keys()) if rows else set()
        return len(rows), "json  bbb_url=%s" % ("yes" if keys & {"bbb_url", "url"} else "NO")
    except Exception as e:
        return None, "unreadable: %s" % str(e)[:60]


def export(path):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if path.endswith(".db"):
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        cur = con.execute("select * from leads")
        cols = [d[0] for d in cur.description]
        with open(OUT, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            n = 0
            for row in cur:
                w.writerow(row)
                n += 1
        con.close()
    else:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        rows = data if isinstance(data, list) else data.get("leads", [])
        cols = sorted({k for r in rows for k in r})
        with open(OUT, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow(r)
            n = len(rows)
    print("wrote %s  (%d rows, %d cols)" % (OUT, n, len(cols)))
    print("\nnow:  git add %s && git commit -m \"data: existing corpus\" && git push"
          % OUT.replace("\\", "/"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", metavar="PATH", help="dump this corpus to CSV")
    ap.add_argument("--roots", nargs="*", default=None,
                    help="where to search (default: user profile)")
    args = ap.parse_args()

    if args.export:
        if not os.path.exists(args.export):
            print("no such file: %s" % args.export)
            return 1
        export(args.export)
        return 0

    roots = args.roots or [os.path.expanduser("~")]
    found = candidates(roots)
    if not found:
        print("no leads.db / leads.json found under: %s" % ", ".join(roots))
        print("The corpus may live in Google Sheets instead.")
        return 1
    print("%-7s %-9s %s" % ("ROWS", "MB", "PATH / NOTE"))
    rows = []
    for p in found:
        n, note = describe(p)
        rows.append((n or -1, p, note, os.path.getsize(p) / 1024.0 / 1024.0))
    for n, p, note, mb in sorted(rows, reverse=True):
        print("%-7s %-9.1f %s" % (n if n >= 0 else "?", mb, p))
        print("%-17s   %s" % ("", note))
    best = max(rows)
    if best[0] > 0:
        print("\nlargest: %s" % best[1])
        print("export it with:\n  python -m scripts.find_corpus --export \"%s\"" % best[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
