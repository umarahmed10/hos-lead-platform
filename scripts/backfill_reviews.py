"""
Tier-A Google Places review/rating backfill (2026-06-29).

Enrichment ONLY — no scraping, no new sources, no scoring changes. Fills
review_count_best / google_rating / review_count_google for Tier-A leads we
already have, using the existing enrichment.google_places.get_google_reviews()
and its Phase-8 daily quota guard untouched.

Priority order inside Tier A: phone_type='cell' first (what Yashas dials in
week 1), then signal_score DESC, so the highest-value leads enrich first if
the daily quota runs out partway.

Resumable: a lead is "processed" once reviews_enriched_at is set. Re-running
picks up only the unprocessed remainder. Quota-exhaustion stops cleanly
WITHOUT marking the in-flight lead, so it's retried tomorrow.

    python -m scripts.backfill_reviews

Plain sqlite3 for DB (no event-loop collision); async only for the HTTP calls.
"""

import asyncio
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aiohttp

import config
from enrichment import google_places as gp
from scripts.export_final import _phone_type  # reuse the exact rule-based tag

COMMIT_EVERY = 50
PROGRESS_EVERY = 100


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Add reviews_enriched_at if missing (google_rating / review_count_* and
    review_count_best already exist in the base schema)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(leads)")}
    if "reviews_enriched_at" not in cols:
        conn.execute("ALTER TABLE leads ADD COLUMN reviews_enriched_at TEXT")
        conn.commit()
        print("added column: reviews_enriched_at")


def _load_candidates(conn: sqlite3.Connection) -> list:
    """Tier-A leads not yet processed, ordered cell-first then signal DESC.

    phone_type is rule-based (not persisted), so we tag in Python and sort
    here. ~15k lightweight rows — trivial memory, and the only way to get an
    exact cell-first order without re-implementing the toll-free/owner-substring
    rule in SQL."""
    rows = conn.execute(
        """
        SELECT id, company_name, city, state, phone_normalized,
               owner_last, is_lsa, signal_score
        FROM leads
        WHERE tier = 'A' AND reviews_enriched_at IS NULL
        """
    ).fetchall()
    cands = []
    for r in rows:
        d = dict(r)
        d["_phone_type"] = _phone_type(d)
        cands.append(d)
    # cell first (0 before 1), then highest signal first
    cands.sort(key=lambda d: (0 if d["_phone_type"] == "cell" else 1,
                              -(d.get("signal_score") or 0)))
    return cands


