"""
Async SQLite (WAL mode) layer — schema, connection pool, CRUD.

Schema matches CLAUDE.md exactly. This module owns the single aiosqlite
connection used by the whole process (single-process, async — no
external DB, per CLAUDE.md constraints).
"""

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import aiosqlite

from config import DB_PATH, DATA_DIR, PERSIST_BATCH

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
  id TEXT PRIMARY KEY,

  company_name TEXT NOT NULL,
  owner_first TEXT,
  owner_last TEXT,
  designation TEXT,

  phone_biz TEXT,
  phone_best TEXT,
  phone_type TEXT,
  phone_source_count INT DEFAULT 0,
  phone_sources TEXT,

  address TEXT,
  city TEXT,
  state TEXT,
  zip TEXT,
  call_at_ist TEXT,

  primary_source TEXT,
  all_sources TEXT,
  bbb_url TEXT,
  yelp_url TEXT,
  google_maps_url TEXT,
  angi_url TEXT,
  thumbtack_url TEXT,
  website TEXT,

  review_count_bbb INT,
  review_count_yelp INT,
  review_count_google INT,
  google_rating REAL,
  review_count_best INT,

  license_confirmed INT DEFAULT 0,
  license_state TEXT,
  license_number TEXT,
  license_address TEXT,

  -- Phase 1: extra BBB profile fields
  bbb_accredited INTEGER DEFAULT 0,
  bbb_rating TEXT,
  years_in_business INTEGER,
  business_started_year INTEGER,
  license_issuer TEXT,
  secondary_phone TEXT,
  fax_phone TEXT,
  alternate_names TEXT,
  business_categories TEXT,

  -- Phase 2: state-license sub-fields (license expiration is an ICP signal)
  license_status TEXT,
  license_expiration_date TEXT,
  license_type TEXT,
  license_issued_date TEXT,

  website_has_hiring INT DEFAULT 0,
  website_has_financing INT DEFAULT 0,
  website_has_membership INT DEFAULT 0,
  website_has_booking INT DEFAULT 0,
  booking_platform TEXT,
  website_quality TEXT,

  pct_residential INT DEFAULT 0,
  pct_commercial INT DEFAULT 0,
  pct_emergency INT DEFAULT 0,
  pct_industrial INT DEFAULT 0,

  is_lsa INT DEFAULT 0,
  is_running_ads INT DEFAULT 0,
  on_angi INT DEFAULT 0,
  on_thumbtack INT DEFAULT 0,
  on_homeadvisor INT DEFAULT 0,

  reachability_score INT DEFAULT 0,
  signal_score INT DEFAULT 0,
  tier TEXT DEFAULT 'unscored',
  score_breakdown TEXT,

  last_verified TEXT,
  freshness_score INT DEFAULT 100,
  needs_refresh INT DEFAULT 0,

  pipeline_stage TEXT DEFAULT 'collected',

  status TEXT,
  call_date TEXT,
  callback_date TEXT,
  notes TEXT,
  attempts INT DEFAULT 0,
  funnel_stage TEXT,
  diagnose INT DEFAULT 0,
  fit TEXT,
  desire INT DEFAULT 0,
  service INT DEFAULT 0,

  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,

  phone_normalized TEXT,
  company_key TEXT
);

CREATE INDEX IF NOT EXISTS idx_state ON leads(state);
CREATE INDEX IF NOT EXISTS idx_tier ON leads(tier);
CREATE INDEX IF NOT EXISTS idx_stage ON leads(pipeline_stage);
CREATE INDEX IF NOT EXISTS idx_phone ON leads(phone_normalized);
CREATE INDEX IF NOT EXISTS idx_reach ON leads(reachability_score DESC);
CREATE INDEX IF NOT EXISTS idx_signal ON leads(signal_score DESC);
CREATE INDEX IF NOT EXISTS idx_source ON leads(primary_source);
CREATE INDEX IF NOT EXISTS idx_city ON leads(city, state);
CREATE INDEX IF NOT EXISTS idx_refresh ON leads(needs_refresh, last_verified);

CREATE TABLE IF NOT EXISTS scrape_runs (
  id TEXT PRIMARY KEY,
  started_at TEXT,
  completed_at TEXT,
  mode TEXT,
  sources_run TEXT,
  leads_collected INT,
  leads_new INT,
  errors TEXT
);

