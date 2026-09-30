# -*- coding: utf-8 -*-
"""Derive the next sweep's city list from where BBB results actually landed.

The hand-built TARGET_CITIES list is 500 markets and is now 99% swept
(5,940 of 500x12 targets in data/bbb_targets_done.txt). Re-running it returns
almost nothing new, so volume has to come from new cities.

Rather than guess, take the cities BBB itself surfaced. A BBB search for
"Atlanta, GA" returns profiles from the whole metro, so the corpus already
contains 7,718 distinct (city, state) pairs -- 7,433 of which were never
searched directly. Those are not guesses: every one is a market BBB is proven
to hold flooring businesses in, and searching it directly returns the results
that were cut off by the spillover search's page limit.

Ranking by observed lead count puts real markets first. The hand list missed
Phoenix, Denver, Miami, Portland, Omaha, St. Louis, Oklahoma City and Memphis
outright -- those are the top of this output.

Run from the repo root:  python -m scripts.build_expanded_targets <leads.db> [min_observed]
"""
import collections
import os
import re
import sqlite3
import sys

OUT = os.path.join("data", "target_cities_expanded.txt")
DEFAULT_MIN_OBSERVED = 5


def norm(city, state):
    return re.sub(r"\s+", " ", str(city).strip()).title(), str(state).strip().upper()


def main(db_path, min_observed):
    import config

    searched = {norm(c, s) for c, s in config.TARGET_CITIES}

    conn = sqlite3.connect(db_path)
    seen = collections.Counter()
    for city, state in conn.execute(
        "SELECT city, state FROM leads WHERE city IS NOT NULL AND state IS NOT NULL"
    ):
        if not str(city).strip() or len(str(state).strip()) != 2:
            continue
        seen[norm(city, state)] += 1

    fresh = [(k, n) for k, n in seen.items()
             if k not in searched and n >= min_observed]
    fresh.sort(key=lambda t: (-t[1], t[0]))

    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# city|state|leads_already_seen_from_spillover\n")
        f.write(f"# generated from {len(seen)} observed markets; "
                f"threshold >= {min_observed}\n")
        for (city, state), n in fresh:
            f.write(f"{city}|{state}|{n}\n")

    by_state = collections.Counter(s for (_, s), _ in fresh)
    print(f"observed markets      {len(seen):>6}")
    print(f"already searched      {len(searched):>6}")
    print(f"new targets (>={min_observed})    {len(fresh):>6}  -> {OUT}")
    print(f"states covered        {len(by_state):>6}")
    print("top 15:", ", ".join(f"{c}, {s} ({n})" for (c, s), n in fresh[:15]))


if __name__ == "__main__":
    db = sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "leads.db")
    mn = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_MIN_OBSERVED
    main(db, mn)
