"""
Freshness/refresh scheduler — tracks last_verified per lead, decays
freshness_score over time, and selects stale leads for re-verification.
Pure DB logic, no network calls; the actual re-scrape/re-enrich happens
via enrichment/runner.py, called externally with the IDs this returns.
"""

from datetime import datetime, timedelta, timezone

from core import database

STALE_DAYS = 30
DECAY_PER_RUN = 3
NEEDS_REFRESH_THRESHOLD = 40


class RefreshScheduler:
    async def get_stale_leads(self, limit: int = 500) -> list[dict]:
        """Leads where needs_refresh=1 OR last_verified is older than 30 days
        (or never verified)."""
        conn = await database.get_conn()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).isoformat()
        cur = await conn.execute(
            "SELECT * FROM leads WHERE needs_refresh = 1 "
            "OR last_verified IS NULL OR last_verified < ? "
            "ORDER BY reachability_score DESC LIMIT ?",
            (cutoff, limit),
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async def mark_refreshed(self, lead_id: str) -> None:
        await database.update_lead(lead_id, {
            "last_verified": database.now_iso(),
            "freshness_score": 100,
            "needs_refresh": 0,
        })

    async def decay_freshness(self) -> dict:
        """Decrements freshness_score by DECAY_PER_RUN for every lead
        (100 -> 0 over ~33 runs at 3/run), flips needs_refresh=1 once a
        lead's score drops below NEEDS_REFRESH_THRESHOLD. Intended to run
        once every 24 hours via a background task."""
        conn = await database.get_conn()
        await conn.execute(
            "UPDATE leads SET freshness_score = MAX(0, freshness_score - ?), "
            "updated_at = ?",
            (DECAY_PER_RUN, database.now_iso()),
        )
        await conn.execute(
            "UPDATE leads SET needs_refresh = 1 WHERE freshness_score < ? AND needs_refresh = 0",
            (NEEDS_REFRESH_THRESHOLD,),
        )
        await conn.commit()

        cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE needs_refresh = 1")
        row = await cur.fetchone()
        return {"flagged_for_refresh": row[0] if row else 0}

    async def schedule_weekly_refresh(self, top_n: int = 10000) -> dict:
        """Marks the top N leads by reachability_score for refresh,
        regardless of current freshness_score — used for the weekly
        proactive-refresh sweep on the highest-value leads."""
        conn = await database.get_conn()
        await conn.execute(
            "UPDATE leads SET needs_refresh = 1 WHERE id IN ("
            "  SELECT id FROM leads ORDER BY reachability_score DESC LIMIT ?"
            ")",
            (top_n,),
        )
        await conn.commit()
        cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE needs_refresh = 1")
        row = await cur.fetchone()
        return {"flagged_for_refresh": row[0] if row else 0}
