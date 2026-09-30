# HOS Scraper Master — Project Context

## Mission

> The objective of this system is not to find plumbing companies.
> The objective is to rank every plumbing company in America by the probability that a salesperson can reach a decision-maker and book a meeting.

Every architectural decision is evaluated against this sentence.

---

## What This Is

**HOS Scraper Master** is an all-in-one lead intelligence platform for US plumbing and HVAC contractors built for HOS Automations, a pay-per-call lead generation business.

It replaces a sequential BBB-only Flask scraper (v2) that took 26 hours for 11.6k leads. This system runs 12+ sources in parallel, enriches owner contact data via free scrapers, scores every lead on **reachability** (probability of reaching the owner) and **signal** (probability they are a buyer), and exports directly to Google Sheets in a format compatible with the existing Apps Script dashboard.

**Operating cost of the pipeline: $0.** No paid APIs. No Anthropic/Claude API calls inside the pipeline. The only external costs are the cold calling software (Frejun) and the Claude subscription used to build this.

---

## Tech Stack

```
Backend:        Python 3.11+, FastAPI (async)
Storage:        SQLite (WAL mode), aiosqlite
HTTP scraping:  aiohttp, curl_cffi (Cloudflare bypass)
JS scraping:    async-playwright (Chromium)
Parallelism:    asyncio.Semaphore, asyncio.Queue, ThreadPoolExecutor
Data models:    pydantic v2
Logging:        structlog (JSON lines)
Export:         gspread (Google Sheets), openpyxl (XLSX)
Dedup:          pybloom-live (bloom filter) + SQLite index
Dashboard UI:   Single-page React/HTML, SSE for real-time metrics
```

No Celery. No Redis. No message broker. Pure asyncio queues.

---

## Architecture Principles

1. **Reachability first.** `reachability_score` is the primary sort field. A lead with a confirmed owner cell and low complexity ranks above a lead with perfect buying intent but a gatekeeper line.

2. **One agent per source.** Every source inherits `BaseAgent`. `BaseAgent` owns: async session management, per-source rate limiting via `asyncio.Semaphore`, exponential backoff with jitter, worker pool sizing, throughput metrics. Agent implementations only define what to fetch and parse.

3. **Nothing is discarded.** All leads are stored regardless of score. Filters apply at export time, not pipeline time. `junk` leads are tagged, not deleted.

4. **Resume-safe.** Every lead has a `pipeline_stage`. A hard crash loses at most `PERSIST_BATCH` (50) leads. Pause/resume picks up exactly where it stopped.

5. **TruePeopleSearch is a bonus, not a cornerstone.** Cell enrichment runs across 6 parallel people-search sources. If any one source blocks or changes DOM, the others cover it. The architecture survives TPS disappearing tomorrow.

6. **Area code → timezone is automatic.** The existing Apps Script `CALLAT_MAP` (3000 lines of hardcoded phone→timezone) is replaced by a static NPA dataset lookup. Every lead gets `call_at_ist` automatically from its area code.

7. **Website intelligence is structural, not optional.** Every lead's website is scraped for hiring signals, financing partners, booking platforms, membership programs, and residential/commercial classification. These are among the strongest buying-intent signals in the dataset.

---

## Directory Structure (Target)

