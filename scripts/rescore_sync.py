"""
Synchronous one-time re-score backfill (plain sqlite3 — no aiosqlite, which
hangs as a standalone second connection in this environment). Recomputes
reachability/signal/tier for every lead with the *current* pure-Python
scorers. Run only while the server is NOT running.

    python -m scripts.rescore_sync
"""

import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from scoring.reachability import score_reachability
from scoring.signal import score_signal
from scoring.classifier import classify_company
from scoring.franchise_blocklist import is_franchise
from scoring.runner import _determine_tier


def main() -> None:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM leads").fetchall()
    print(f"Re-scoring {len(rows):,} leads…", flush=True)

    tier_counts: dict[str, int] = {}
    updates = []
    for row in rows:
        lead = dict(row)
        reachability, r_bd = score_reachability(lead)
        signal, s_bd = score_signal(lead)
        classification = classify_company(lead)
        franchise = is_franchise(lead.get("company_name") or "")
        tier = _determine_tier(reachability, signal, franchise)
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        updates.append((
            reachability, signal, tier,
            json.dumps({"reachability": r_bd, "signal": s_bd}),
            classification.get("pct_residential", 0),
            classification.get("pct_commercial", 0),
            classification.get("pct_emergency", 0),
            classification.get("pct_industrial", 0),
            lead["id"],
        ))

    conn.executemany(
        "UPDATE leads SET reachability_score=?, signal_score=?, tier=?, score_breakdown=?, "
        "pct_residential=?, pct_commercial=?, pct_emergency=?, pct_industrial=? WHERE id=?",
        updates,
    )
    conn.commit()

    print("\n=== New tier distribution ===", flush=True)
    for t in ("A", "B", "C", "skip", "unscored"):
        if t in tier_counts:
            print(f"  {t:8} {tier_counts[t]:,}", flush=True)

    # ── Top 20 by reachability (full record dump for ICP sanity-check) ──
    print("\n=== Top 20 leads by reachability_score ===", flush=True)
    top = conn.execute(
        "SELECT company_name, owner_first, owner_last, phone_biz, bbb_accredited, "
        "license_number, years_in_business, reachability_score, signal_score, tier, "
        "primary_source FROM leads ORDER BY reachability_score DESC, signal_score DESC LIMIT 20"
    ).fetchall()
    for r in top:
        owner = f"{r['owner_first']} {r['owner_last']}".strip() or "—"
        print(
            f"  R{r['reachability_score']:>3} S{r['signal_score']:>3} {r['tier']:<4} "
            f"| {(r['company_name'] or '')[:32]:32} | {owner[:22]:22} "
            f"| {(r['phone_biz'] or '—'):16} | bbb_acc={r['bbb_accredited'] or 0} "
            f"| lic={(r['license_number'] or '—'):12} | yrs={r['years_in_business'] or '—'} "
            f"| {r['primary_source']}",
            flush=True,
        )

    # ── By-source tier breakdown ──
    print("\n=== Tier by source ===", flush=True)
    print(f"  {'source':24} {'A':>6} {'B':>6} {'C':>6} {'skip':>7} {'total':>7}", flush=True)
    src_rows = conn.execute(
        "SELECT primary_source, tier, COUNT(*) FROM leads GROUP BY primary_source, tier"
    ).fetchall()
    by_src: dict[str, dict] = {}
    for src, tier, cnt in src_rows:
        by_src.setdefault(src or "(none)", {}).update({tier: cnt})
    for src in sorted(by_src):
        d = by_src[src]
        total = sum(d.values())
        print(
            f"  {src:24} {d.get('A', 0):>6} {d.get('B', 0):>6} {d.get('C', 0):>6} "
            f"{d.get('skip', 0):>7} {total:>7}",
            flush=True,
        )

    conn.close()


if __name__ == "__main__":
    main()