CREATE TABLE IF NOT EXISTS agent_metrics (
  ts TEXT,
  agent TEXT,
  fetched INT,
  parsed INT,
  failed INT,
  rate_errors INT,
  leads_per_sec REAL
);
"""

_conn: Optional[aiosqlite.Connection] = None

# In-memory bookkeeping so the hot write path never runs a COUNT(*) or an
# fsync per row. The single shared connection means uncommitted writes are
# still visible to reads on this same connection (WAL), so coalescing
# commits costs us nothing on read-consistency — only crash durability,
# which CLAUDE.md explicitly bounds at PERSIST_BATCH leads.
_lead_count: int = 0
_pending_writes: int = 0


async def get_conn() -> aiosqlite.Connection:
    """Returns the process-wide aiosqlite connection, opening it on first call."""
    global _conn, _lead_count
    if _conn is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        _conn = await aiosqlite.connect(DB_PATH, timeout=60)
        await _conn.execute("PRAGMA journal_mode=WAL;")
        # Without this, any concurrent writer (carrier backfill, export
        # script, sqlite3 CLI) makes inserts fail outright with "database is
        # locked" instead of waiting for the write lock. Cost a 1,222-insert
        # loss on the 2026-08-24 flooring run.
        await _conn.execute("PRAGMA busy_timeout=60000;")
        await _conn.execute("PRAGMA synchronous=NORMAL;")
        await _conn.execute("PRAGMA temp_store=MEMORY;")
        await _conn.execute("PRAGMA cache_size=-65536;")  # 64 MB page cache
        _conn.row_factory = aiosqlite.Row
        await _conn.executescript(SCHEMA)
        await _conn.commit()
        cur = await _conn.execute("SELECT COUNT(*) FROM leads")
        row = await cur.fetchone()
        _lead_count = row[0] if row else 0
    return _conn


async def _maybe_commit() -> None:
    """Coalesce fsyncs: commit once per PERSIST_BATCH writes instead of per
    write. Reads stay consistent (same connection sees uncommitted rows)."""
    global _pending_writes
    _pending_writes += 1
    if _pending_writes >= PERSIST_BATCH:
        await _conn.commit()
        _pending_writes = 0


async def flush() -> None:
    """Force a commit of any pending writes — call on pause/stop/shutdown."""
    global _pending_writes
    if _conn is not None and _pending_writes:
        await _conn.commit()
        _pending_writes = 0


async def close_conn() -> None:
    global _conn
    if _conn is not None:
        await _conn.commit()
        await _conn.close()
        _conn = None


def new_lead_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Columns actually present on the leads table. Agents attach extra
# bookkeeping keys to lead dicts (e.g. "source" as an alias of
# "primary_source", "_categories" for downstream classification) that
# the verification tests check directly on the dict — those must not be
# forwarded to SQLite, which has no such columns.
LEAD_COLUMNS = {
    "id", "company_name", "owner_first", "owner_last", "designation",
    "phone_biz", "phone_best", "phone_type", "phone_source_count", "phone_sources",
    "address", "city", "state", "zip", "call_at_ist",
    "primary_source", "all_sources", "bbb_url", "yelp_url", "google_maps_url",
    "angi_url", "thumbtack_url", "website",
    "review_count_bbb", "review_count_yelp", "review_count_google", "google_rating", "review_count_best",
    "license_confirmed", "license_state", "license_number", "license_address",
    "bbb_accredited", "bbb_rating", "years_in_business", "business_started_year",
    "license_issuer", "secondary_phone", "fax_phone", "alternate_names",
    "business_categories",
    "license_status", "license_expiration_date", "license_type", "license_issued_date",
    "website_has_hiring", "website_has_financing", "website_has_membership",
    "website_has_booking", "booking_platform", "website_quality",
    "pct_residential", "pct_commercial", "pct_emergency", "pct_industrial",
    "is_lsa", "is_running_ads", "on_angi", "on_thumbtack", "on_homeadvisor",
    "reachability_score", "signal_score", "tier", "score_breakdown",
    "last_verified", "freshness_score", "needs_refresh",
    "pipeline_stage", "status", "call_date", "callback_date", "notes",
    "attempts", "funnel_stage", "diagnose", "fit", "desire", "service",
    "created_at", "updated_at", "phone_normalized", "company_key",
}


async def insert_lead(fields: dict[str, Any]) -> str:
    """Insert a new lead row. Fills id/created_at/updated_at if absent.
    Silently drops any key not in LEAD_COLUMNS (agent bookkeeping fields)."""
    fields = {k: v for k, v in fields.items() if k in LEAD_COLUMNS}
    if "primary_source" in fields:
        fields["primary_source"] = str(fields["primary_source"] or "")
    fields.setdefault("id", new_lead_id())
    ts = now_iso()
    fields.setdefault("created_at", ts)
    fields.setdefault("updated_at", ts)

    global _lead_count
    conn = await get_conn()
    cols = ", ".join(fields.keys())
    placeholders = ", ".join("?" for _ in fields)
    await conn.execute(
        f"INSERT INTO leads ({cols}) VALUES ({placeholders})",
        list(fields.values()),
    )
    _lead_count += 1
    await _maybe_commit()
    return fields["id"]


async def update_lead(lead_id: str, fields: dict[str, Any]) -> None:
    fields = dict(fields)
    fields["updated_at"] = now_iso()
    conn = await get_conn()
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    await conn.execute(
        f"UPDATE leads SET {set_clause} WHERE id = ?",
        list(fields.values()) + [lead_id],
    )
    await _maybe_commit()


async def count_leads() -> int:
    """O(1) — returns the in-memory counter maintained on insert. The single
    process-wide writer makes this exact without a table scan."""
    await get_conn()
    return _lead_count


async def get_lead(lead_id: str) -> Optional[dict[str, Any]]:
    """Return a single lead row as a dict, or None if not found."""
    conn = await get_conn()
    cur = await conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def stats_by(column: str) -> dict[str, int]:
    """Generic GROUP BY count — used by the dashboard (e.g. stats_by('tier'))."""
    conn = await get_conn()
    cur = await conn.execute(f"SELECT {column}, COUNT(*) FROM leads GROUP BY {column}")
    rows = await cur.fetchall()
    return {(r[0] if r[0] is not None else "unset"): r[1] for r in rows}
