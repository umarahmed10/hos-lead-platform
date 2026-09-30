Repo: https://github.com/umarahmed10/hos-lead-platform (private, branch `main`)

You are running a BBB scrape to add flooring and kitchen/bath remodeling leads
to an existing 32,952-lead corpus for a US cold-calling operation. Read
CLOUD_RUN.md first — it has the full state of play. This prompt is the
operating brief.

## What I need out of this

Volume. One CSV per checkpoint containing leads that are NOT already in the
corpus, with at minimum:

    company_name, phone_biz, city, state, call_at_ist

Owner name is nice to have when the BBB profile exposes it. It is never worth
an extra request — do not chase it. Do not score, tier, rank or prioritise
anything; the downstream sheet does its own scoring and the P1/P2/P3 fields
are ignored. Phone number, company, and the city that determines the time zone
are the whole deliverable.

Niche definition, for query and sanity-check purposes:
  - Flooring: hardwood, LVP/vinyl, laminate, carpet, tile installation,
    refinishing, floor coverings.
  - Remodeling: complete kitchen remodels and complete bathroom remodels.
  - NOT the niche: roofing, siding, painting, decks, drywall, concrete,
    landscaping, janitorial, handyman. These are already excluded from the
    query set on purpose. Do not add them back to chase volume.

## Steps

**1. Gate the run. Do this before anything else.**

    python -m scripts.smoke_bbb

Three live probes against Atlanta/Phoenix/Omaha. Exit 0 = BBB is serving this
IP, continue. **Exit 1 = stop and tell me.** curl_cffi's Chrome impersonation
defeats Cloudflare's TLS fingerprinting, which is why this scraper works from a
home connection — it does nothing about datacentre IP reputation, and that is
the one assumption a cloud run rests on. If it fails, do not retry in a loop,
do not raise concurrency, do not "work around" it. Report it and stop. I will
run it locally instead.

A PARTIAL result (some probes pass) counts as a failure. A rate-limited IP
looks exactly like that and degrades as the run goes on.

**2. Start the sweep.**

    HOS_EXPANSION_RUN=1 python main.py

then POST /api/start. `data/bbb_targets_done.txt` is the resume ledger, so
already-swept targets are skipped and a restart costs nothing.

**3. Checkpoint every ~30 minutes, and commit every time.**

    python -m scripts.checkpoint
    git add -A && git commit -m "checkpoint: <net-new count>" && git push

This is not optional. `data/leads.db` is gitignored and the sandbox is
ephemeral — the commits are the only thing that survives the session ending.
If you skip this and the session dies, the entire run is lost.

**4. Watch for the run going bad, and stop if it does.**

Between checkpoints, check `data/out/run_report.md` and the logs. Stop and
report if any of these show up:
  - net-new per checkpoint collapsing toward zero (markets exhausted, or dedupe
    is catching everything — either way, more hours buy nothing)
  - Cloudflare challenge tokens appearing in the agent logs (IP going bad)
  - a rising share of leads with no phone number or no city

Do not compensate by raising `CONCURRENCY["bbb"]` above 15. That limit is
there because BBB blocks above it.

**5. When it finishes, or when you stop it, report:**
  - net-new leads, and how that broke down by state and by call window
  - how many targets completed out of 33,046
  - which queries actually produced and which were duds — I want to know what
    to cut next time, the same way the existing BBB_QUERIES comments record it
  - anything that made you doubt the data

## Ground rules

- Do not modify the scoring, tiering, or enrichment code. Enrichment
  (`ENABLE_INTENT_DETECTION`, `ENABLE_ALT_PHONE_LOOKUP`) is off by default —
  leave it off, it launches a browser per lead and buries throughput.
- Do not commit `data/leads.db`, `.env`, or any service-account JSON. They are
  gitignored; keep it that way.
- If you change a query list or a threshold, say so in the commit message and
  in your final report. I need to know what produced the numbers.
- Tell me plainly if the yield is going to come in well under target. I would
  rather hear "BBB is tapped out at 40k" early than get a padded number.

## Honest expectation

Do not try to hit 100,000. BBB's US flooring-and-remodeling universe is finite
and the densest half is already in the corpus. 33,046 targets at the 2-4
net-new leads per target that thinner markets support is roughly 40k-90k gross
before deduping against the corpus and against itself. The first two
checkpoints will give a real rate — trust that over this estimate, and tell me
what it says.
