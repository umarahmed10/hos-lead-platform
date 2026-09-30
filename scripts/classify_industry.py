"""
Phase 4 — industry classification of every lead by company_name.

Adds two dimensions (persisted by scripts/migrate_phase4.py):

    industry_class    'plumbing_pure' | 'plumbing_hybrid' | 'reject'
    residential_lean  'residential' | 'commercial' | 'unknown'

This module is import-safe: `classify_company(name)` is a pure function used
both by the migration backfill and by scripts/export_plumbing_only.py so the
two never drift.

Rules (all regex case-insensitive) — see the prompt / CLAUDE.md Phase 4:

  industry_class
    reject          — company_name has NO plumbing keyword
    plumbing_hybrid — has plumbing keyword AND a second trade
                      (HVAC / electric / gas / heating / remodel-construction)
    plumbing_pure   — has plumbing keyword and NO second trade

  Because both plumbing_pure and plumbing_hybrid require a plumbing keyword,
  every remodel / HVAC / electric / septic / mechanical / generic-contractor
  name with no plumbing word collapses to 'reject' automatically. The
  "UNLESS 'plumb' also appears" exceptions in the spec are exactly what turns
  those into 'plumbing_hybrid' instead.

  residential_lean
    commercial  — commercial/industrial/corp/properties/facility wording
    residential — residential/home/family/house/homeowner wording
    unknown     — neither (treated as residential-eligible at export time)
    (commercial is checked first so "Commercial Plumbing Inc" is never
     mislabeled residential.)
"""

import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

# --- trade keyword regexes -------------------------------------------------
PLUMB_RE = re.compile(r"\b(plumb(ing|er|ers)?|drain|sewer|rooter)\b", re.I)

HVAC_RE = re.compile(
    r"\b(hvac|air[\s\-]?cond|a/c|ac\s+repair|cooling|climate|comfort|refriger|furnace)\b",
    re.I,
)
REMODEL_RE = re.compile(
    r"\b(remodel|remodeling|renovation|construction|contractor|contracting|"
    r"handyman|handypros|builders|building)\b",
    re.I,
)
ELECTRIC_RE = re.compile(r"\b(electric(al|ian)?)\b", re.I)
GAS_RE = re.compile(r"\bgas\b", re.I)
# "Plumbing & Heating" is the canonical multi-trade shop; the bare HVAC regex
# above does not include heating/heat, so add it as a hybrid trigger.
HEAT_RE = re.compile(r"\b(heating|heat)\b", re.I)

# A second trade beyond plumbing => hybrid (and disqualifies "pure").
SECOND_TRADE_RES = (HVAC_RE, ELECTRIC_RE, GAS_RE, HEAT_RE, REMODEL_RE)

# --- residential vs commercial --------------------------------------------
RESIDENTIAL_RE = re.compile(r"\b(residential|home|family|house|homeowner)\b", re.I)
COMMERCIAL_RE = re.compile(
    r"\b(commercial|industrial|corporate|corp\.?|industries|properties|"
    r"facility|facilities)\b",
    re.I,
)


def _plumbing_is_first(name: str) -> bool:
    """Returns True if a plumbing keyword appears before any other trade
    keyword in the company name. Used to demote HVAC-first shops that merely
    tack "plumbing" onto the end of their name (e.g. "Tongs Air Conditioning
    Heating Plumbing")."""
    n = name or ""
    plumb_match = PLUMB_RE.search(n)
    if not plumb_match:
        return False
    plumb_pos = plumb_match.start()
    for rx in SECOND_TRADE_RES:  # hvac, electric, gas, heat, remodel
        m = rx.search(n)
        if m and m.start() < plumb_pos:
            return False
    return True


def classify_company(name: str):
    """Return (industry_class, residential_lean, plumbing_primacy).

    plumbing_primacy is 1 when a plumbing keyword is the FIRST trade word in
    the name, else 0. HVAC-first hybrids (plumbing_primacy == 0) are demoted
    from 'plumbing_hybrid' to 'reject'.
    """
    n = name or ""
    primacy = 1 if _plumbing_is_first(n) else 0

    if not PLUMB_RE.search(n):
        industry = "reject"
    elif any(rx.search(n) for rx in SECOND_TRADE_RES):
        # hybrid candidate — keep only if plumbing leads the name
        industry = "plumbing_hybrid" if primacy else "reject"
    else:
        industry = "plumbing_pure"

    if COMMERCIAL_RE.search(n):
        lean = "commercial"
    elif RESIDENTIAL_RE.search(n):
        lean = "residential"
    else:
        lean = "unknown"

    return industry, lean, primacy


def backfill(db_path: str = None) -> dict:
    """Classify every row and write industry_class / residential_lean.

    Returns a distribution dict for reporting.
    """
    db_path = db_path or config.DB_PATH
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    has_primacy = "plumbing_primacy" in {
        r[1] for r in conn.execute("PRAGMA table_info(leads)")
    }
    rows = conn.execute("SELECT id, company_name FROM leads").fetchall()

    updates = []
    ind_dist = {"plumbing_pure": 0, "plumbing_hybrid": 0, "reject": 0}
    lean_dist = {"residential": 0, "commercial": 0, "unknown": 0}
    demoted = []  # HVAC-first names that were reject-by-demotion
    for r in rows:
        industry, lean, primacy = classify_company(r["company_name"])
        ind_dist[industry] += 1
        lean_dist[lean] += 1
        # A "demoted" row = has plumb + a second trade but primacy failed.
        if industry == "reject" and PLUMB_RE.search(r["company_name"] or "") \
                and any(rx.search(r["company_name"] or "") for rx in SECOND_TRADE_RES):
            demoted.append(r["id"])
        if has_primacy:
            updates.append((industry, lean, primacy, r["id"]))
        else:
            updates.append((industry, lean, r["id"]))

    if has_primacy:
        conn.executemany(
            "UPDATE leads SET industry_class=?, residential_lean=?, "
            "plumbing_primacy=? WHERE id=?",
            updates,
        )
    else:
        conn.executemany(
            "UPDATE leads SET industry_class=?, residential_lean=? WHERE id=?",
            updates,
        )
    conn.commit()
    conn.close()

    return {
        "scanned": len(rows),
        "industry": ind_dist,
        "residential_lean": lean_dist,
        "demoted_ids": demoted,
    }


def main() -> int:
    stats = backfill()
    print(f"Scanned: {stats['scanned']} leads")
    print("industry_class distribution:")
    for k in ("plumbing_pure", "plumbing_hybrid", "reject"):
        print(f"  {k:16s} {stats['industry'][k]}")
    print("residential_lean distribution:")
    for k in ("residential", "commercial", "unknown"):
        print(f"  {k:12s} {stats['residential_lean'][k]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
