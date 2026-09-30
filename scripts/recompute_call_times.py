"""
Recompute call_at_ist on every lead from its area code (Phase 6, 2026-06-28).

The NPA->IST window base hour moved 7am -> 8am local (see
generate_npa_timezone.py BASE_LOCAL_HOUR). data/npa_timezone.json has been
regenerated; this backfills the new window onto existing leads. The window
function is core.npa_timezone.get_call_window(phone_normalized).

Plain sqlite3 (the process-wide aiosqlite connection hangs as a standalone
2nd connection here). Run while the server is NOT running.

    python -m scripts.recompute_call_times
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core.npa_timezone import get_call_window


def main() -> None:
    conn = sqlite3.connect(config.DB_PATH)
    rows = conn.execute(
        "SELECT id, phone_normalized FROM leads "
        "WHERE phone_normalized IS NOT NULL AND phone_normalized != ''"
    ).fetchall()
    print(f"Recomputing call_at_ist on {len(rows):,} leads with a phone…", flush=True)

    updates = []
    for lead_id, phone in rows:
        window = get_call_window(phone)
        if window:
            updates.append((window, lead_id))

    conn.executemany("UPDATE leads SET call_at_ist = ? WHERE id = ?", updates)
    conn.commit()

    print(f"Updated call_at_ist on {len(updates):,} leads to 8am local.", flush=True)
    print("\nCall time distribution (top 8):", flush=True)
    for win, n in conn.execute(
        "SELECT call_at_ist, COUNT(*) FROM leads "
        "WHERE call_at_ist IS NOT NULL AND call_at_ist != '' "
        "GROUP BY call_at_ist ORDER BY 2 DESC LIMIT 8"
    ):
        print(f"  {win}: {n:,}", flush=True)
    conn.close()


if __name__ == "__main__":
    main()
