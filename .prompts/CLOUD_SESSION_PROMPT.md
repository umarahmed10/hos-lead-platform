Clone and work in: https://github.com/umarahmed10/hos-lead-platform (private, `main`)

You are running a BBB scrape for a US cold-calling operation in the residential
FLOORING and INTERIOR REMODELING niche. The repo is already set up, measured
and partly run. `CLOUD_RUN.md` has the full method — read it first.

Your job is volume: as many net-new leads as you can collect, committed to the
repo as you go.

## State when you start

| | |
|---|---|
| Existing corpus (not in repo, hashed for dedupe) | 32,952 leads |
| Already banked by test runs, in `data/out/fast_sweep_leads.csv` | **14,384 leads** |
| Targets completed, in `data/fast_sweep_done.txt` | 756 |
| Targets remaining | **63,036** |
| ETA | ~9.5 h at 80 workers, ~6 h at 160 |

Both files are committed. The sweep resumes from them automatically — do not
delete or regenerate either, and do not start from scratch.

## The deliverable

`data/out/fast_sweep_leads.csv`, one row per lead not already in the corpus:

    company_name, phone_biz, city, state, call_at_ist, zip, address,
    bbb_category, bbb_url, query, search_city

Phone, company and city are what matter — city only because it sets the call
window. Owner name is NOT collected and is not worth collecting. Do not score,
tier, rank or prioritise anything; the downstream sheet does its own scoring.

## Steps

**1. Gate the run. Before anything else.**

    python -m scripts.smoke_bbb

Three live probes. Exit 0 = continue. **Exit 1 = stop and report it.**

curl_cffi's Chrome impersonation defeats Cloudflare's TLS fingerprinting,
which is why this works from a home connection. It does nothing about
datacentre IP reputation, and that is the single assumption a cloud run rests
on. If it fails: do not retry in a loop, do not raise concurrency, do not try
to work around it. Say so and stop — it will be run locally instead. A PARTIAL
result counts as failure; a rate-limited IP looks exactly like that.

**2. Sweep.**

    python -m scripts.fast_sweep --workers 80

Search pages only. Resumable, flushes after every page, stops itself after 10
Cloudflare challenges.

Concurrency was measured on 2026-09-30 with zero challenges at every level:
12 workers = 9 targets/min, 40 = 64, 80 = 111, 160 = 176. Gains flatten past
80. Use 160 only if you need to fit a window, and watch the `blocked` counter
in the progress line — if it starts climbing, drop back to 80 and say so.

Do not exceed 160. Do not edit `config.REQUEST_DELAY_*`.

**3. Commit every ~30 minutes. Not optional.**

    git add -A && git commit -m "sweep: <net-new so far>" && git push

The sandbox is ephemeral. The commits are the only thing that survives. If you
skip this and the session dies, the run is lost — the ledger and the CSV are
both in git for exactly this reason.

**4. Watch for the run going bad.**

The progress line reports `new`, `corpus-dupe`, `run-dupe`, `blocked`. Stop and
report if:
  - `blocked` starts rising — the IP is going bad
  - net-new per 25 targets collapses toward zero — markets exhausted
  - a rising share of rows land with an empty city or call window

`corpus-dupe` high is NORMAL and not a problem: it means the market was already
mined by the existing corpus. `run-dupe` is the unavoidable cost of 36
overlapping queries in one city.

**5. Final report.**
  - net-new leads, broken down by state and by call window
  - targets completed out of 63,792
  - which queries produced and which were duds — I want to know what to cut
    next time, the way `config.BBB_QUERIES` already records it
  - anything that made you doubt the data

## Three facts that shape all of this

**BBB hard-caps a search at 15 pages / ~200 results.** Phoenix and Wichita both
stop at ~200 despite very different market sizes. Depth is not purchasable.
Yield is `cities x terms x ~200` minus overlap — which is why there are 1,772
cities and 36 terms rather than more pages.

**The search page's JSON-LD carries every needed field**, and the profile URL
slug is the primary BBB category. That is why `fast_sweep.py` never fetches a
profile and is ~14x faster than `agents/bbb.py`. Use `fast_sweep.py`.

**The city list is ordered by yield.** Never-searched, high-density markets
first (Omaha, Wichita, St Louis, Oklahoma City, Phoenix, Portland); the 500
already-swept cities last. If the run is cut short, that ordering is what makes
the partial result worth having. Do not reorder or shuffle it.

## Niche

IN: all interior flooring (hardwood, LVP/vinyl, laminate, carpet, tile,
refinishing) and all interior remodeling (kitchen, bath, basement, additions,
cabinets, countertops). General contractors are IN deliberately — that is
where kitchen and bath work sits.

OUT: roofing, siding, concrete, decks, patios, fencing, gutters, landscaping,
painting, drywall, windows/doors, HVAC, cleaning, janitorial, handyman,
restoration, new-construction home builders, anything commercial.

`scoring/niche.py` enforces this as an allowlist plus a token layer. It was
validated against a 1,141-lead sample: keeps 86%, and the drops were real.
If you find a category being wrongly excluded, add it there and say so in the
commit. **Do not widen the niche to buy volume** — that is the explicit
instruction, and a previous run cost a full re-cull by ignoring it.

## Ground rules

- Do not modify scoring, tiering or enrichment code. Enrichment is off by
  default; leave it off — it launches a browser per lead.
- Do not commit `data/leads.db`, `.env`, or any service-account JSON. They are
  gitignored. Keep it that way.
- If you change a query list, a threshold or the niche filter, say so in the
  commit message AND in the final report. I need to know what produced the
  numbers.
- Tell me plainly if yield is coming in under expectation. I would rather hear
  "BBB is tapped out" early than get a padded number.

## Expectation

Measured net-new is roughly 900 leads per never-searched city and ~585 per
already-swept one. That decays as the run proceeds and the seen-set grows —
later cities will return far more `corpus-dupe` than early ones. 100k+ is
realistic; I am not going to guess past that. Give me the real rate after the
first hour and trust it over this paragraph.
