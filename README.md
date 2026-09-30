# HOS Lead Platform v2

Automated BBB lead sourcing for plumbers/HVAC with Google review filtering.
Rebuilt from v1 to fix the issues that were costing you leads.

---

## Important: BBB's Cloudflare Bot Management

As of mid-2026, BBB sits behind Cloudflare Bot Management with TLS
fingerprinting (JA3/JA4). This rejects Python's `requests` library — and
anything built on it, including `cloudscraper` — at the TLS handshake,
*before* any HTTP request is even processed. The rejection payload is
about 25 KB of synthetic binary that always begins with the same byte
sequence (`\x08\x10\x00`) regardless of which city or query you sent.

That payload **looks** like compressed content but isn't — real
compression varies per response, this one is constant. So no amount of
`pip install brotli` will help. The platform now uses **`curl_cffi`**,
a Python wrapper around `curl-impersonate`, which mimics a real Chrome
TLS handshake. That's what actually gets past the Cloudflare layer.

### If curl_cffi still gets blocked

Cloudflare's detection is a moving target. If you see "binary garbage"
in the log even after curl_cffi is installed, use the **manual URL
import** workflow:

1. Open BBB in your browser, run your console-JS extractor on each
   search page.
2. Copy the URLs it prints.
3. In the platform sidebar, open **"Paste BBB URLs (manual fallback)"**.
4. Type the city/state these URLs came from, paste the URLs, click
   `IMPORT URLS`.
5. The platform queues them at `stage=link` — the rest of the pipeline
   (profile scrape → clean → review) takes over from there.

This is more manual for link collection but still 90% automated. The
console JS gives you 15 URLs per page in under a second; a few minutes
of paste-and-import per city gets you thousands of URLs the platform
can then process.

---

## What changed vs v1

### 1. Per-lead state machine (no more lost batches)
v1 ran in batches: scrape 2,000 links → process them all at once → repeat.
Pausing mid-batch threw away every lead in flight. Stopping at the link
collection stage left thousands of scraped profiles unprocessed.

v2 stores each lead with a `pipeline_stage` field (`link`, `scraped`,
`cleaned`, `reviewed`). State saves after every single operation. Pause and
resume picks up at the exact lead you stopped on. **No more "decades" of
waiting to see your data — every lead is on disk the moment it completes.**

### 2. City/State extraction actually works now
Your existing 3,786 leads had City/State filled on only 108 of them (2.85%).
The page-level regex was broken. v2 adds:
- JSON-LD structured data parsing (most reliable when present)
- Falls back to the search-context city (we always know which city's search
  surfaced each link, so we use that as a guaranteed fallback)

This is the single biggest reason your gmaps links resolved poorly —
Google Places needs more than `company + phone` to disambiguate.

### 3. Mandatory API key validation
`/api/start` validates the key against the Places API before accepting.
A bad or missing key now fails loud on click instead of silently writing
3,786 `no_api_key` records.

### 4. Junk filter (pest control, lawn care, roofing, etc.)
BBB lumps non-niche businesses into your search results. v2 classifies
every lead into one of four buckets using the BBB profile category +
company-name keywords:

| Tag | Meaning |
|---|---|
| `niche` | BBB category explicitly plumb/HVAC/drain/etc. |
| `generic_verified` | Generic category (general contractor, handyman…) but company name contains plumbing keywords. |
| `generic_unverified` | Generic category, no niche keywords. Kept in storage, not shown in default qualified list. |
| `junk` | Blocklisted category (pest, lawn, roofing only, etc.). Kept tagged but auto-excluded from qualified. |

Nothing is ever deleted — junk leads are stored with the tag so you can
audit. The default Qualified Export excludes `junk` and
`generic_unverified`. Toggle the "include unverified generic categories"
checkbox to widen the net.

### 5. Filter at export time, not pipeline time
v1 hard-coded the 25–200 review filter into the pipeline. Outside that
range = lead lost forever. v2 records every review count and lets you
move the slider at export time. Want to see 0–25? 200–500? Just type
the bounds and re-export. **Nothing is ever discarded.**

### 6. Import your existing data
The platform reads v1's `all_reviewed.json` directly via the Import
panel. Your 3,786 existing leads are merged in, their stage is inferred
from which fields are populated, and the pipeline runs Google reviews
only on the ones missing them — no re-scraping from scratch.

