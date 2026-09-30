# BBB expansion run

Adds flooring + kitchen/bath remodeling leads to the existing 32,952-lead
corpus. Read this before starting; step 1 is a gate, not a formality.

## State of play

| | |
|---|---|
| Corpus | 32,952 leads / 32,497 unique phones |
| Flooring sweep | **99% done** — 5,938 of 500 cities x 12 queries |
| Net-new from re-running current config | ~0 |

The sweep being finished is the whole reason this run exists. Volume comes from
two changes, both gated behind `HOS_EXPANSION_RUN=1`:

**Cities — 500 to 1,772.** `data/target_cities_expanded.txt` holds 1,272
markets that appear in the corpus as metro spillover from a nearby search but
were never searched directly. The hand-built list missed Phoenix, Denver,
Miami, Portland, Omaha, St Louis, Oklahoma City and Memphis outright.

**Queries — 12 to 22.** Ten remodeling and tile terms. `BBB_QUERIES` had no
remodel query at all, yet "Bathroom Remodel" (9,056) and "Kitchen Remodel"
(9,033) are already the #2 and #3 categories in the corpus, collected purely
as a side effect. Verified live: Phoenix + "Bathroom Remodel" returns 67
profile links on page 1.

Roofing, siding, painting, decks and drywall are deliberately excluded. They
rank high in the corpus for the same incidental reason, they are not the
niche, and each one is a dial a caller burns and hangs up on.

38,984 targets total, minus 5,938 done = **33,046 new**.

## Steps

**1. Gate.** `python -m scripts.smoke_bbb`

Exit 0 continues. Exit 1 means this egress is blocked and the run is pointless
until it changes — do not retry in a loop, that only burns the IP. curl_cffi's
Chrome impersonation beats Cloudflare's TLS fingerprinting; it does nothing
about datacentre IP reputation, which is the one assumption this plan rests on.

**2. Run.** `HOS_EXPANSION_RUN=1 python main.py`, then `POST /api/start`.
`data/bbb_targets_done.txt` is the resume ledger — already-swept targets are
skipped, so a restart costs nothing.

**3. Checkpoint every ~30 min.** `python -m scripts.checkpoint && git add -A &&
git commit -m "checkpoint" && git push`

The sandbox is ephemeral and `data/leads.db` is gitignored. The commits are the
only thing that survives. Skipping this is how sixteen hours disappear.

**4. Hand off.** `data/out/leads_<ts>.csv` is the deliverable: one row per lead
that is **not** already in the corpus, carrying company name, phone, city,
state and the IST call window. `data/out/run_report.md` has the counts.

## Dedupe

`data/dedupe_seed.txt.gz` — 65,448 truncated SHA-256 hashes of the corpus's
normalised phones and company keys. Exact-match dedupe with no phone number,
name or address leaving the source machine. Verified: running `checkpoint`
against the source DB reports 0 net-new and 32,496 already-held.

## What this run will not do

It will not reach 100,000 leads. BBB's US flooring-and-remodeling universe is
finite and the densest half of it is already collected. 33,046 targets at the
2-4 net-new leads/target the thinner markets support is roughly 40k-90k gross
before dedupe against the corpus and against each other. The smoke test and
the first checkpoint will give a real number; trust that over this estimate.
