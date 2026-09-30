# BBB expansion run

Adds flooring and interior-remodeling leads to the existing 32,952-lead
corpus. Read this before starting; step 1 is a gate, not a formality.

## What was measured, 2026-09-30

Everything below came from live probes, not from reasoning about BBB.

**1. BBB hard-caps a search at 15 pages / ~200 results.** Phoenix and Wichita
both stop at ~200 for "Flooring Contractors" despite very different market
sizes. Depth is not purchasable. Yield is `cities x terms x ~200` minus
overlap, which is why both lists below matter so much.

**2. Near-synonyms return the same 200.** Full 15-page crawls in Phoenix:
"Flooring Contractors" x "Floor Installation" overlap **62%**; "Flooring
Contractors" x "Kitchen Remodel" overlap **13%**. A synonym buys ~75 net-new
for a full crawl, a genuinely different term buys ~175.

**3. The search page already carries every field the sheet needs.** Its
JSON-LD block has company name, telephone, street, city, state and postal
code, and the profile URL's first path segment is the primary BBB category.
Fetching profiles buys owner name and review counts -- about 14x the requests
for fields the caller never reads.

## What changed

| | before | after |
|---|---|---|
| Cities | 500 | **1,772** |
| Queries | 12 | **36** |
| Targets | 6,000 (5,938 done) | **63,792** |

**Cities.** `data/target_cities_expanded.txt` holds 1,272 markets that appear
in the corpus as metro spillover from a nearby search but were never searched
directly. The hand-built list missed Phoenix, Denver, Miami, Portland, Omaha,
St Louis, Oklahoma City and Memphis outright. Ranked by observed density, so
a run cut short still got the best markets.

**Queries.** 48 candidates probed across Atlanta, Dallas, Phoenix, Cleveland
and Sacramento, scored on in-niche precision and clustered by result overlap
(`scripts/refine_queries.py`). 36 survived, 9 were restatements of a survivor,
3 were below the precision floor. Full measurements in `data/query_probe.json`.

**Niche filter.** `scoring/niche.py` is an allowlist plus a token layer, not a
blocklist -- BBB carries 2,222 categories and a blocklist fails open. Verified
against a 1,141-lead sample: keeps 86%, and the drops are home builders,
plumbers, windows, restoration and commercial. Two deliberate calls: general
contractors are IN (that is where kitchen and bath work sits), home builders
are OUT (new construction is not remodeling).

## Steps

**1. Gate.** `python -m scripts.smoke_bbb`

Exit 0 continues. Exit 1 means this egress is blocked and the run is pointless
until it changes -- do not retry in a loop, that only burns the IP. curl_cffi's
Chrome impersonation beats Cloudflare's TLS fingerprinting; it does nothing
about datacentre IP reputation, which is the one assumption this rests on.

**2. Sweep.**

    python -m scripts.fast_sweep --workers 15

Search pages only. Resumable -- `data/fast_sweep_done.txt` is the ledger and
completed targets are skipped on restart. It writes leads to
`data/out/fast_sweep_leads.csv` as it goes and flushes after every page, so a
kill loses nothing. It stops itself after 10 Cloudflare challenges.

Use `--cities N` to work the list in chunks. The full 63,792 targets is a
multi-day run; the city list is density-ordered, so the early chunks are worth
disproportionately more than the late ones.

**3. Commit every ~30 minutes.**

    git add -A && git commit -m "checkpoint" && git push

The sandbox is ephemeral. The commits are the only thing that survives.

**4. Deliverable.** `data/out/fast_sweep_leads.csv` -- one row per lead not
already in the corpus: company, phone, city, state, IST call window, zip,
address, BBB category, profile URL, and the query and market that found it.

## Dedupe

`data/dedupe_seed.txt.gz` -- 65,448 truncated SHA-256 hashes of the corpus's
normalised phones and company keys. Exact-match dedupe with no phone number,
name or address leaving the source machine. Verified: the checkpoint script
run against the source DB reports 0 net-new and 32,496 already-held.

## Which script to use

`scripts/fast_sweep.py` when the ask is volume -- it is the one documented
above. `agents/bbb.py` via `main.py` when owner names, accreditation, years in
business and review counts are actually wanted; it is ~14x slower for the
same lead count and its output feeds the scoring pipeline.
