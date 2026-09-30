"""
Batch rescore every lead in the DB against the current franchise blocklist
and scoring thresholds. Run after editing scoring/franchise_blocklist.py
or config.py threshold values.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.database import get_conn, now_iso
from scoring.runner import score_lead


async def rescore_all():
    conn = await get_conn()

    print("Resetting all scores...")
    await conn.execute(
        """
        UPDATE leads SET
            tier = 'unscored',
            reachability_score = 0,
            signal_score = 0,
            score_breakdown = NULL,
            updated_at = ?
        """,
        (now_iso(),),
    )
    await conn.commit()
    print("Reset complete.")

    cur = await conn.execute("SELECT * FROM leads ORDER BY id")
    rows = await cur.fetchall()
    cols = [d[0] for d in cur.description]
    leads = [dict(zip(cols, r)) for r in rows]
    total = len(leads)
    print(f"Scoring {total:,} leads...")

    done = 0
    tier_counts: dict[str, int] = {}

    for lead in leads:
        try:
            result = await score_lead(lead["id"], lead)
            tier = result.get("tier", "unknown")
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
        except Exception:
            tier_counts["error"] = tier_counts.get("error", 0) + 1

        done += 1
        if done % 500 == 0:
            print(f"  {done:,}/{total:,} scored — current distribution: {tier_counts}")

    print("\n=== FINAL TIER DISTRIBUTION ===")
    for tier, count in sorted(tier_counts.items(), key=lambda x: x[1], reverse=True):
        print(f"  {tier}: {count:,} ({count/total*100:.1f}%)")

    return tier_counts


if __name__ == "__main__":
    asyncio.run(rescore_all())