### 7. Better Google Maps + Places lookup
Same New Places API endpoint your `review_checker` proved works. The
gmaps query ladder now tries (in order):
1. Company + Street Address + City, State
2. Company + City, State
3. Company + Phone
4. Company alone

With the city/state fix, #1 and #2 succeed dramatically more often.

### 8. UX
- Real-time stage funnel (link → scraped → cleaned → reviewed)
- Niche breakdown (so you see junk-vs-junk at a glance)
- Live log with the current lead being processed
- Color-coded city list
- Three export options: qualified CSV, all-leads CSV, dashboard XLSX
- Dashboard XLSX accepts your existing sheet and dedups against it

### 9. Performance overhaul (2026-06)
The pipeline was rewritten for throughput without touching the lead
schema, the API contract, or the single-worker process model:

- **Persistent TLS session reuse** — `bbb_search_scraper.fetch_page()`
  accepts a shared `curl_cffi` session, eliminating a TLS handshake
  (~100–200ms) on every profile fetch. Rotates to a fresh session
  automatically if Cloudflare blocks the current one.
- **Parallel Google review checks** — up to N leads (default 3,
  tunable 1–8 live from the UI) are reviewed concurrently via
  `ThreadPoolExecutor`, instead of one at a time.
- **O(1) stage dispatch** — per-stage `collections.deque` queues
  replace full-dict scans for picking the next `link`/`cleaned` lead.
- **Lock-free atomic saves** — state is snapshotted under the lock
  (microseconds) and written to disk *outside* the lock via
  tempfile + `os.replace`, so status polling is never blocked by a
  slow disk write. JSON is written compact (no indentation).
- **Live throughput + ETA** — a rolling 120-sample window tracks
  reviews/hour; the status pill and dashboard show live throughput
  and an estimated time to clear the backlog.
- **Thread-safe review errors** — `gmaps_reviewer`'s last-error state
  is now per-thread (`threading.local`), so 3 concurrent review
  workers no longer clobber each other's error messages.

None of this changes `pipeline_stage` values, existing endpoint
response shapes, or the Gunicorn single-worker constraint — it's all
internal to the existing process.

### 10. Complete UI rebuild (2026-06)
`static/index.html` was rebuilt on the HOS Brand Identity v4 palette
(Matte Black `#111111`, Bone White `#F3F1EC`, Deep Bronze `#8B6B3E`,
Signal Blue `#355C7D`, Success Green `#5A9B6B` — no pure black, no
blue/purple outside Signal Blue, no off-palette greys). Highlights:

- Status pill shows live throughput while running, e.g. `RUNNING · 847/HR`
- "Now" strip (current operation / rate / elapsed) visible only while running
- Funnel auto-highlights bottleneck stages (backlog > 150) and the
  currently active stage
- 6 KPI cards: Total Leads, Cities Swept, Cleaned & Kept, Qualified,
  Throughput, ETA
- Performance drawer with `[1] [3] [5]` segmented buttons to hot-swap
  `review_workers` via `/api/config` without restarting
- Mobile layout (≤640px) with a collapsible rail drawer

---

## How to run it

### Windows
Double-click **`run.bat`**.

### macOS / Linux
```bash
./run.sh
```

First run installs deps (~30 sec). Subsequent runs start the server
instantly. The launcher opens http://localhost:5050 in your browser.

---

## First-run workflow

1. **Paste your Google Places API key** → click `CHECK`. Wait for the
   green ✓.
2. **(Optional) Import your v1 data**: Open the "Import existing leads
   JSON" panel → choose `all_reviewed.json` from v1's `data/` folder →
   click `IMPORT`. The 3.7k leads show up immediately with their
   inferred stages.
3. **Click START.** The pipeline begins sweeping unprocessed cities,
   scraping profiles, cleaning, and (once the API key is provided)
   running Google review checks in parallel.
4. **Watch the stage funnel.** Leads flow `link → scraped → cleaned →
   reviewed` continuously. Pause whenever — resume picks up the
   exact lead in progress.
5. **Export**:
   - Hit `QUALIFIED CSV` at any time for current-filter export.
   - Hit `BUILD XLSX` and upload your existing
     `Cold_Calling_Dashboard.xlsx` to merge new leads into it
     (deduped by BBB URL + company/phone).

---

## Architecture