async def main() -> None:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    _ensure_columns(conn)

    candidates = _load_candidates(conn)
    n_cell = sum(1 for c in candidates if c["_phone_type"] == "cell")
    total = len(candidates)
    print(f"Tier-A leads needing enrichment: {total:,}  "
          f"(cell={n_cell:,} first, then {total - n_cell:,} landline/toll-free)")
    print(f"Daily quota cap: {config.GMAPS_DAILY_QUERY_LIMIT:,}")
    if not total:
        print("Nothing to do — all Tier-A leads already processed.")
        conn.close()
        return

    enriched = no_match = 0
    rev_buckets = {"0": 0, "1-14": 0, "15-50": 0, "51-150": 0, "150+": 0}
    rating_buckets = {"<3.5": 0, "3.5-4.0": 0, "4.0-4.5": 0, "4.5+": 0, "none": 0}
    samples = []
    t0 = time.time()
    pending = 0  # uncommitted UPDATEs
    stopped_on_quota = False

    async with aiohttp.ClientSession() as session:
        for i, lead in enumerate(candidates, 1):
            # Quota check BEFORE the call so we never mark an in-flight lead.
            before = gp._read_quota()["count"]
            if before >= config.GMAPS_DAILY_QUERY_LIMIT:
                print(f"quota exhausted at {before} calls, stopping "
                      f"(processed {i - 1:,} this run).")
                stopped_on_quota = True
                break

            result = await gp.get_google_reviews(
                lead.get("company_name") or "",
                lead.get("city") or "",
                lead.get("state") or "",
                lead.get("phone_normalized") or "",
                session=session,
            )
            after = gp._read_quota()["count"]

            if after == before:
                # No increment → the guard short-circuited mid-loop. Leave this
                # lead unmarked so tomorrow's run retries it.
                print(f"quota exhausted at {after} calls, stopping "
                      f"(processed {i - 1:,} this run).")
                stopped_on_quota = True
                break

            if result is not None:
                rc = int(result.get("review_count") or 0)
                rating = result.get("rating")
                conn.execute(
                    """
                    UPDATE leads SET
                      review_count_best = ?,
                      google_rating = ?,
                      review_count_google = ?,
                      reviews_enriched_at = datetime('now')
                    WHERE id = ?
                    """,
                    (rc, rating, rc, lead["id"]),
                )
                enriched += 1
                # tally
                if rc == 0:
                    rev_buckets["0"] += 1
                elif rc <= 14:
                    rev_buckets["1-14"] += 1
                elif rc <= 50:
                    rev_buckets["15-50"] += 1
                elif rc <= 150:
                    rev_buckets["51-150"] += 1
                else:
                    rev_buckets["150+"] += 1
                if rating is None:
                    rating_buckets["none"] += 1
                elif rating < 3.5:
                    rating_buckets["<3.5"] += 1
                elif rating < 4.0:
                    rating_buckets["3.5-4.0"] += 1
                elif rating < 4.5:
                    rating_buckets["4.0-4.5"] += 1
                else:
                    rating_buckets["4.5+"] += 1
                if len(samples) < 5:
                    samples.append((lead.get("company_name"), lead.get("city"),
                                    lead.get("state"), rc, rating))
            else:
                # Call was made (counter incremented) but Places had no match.
                # Mark -1 so we don't retry this dead end every day.
                conn.execute(
                    "UPDATE leads SET review_count_best = -1, "
                    "reviews_enriched_at = datetime('now') WHERE id = ?",
                    (lead["id"],),
                )
                no_match += 1

            pending += 1
            if pending >= COMMIT_EVERY:
                conn.commit()
                pending = 0

            if i % PROGRESS_EVERY == 0:
                elapsed = time.time() - t0
                rate = i / elapsed if elapsed else 0
                remaining = total - i
                eta_min = (remaining / rate / 60) if rate else 0
                print(f"[{i:,}/{total:,}] enriched={enriched:,} "
                      f"no_match={no_match:,} quota={after:,} "
                      f"rate={rate:.1f}/s eta~{eta_min:.0f}min")

    conn.commit()
    conn.close()

    elapsed = time.time() - t0
    print("\n" + "=" * 60)
    print("BACKFILL COMPLETE" if not stopped_on_quota else "BACKFILL PAUSED (quota)")
    print("=" * 60)
    print(f"Enriched this run : {enriched:,}")
    print(f"No match (-1)     : {no_match:,}")
    print(f"Quota burned      : {gp._read_quota()['count']:,}")
    print(f"Time elapsed      : {elapsed / 60:.1f} min")
    print("\nReview-count distribution (enriched only):")
    for k in ("0", "1-14", "15-50", "51-150", "150+"):
        print(f"  {k:8} {rev_buckets[k]:,}")
    print("\nRating distribution (enriched only):")
    for k in ("<3.5", "3.5-4.0", "4.0-4.5", "4.5+", "none"):
        print(f"  {k:8} {rating_buckets[k]:,}")
    print("\nSample enriched Tier-A leads:")
    for nm, city, st, rc, rating in samples:
        print(f"  {str(nm)[:34]:34} {str(city)[:16]:16} {st}  "
              f"reviews={rc}  rating={rating}")
    if stopped_on_quota:
        remaining = total - enriched - no_match
        print(f"\n~{remaining:,} Tier-A leads still pending — re-run tomorrow "
              f"(quota resets at midnight).")


if __name__ == "__main__":
    asyncio.run(main())