```
hos-scraper/
├── CLAUDE.md                        ← you are here
├── main.py                          ← FastAPI app + lifespan startup
├── config.py                        ← ALL tunable knobs (workers, delays, sources, queries)
├── requirements.txt
├── run.sh
├── run.bat
│
├── core/
│   ├── database.py                  ← async SQLite, schema, migrations, CRUD
│   ├── dedup.py                     ← bloom filter + normalized key dedup
│   ├── scheduler.py                 ← orchestrates all agents, monitors throughput
│   ├── session_pool.py              ← aiohttp + curl_cffi session factories
│   ├── npa_timezone.py              ← area code → IST call window (replaces CALLAT_MAP)
│   └── metrics.py                   ← in-memory stats, SSE stream
│
├── agents/
│   ├── base.py                      ← BaseAgent: rate limit, retry, queue, metrics
│   ├── bbb.py                       ← ported from v2, fully async
│   ├── yelp.py
│   ├── yellow_pages.py
│   ├── manta.py
│   ├── hotfrog.py
│   ├── angi.py
│   ├── google_maps.py               ← Playwright, enrichment-only (not bulk collection)
│   ├── thumbtack.py                 ← Playwright
│   └── directories/
│       ├── __init__.py
│       ├── bestplumbers.py
│       └── plumbingweb.py
│
├── enrichment/
│   ├── runner.py                    ← orchestrates enrichment stages per lead
│   ├── people_search.py             ← TPS + FastPeopleSearch + 4 backup sources
│   ├── phone_xref.py                ← multi-source phone validation
│   ├── website_intelligence.py      ← hiring, financing, booking, membership, classification
│   ├── intent_detector.py           ← LSA badge, ad presence
│   └── state_licenses/
│       ├── __init__.py
│       ├── dispatcher.py
│       ├── florida.py
│       ├── texas.py
│       ├── california.py
│       ├── georgia.py
│       ├── north_carolina.py
│       ├── ohio.py
│       ├── pennsylvania.py
│       ├── virginia.py
│       ├── michigan.py
│       └── new_jersey.py
│
├── scoring/
│   ├── reachability.py              ← primary ranking score (0-100)
│   ├── signal.py                    ← buying intent score (0-100)
│   ├── classifier.py                ← residential/commercial/emergency/industrial %
│   └── franchise_blocklist.py       ← national franchise name list
│
├── export/
│   ├── sheets.py                    ← gspread push, COL-map compatible
│   ├── xlsx.py                      ← openpyxl, Apps Script compatible
│   ├── csv_export.py
│   └── snapshot.py                  ← one-click Claude context export (all code + DB stats + logs)
│
├── data/
│   ├── npa_timezone.json            ← static, bundled, ~700 US area codes
│   ├── leads.db                     ← SQLite WAL (gitignored)
│   └── pipeline_state.json          ← resume state (gitignored)
│
├── static/
│   └── index.html                   ← Dashboard: HOS brand, real-time SSE metrics
│
└── logs/
    └── scraper.log                  ← structlog JSON lines (gitignored)
```