```
run.bat / run.sh           One-click launcher
app.py                     Flask server, REST API
pipeline.py                Per-lead state machine, pause/resume
bbb_search_scraper.py      Cloudflare-aware BBB search (unchanged from v1)
bbb_profile_parser.py      Profile data extraction (now with search-context fallback)
city_geocoder.py           City → (lat, lng) cache
data_cleaner.py            Dedup + scam + name + niche/junk classification
gmaps_reviewer.py          Google Maps link builder + Places API review fetcher
exporters.py               CSV + Dashboard XLSX builders
config.py                  Cities, niche keywords, blocklist, timeouts
static/index.html          Single-page control room UI
```

### Data files (`data/`)
- `leads.json` — every lead ever seen, with full pipeline state
- `pipeline_state.json` — cities done, seen slugs, dedup keys, stats
- `city_coords.json` — geocoded city coords (cached)

Delete these (or click `RESET` in the UI) to start fresh.

---

## Tuning (`config.py`)

| Setting | Default | Notes |
|---|---|---|
| `SEARCH_QUERIES` | `["plumber"]` | Add `"hvac"` after confirming plumber works |
| `LINK_SWEEP_TARGET` | 500 | Keep this many pending links before pausing collection to drain processing |
| `DEFAULT_MIN_REVIEWS` | 25 | UI default — pipeline does NOT enforce |
| `DEFAULT_MAX_REVIEWS` | 200 | UI default — pipeline does NOT enforce |
| `NICHE_BLOCKLIST_CATEGORIES` | { pest, lawn, roofing, … } | Edit to taste |
| `NICHE_ALLOWLIST_KEYWORDS` | [plumb, hvac, drain, …] | Company name keyword override |
| `REQUEST_DELAY_MIN / MAX` | 0.8 / 1.8 | Increase if BBB rate-limits |
| `CONNECT_TIMEOUT` | 8 | Seconds to establish TLS connection |
| `READ_TIMEOUT` | 15 | Seconds to wait for response body |
| `PLACES_API_DELAY` | 0.1 | Between Google Places calls (per worker) |
| `PERSIST_BATCH_SIZE` | 50 | Disk writes batched every 50 lead updates. Accepts up to 50 leads of progress lost on a hard crash — by design, traded for far fewer disk writes. Don't drop this back to 1. |

`review_workers` (parallel Google review lookups, default 3) is **not**
in `config.py` — it's a live runtime setting, adjustable from the UI's
Performance drawer or via `POST /api/config`, and resets to 3 on
restart.

---

## API reference

All pre-existing endpoints keep their original paths and response
shapes. New endpoints added during the performance overhaul:

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/config` | Returns `{ review_workers, persist_batch_size, api_key_set }` |
| POST | `/api/config` | Body `{ "review_workers": N }` (1–8) — hot-swaps the live `ThreadPoolExecutor` size, no restart needed |

`GET /api/status` now also returns `throughput_rph` (reviews/hour,
rolling 120-sample average), `eta_hours` (estimated time to clear the
cleaned-but-unreviewed backlog), and `review_workers` — additive only,
existing fields are unchanged.

---

## Cost

Google Places API Text Search runs ~$0.032 per call. The pipeline does
at most 3-4 calls per lead (ladder of query variants). Budget: roughly
**$0.05–0.10 per lead reviewed**, or ~$50 per 1,000 leads.

---

## Known constraints

- **BBB returns businesses near, not strictly in, the city.** This
  causes city overlap (Hollywood searches return Pembroke Pines,
  Miami, etc.). The global slug dedup handles this — you'll see
  lower per-city yields once neighbors are exhausted.
- **Some cities don't geocode** (Bordertown, Brogdon, Frens). They
  still scrape but with shallower pagination.
- **Only the `plumber` query works on BBB.** The phrase queries from
  the original spec all return "No Results Found". Don't add them.
- **Single-process, single-worker only.** Deploy with one Gunicorn
  worker (`gunicorn -w 1 ...`) — pipeline state lives in process
  memory, not a shared store. Parallelism within that one process
  (review workers via `ThreadPoolExecutor`) is fine; spawning
  additional processes or workers is not, and will cause two
  pipelines to fight over `data/leads.json`.
- **`PERSIST_BATCH_SIZE = 50`** means up to 50 leads of progress can
  be lost on a hard crash (not a graceful pause/stop, which always
  flushes). This is an intentional throughput tradeoff, documented
  here so it isn't "fixed" back to 1 by mistake.