Files from v2 that carry forward (adapt, don't delete):
- `bbb_search_scraper.py` → logic moves into `agents/bbb.py`
- `bbb_profile_parser.py` → parsing logic moves into `agents/bbb.py`
- `city_geocoder.py` → moves into `core/` or merged into `agents/bbb.py`
- `data_cleaner.py` → dedup + niche classification logic moves into `core/dedup.py` + `scoring/`
- `config.py` → gutted and rewritten as master config

Files from v2 that are replaced:
- `app.py` → replaced by new `main.py` (FastAPI instead of Flask)
- `gmaps_reviewer.py` → replaced by GBP page scrape in `enrichment/intent_detector.py`
- `pipeline.py` → replaced by `core/scheduler.py`
- `exporters.py` → replaced by `export/` directory

---

## Database Schema

```sql
CREATE TABLE leads (
  id TEXT PRIMARY KEY,

  -- Identity
  company_name TEXT NOT NULL,
  owner_first TEXT,
  owner_last TEXT,
  designation TEXT,

  -- Contact
  phone_biz TEXT,
  phone_best TEXT,
  phone_type TEXT,              -- cell_confirmed / cell_likely / biz_line / unknown
  phone_source_count INT DEFAULT 0,
  phone_sources TEXT,           -- JSON array

  -- Location
  address TEXT,
  city TEXT,
  state TEXT,
  zip TEXT,
  call_at_ist TEXT,             -- derived from NPA → timezone map

  -- Source tracking
  primary_source TEXT,
  all_sources TEXT,             -- JSON array
  bbb_url TEXT,
  yelp_url TEXT,
  google_maps_url TEXT,
  angi_url TEXT,
  thumbtack_url TEXT,
  website TEXT,

  -- Reviews (cross-source)
  review_count_bbb INT,
  review_count_yelp INT,
  review_count_google INT,
  review_count_best INT,        -- MAX(bbb, yelp, google)

  -- License enrichment
  license_confirmed INT DEFAULT 0,
  license_state TEXT,
  license_number TEXT,
  license_address TEXT,

  -- Website intelligence
  website_has_hiring INT DEFAULT 0,
  website_has_financing INT DEFAULT 0,
  website_has_membership INT DEFAULT 0,
  website_has_booking INT DEFAULT 0,
  booking_platform TEXT,        -- ServiceTitan / Housecall Pro / Jobber / etc.
  website_quality TEXT,         -- none / basic / mid / pro

  -- Company type classification
  pct_residential INT DEFAULT 0,
  pct_commercial INT DEFAULT 0,
  pct_emergency INT DEFAULT 0,
  pct_industrial INT DEFAULT 0,

  -- Intent signals
  is_lsa INT DEFAULT 0,
  is_running_ads INT DEFAULT 0,
  on_angi INT DEFAULT 0,
  on_thumbtack INT DEFAULT 0,
  on_homeadvisor INT DEFAULT 0,

  -- Scoring (two independent dimensions)
  reachability_score INT DEFAULT 0,   -- PRIMARY: probability of reaching DM
  signal_score INT DEFAULT 0,         -- SECONDARY: probability they are a buyer
  tier TEXT DEFAULT 'unscored',       -- A / B / C / skip
  score_breakdown TEXT,               -- JSON

  -- Freshness
  last_verified TEXT,
  freshness_score INT DEFAULT 100,
  needs_refresh INT DEFAULT 0,

  -- Pipeline state
  pipeline_stage TEXT DEFAULT 'collected',

  -- Cold calling data (synced from/to Sheets)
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

  -- Metadata
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,

  -- Dedup keys
  phone_normalized TEXT,
  company_key TEXT
);

CREATE INDEX idx_state ON leads(state);
CREATE INDEX idx_tier ON leads(tier);
CREATE INDEX idx_stage ON leads(pipeline_stage);
CREATE INDEX idx_phone ON leads(phone_normalized);
CREATE INDEX idx_reach ON leads(reachability_score DESC);
CREATE INDEX idx_signal ON leads(signal_score DESC);
CREATE INDEX idx_source ON leads(primary_source);
CREATE INDEX idx_city ON leads(city, state);
CREATE INDEX idx_refresh ON leads(needs_refresh, last_verified);

CREATE TABLE scrape_runs (
  id TEXT PRIMARY KEY,
  started_at TEXT,
  completed_at TEXT,
  mode TEXT,              -- full / incremental
  sources_run TEXT,       -- JSON array
  leads_collected INT,
  leads_new INT,
  errors TEXT             -- JSON array
);

CREATE TABLE agent_metrics (
  ts TEXT,
  agent TEXT,
  fetched INT,
  parsed INT,
  failed INT,
  rate_errors INT,
  leads_per_sec REAL
);
```

---

## Scoring Models

### Reachability Score (primary — determines call order)

| Signal | Points |
|---|---|
| Cell confirmed (2+ independent sources) | +25 |
| Cell found (1 source) | +15 |
| Owner first name in business name | +15 |
| Owner name on website About/Contact | +12 |
| State license confirmed, name matches | +10 |
| Single location, no dispatch language | +10 |
| Emergency line = business line | +8 |
| Under 100 reviews | +7 |
| Family-owned wording on website | +5 |
| **Negative:** Multiple locations | −15 |
| **Negative:** "Dispatch", "our team of technicians" | −12 |
| **Negative:** Careers/hiring page | −8 |
| **Negative:** National franchise | −30 |

### Signal Score (secondary — buying intent)

| Signal | Points |
|---|---|
| Active Google LSA badge | +20 |
| On Angi AND/OR Thumbtack | +18 |
| Running Google Search Ads | +10 |
| Website has financing partner | +10 |
| Website has online booking | +8 |
| Website has membership plan | +8 |
| Review count 15–80 | +10 |
| Has real website (not placeholder) | +8 |
| Designation is "Owner" | +7 |
| Found on 3+ directories | +4 |
| **Negative:** Review count >200 | −15 |
| **Negative:** Franchise | −30 |

### Tier Assignment (combined)
- **Tier A:** reachability ≥ 65 AND signal ≥ 40 → call today
- **Tier B:** reachability ≥ 45 OR signal ≥ 60 → call this week
- **Tier C:** reachability ≥ 20 → filler
- **Skip:** reachability < 20 OR franchise detected

---

## Worker Configuration (tunable in config.py)

```python
WORKERS = {
    "bbb": 100,
    "yelp": 80,
    "yp": 80,
    "manta": 50,
    "angi": 60,
    "hotfrog": 50,
    "state_licenses": 40,
    "thumbtack": 8,       # Playwright
    "gmaps": 5,           # Playwright, enrichment-only
    "enrichment": 10,     # cell lookup workers
}
```

---

## Google Sheets Export — Column Map

Must match the existing Apps Script exactly. New columns append after col 21.

```
COL 1:  Company
COL 2:  Phone (phone_best after enrichment, falls back to phone_biz)
COL 3:  First Name
COL 4:  Last Name
COL 5:  Designation
COL 6:  Diagnose (checkbox)
COL 7:  Fit (Fit / Not a Fit dropdown)
COL 8:  Desire (checkbox)
COL 9:  Service (checkbox)
COL 10: Status
COL 11: Call Date
COL 12: Callback Date
COL 13: Call At (IST)          ← auto-populated from NPA dataset
COL 14: Notes
COL 15: Reviews (review_count_best)
COL 16: Website
COL 17: Google Maps URL
COL 18: BBB URL
COL 19: Attempts
COL 20: Funnel Stage
COL 21: Priority
--- new columns ---
COL 22: Reachability Score
COL 23: Signal Score
COL 24: Tier
COL 25: Phone Type
COL 26: Phone Sources (comma-separated)
COL 27: Yelp URL
COL 28: Angi URL
COL 29: Is LSA (TRUE/FALSE)
COL 30: Source
```

---

## Build Order

| Phase | What | Definition of done |
|---|---|---|
| 1 | Scaffold: main.py, config.py, core/database.py, run.sh, requirements.txt | Server starts, DB created, dashboard skeleton loads |
| 2 | BaseAgent + BBB async port | BBB scrapes at async speed, metrics in dashboard |
| 3 | NPA timezone + dedup engine | Every lead gets call_at_ist, no cross-source dupes |
| 4 | Yelp + Yellow Pages agents | 3 sources running in parallel |
| 5 | Manta + Angi + Hotfrog | 6 sources, first full US sweep possible |
| 6 | Reachability + Signal scorers | Leads sorted by reachability_score immediately |
| 7 | Google Sheets export (MVP) | Push to Sheets, Apps Script runs on it — usable for calling |
| 8 | Website intelligence + classifier | hiring/financing/booking signals, residential/commercial % |
| 9 | Cell enrichment (TPS + 5 backup sources) | Owner cells found for Tier-A/B leads |
| 10 | State license scrapers (top 5 states) | Identity confidence for FL/TX/GA/NC/OH |
| 11 | Intent signals + freshness system | LSA, ads, last_verified, weekly/monthly refresh |
| 12 | Thumbtack + Claude snapshot export | Platform complete, one-click context dump |

**Current phase: 1 (scaffold) — in progress**

---

## Constraints

- **No paid APIs in the pipeline.** No Anthropic, no ZoomInfo, no BatchSkipTracing, no Twilio Lookup.
- **No LLMs in the pipeline.** Groq free tier (Llama 3.3 70B) is available as last resort for disambiguation edge cases only. Don't reach for it unless a deterministic approach genuinely fails.
- **TruePeopleSearch is one of six.** People search sources: TruePeopleSearch, FastPeopleSearch, WhitePages (free), AnyWho, Spokeo (free public), BeenVerified (free public search). All run in parallel. No single-source dependency.
- **The Apps Script must still work.** Export column order is fixed. Never change COL 1–21.
- **SQLite only.** No PostgreSQL, no external DB. WAL mode handles concurrent writes.
- **Single process, async.** No Celery, no additional worker processes. Playwright workers share a pool.

---

## Context Snapshot

The `export/snapshot.py` module generates `snapshot_<timestamp>.json` containing:
- All source files in the project (every .py, .html, .json, .md)
- Full DB stats (counts by tier, stage, source, state)
- Last 500 lines of scraper.log
- Active errors
- Current config values

**When sharing progress with Claude:** run the snapshot, upload the file. Claude gets full context in one shot without needing to re-explain the architecture.

---

## Owner Notes

- Owner: Yashas (co-founder, HOS Automations)
- Cold calling executed via Frejun (US virtual number — not an Indian number)
- Existing leads in production: ~3,500 BBB-sourced, tracked in Google Sheets with Apps Script dashboard
- Current contact rate: 14.4% (target: 60%+ with cell enrichment)
- Target: 350 Tier-A dials/day → ~168 owner conversations
- Business: pay-per-call, $100/qualified call, no contracts, targeting US residential plumbing + HVAC contractors

---

## Migration note (v2 → v3 cutover)

This repo previously ran **HOS Lead Platform v2** (Flask + JSON-file state,
`app.py`/`pipeline.py`/`gmaps_reviewer.py`/`exporters.py`). Those files were
removed as part of the v3 cutover on 2026-06-22 per explicit owner instruction
(full cutover, not a parallel build). `data/leads.json` and
`data/pipeline_state.json` (9,461 v2 leads) were **not deleted** — they are
left on disk as the source data for a future one-time import into
`data/leads.db` (no migration script exists yet; write one before relying on
this data in v3). `bbb_search_scraper.py`, `bbb_profile_parser.py`,
`city_geocoder.py`, `data_cleaner.py`, and the old `config.py` content were
carried forward per the "adapt, don't delete" rule and are being ported into
`agents/bbb.py` / `core/` / `scoring/` over Phases 2–3.

---

## PHASE 1–4 STATE (rebuild prompt — as of 2026-06-28)

This documents the BBB-rebuild + state-license + dedup work (the "rebuild
prompt" Phases 1–4, distinct from the original 12-phase Build Order above).
Verified end-to-end against the live `data/leads.db` (~9,634 BBB leads + the
new state-license inserts).

### Phase 1 — BBB agent rebuild (`agents/bbb.py`) ✅
- 500-city `TARGET_CITIES` (in `config.py`); `BBB_QUERIES` = plumber, hvac
  contractor, heating and cooling, air conditioning contractor.
- 10 extra profile fields extracted + persisted: `bbb_accredited`, `bbb_rating`,
  `years_in_business`, `business_started_year`, `license_number`,
  `license_issuer`, `secondary_phone`, `fax_phone`, `alternate_names`,
  `business_categories` (schema + `LEAD_COLUMNS` + `scripts/migrate_phase1.py`,
  idempotent).
- ZIP extraction fixed: JSON-LD `postalCode` first, else last `ST <zip>` match
  (`scripts/test_zip_extraction.py` 4/4). Fixtures saved under `fixtures/bbb/`.

### Phase 2 — state-license agents (`agents/state_licenses/`) ✅ (3 live, 7 blocked)
Base: `StateLicenseAgent(BaseAgent)` — subclass implements only
`fetch_active_licenses(license_type)`. License sub-fields persisted via
`scripts/migrate_phase2.py` (idempotent): `license_status`,
`license_expiration_date`, `license_type`, `license_issued_date` —
**license expiration is a real ICP signal.**

| State | Status | Path | Notes |
|---|---|---|---|
| **FL** | ✅ live + enabled | DBPR weekly bulk CSV (captcha-free) | flagship: ~24k plumbing+HVAC qualifiers w/ name, addr, license#, exp. No phone. Joins BBB by license#. |
| **NC** | ✅ live + enabled | `public.nclicensing.org` form sweep | **owner name + PHONE + exp per licensee.** Captcha is only on marketing site `nclicensing.org`; the search app is open. Verified 48 rows in DB, 47/48 w/ phone. |
| **TX** | ✅ live, **NOT enabled** | TDLR daily CSV | HVAC only (plumbing = separate TSBPE board). TDLR redacts address+phone (0% populated) and license #s are bare ("103"), so records aren't directly callable — registered for future fuzzy-join only. |
| GA | ❌ BLOCKED | — | Cloudflare *active* JS challenge; curl_cffi chrome124 still 403. Needs Playwright. |
| OH | ❌ BLOCKED | — | Salesforce Aura SPA; data endpoints return auth HTML w/o a JS-minted session. Needs Playwright. |
| VA, MD, CO, TN, OK | ❌ BLOCKED | — | reCAPTCHA / ASP postback / JS-only. See each module's `BLOCKED_REASON`. |

Registry in `core/scheduler.py` `AGENT_REGISTRY`; enabled set in
`config.ENABLED_SOURCES = ["bbb", "state_license_FL", "state_license_NC"]`.
Each BLOCKED adapter stays registered as a documented stub (module docstring +
`BLOCKED_REASON`), per the "DO NOT FIGHT IT" rule.

### Phase 3 — dedup / merge layer (`core/dedup.py`) ✅
- 3-key matching in priority order: `phone_normalized` → `company_key` →
  `license_number` (`find_existing_id`). `company_key` unified to
  `normalize_company(name) + "_" + state` (suffix-stripped, so "Slaughter
  Plumbing" == "Slaughter Plumbing Service").
- Source-priority field merge (`compute_merge`): state-license wins on
  owner/license fields, BBB wins on website/rating/categories; empty-fill
  otherwise; `all_sources` unioned. `scheduler._insert_lead` calls the merge
  path instead of bloom-skipping.
- `scripts/backfill_company_key.py` re-keyed all 9,634 pre-existing leads
  (idempotent). `scripts/test_dedup.py` 6/6 on an isolated temp DB.

### Phase 4 — enrichment runner cleanup ✅ (no behavioral change pending Phase 9+)

### Verification artifacts
- `scripts/test_bbb_parser.py`, `scripts/test_zip_extraction.py`,
  `scripts/test_dedup.py`; fixtures in `scripts/fixtures/state_license_{FL,TX,NC}.json`.
- FL Task-D ingest: 200 plumbing + 200 HVAC → 323 inserted, 77 merged
  (37 genuine BBB↔license joins). NC ingest: 48 rows, real Raleigh-area
  plumbers w/ phones.

### Known caveats / next
- State-cache CSVs (`data/state_cache/`, 48MB FL + 3.6MB TX) and
  `data/gmaps_quota.json` are gitignored.
- `data/sheets_service_account.json` holds a **real** Google service-account
  private key — flagged for rotation (gitignored).
- Standalone async ingest scripts can hang at process exit (the process-wide
  aiosqlite connection); data commits fine via `db.flush()` before the hang —
  verify with a separate plain-`sqlite3` read, not the script's own stdout.
- Not yet done: v2 `leads.json` (9,461 leads) → `leads.db` import; Phases 5+
  (scoring rebuild, call_at_ist 8am fix, local xlsx/csv export, …).
