"""
Scheduler — orchestrates agent runs, owns idle/running/paused/stopped state.

Phase 2: runs ENABLED_SOURCES sequentially. Phase 5 upgrades this to
asyncio.gather() across agents once there's more than one worth running
together. Insertion (dedup -> database.insert_lead) happens here, not in
the agents — agents only fetch/parse.
"""

import asyncio
import importlib
import json
import time
import uuid
from typing import Optional

import config
from core import database, metrics

AGENT_REGISTRY = {
    "bbb": ("agents.bbb", "BBBAgent"),
    # State-license agents (Phase 2), one entry per verified state. Only
    # states whose adapter pulls real licenses live are registered + enabled;
    # BLOCKED portals are documented in agents/state_licenses/ but not listed.
    "state_license_FL": ("agents.state_licenses.florida", "FloridaLicenseAgent"),
    # TX is registered (data pulls live) but intentionally NOT in
    # config.ENABLED_SOURCES — the TDLR public extract redacts address+phone,
    # so its records aren't directly callable and only fuzzy-join onto BBB.
    # See agents/state_licenses/texas.py docstring.
    "state_license_TX": ("agents.state_licenses.texas", "TexasLicenseAgent"),
    # NC (Task-C retry, 2026-06-28): public.nclicensing.org is captcha-free and
    # returns owner name + PHONE + expiration per licensee — directly callable
    # and joins onto BBB by phone/license. Registered + enabled.
    "state_license_NC": ("agents.state_licenses.north_carolina", "NorthCarolinaLicenseAgent"),
    # yelp/yp/manta/angi/hotfrog/thumbtack were removed in the Phase 0 purge.
}


def _load_agent_class(source: str):
    module_path, class_name = AGENT_REGISTRY[source]
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


class Scheduler:
    def __init__(self):
        self.state = "idle"  # idle / running / paused / stopped
        self.current_run_id: Optional[str] = None
        self._pause_requested = False
        self._stop_requested = False
        self._task: Optional[asyncio.Task] = None
        self._leads_collected = 0
        self._leads_new = 0
        # Bounds how many heavy enrichment passes run at once. Without this,
        # every collected lead spawned an unbounded create_task() — thousands
        # of concurrent carrier/website/places calls that buried the machine
        # and left leads stuck at "collected". Created lazily in start() so
        # it binds to the running loop.
        self._enrich_sem: Optional[asyncio.Semaphore] = None
        self._enrich_tasks: set = set()

    async def start(self, sources: list[str]) -> dict:
        if self.state == "running":
            return {"ok": False, "message": "Scheduler already running."}

        self._pause_requested = False
        self._stop_requested = False
        self._leads_collected = 0
        self._leads_new = 0
        self._enrich_sem = asyncio.Semaphore(config.WORKERS.get("enrichment", 10))
        self.current_run_id = uuid.uuid4().hex
        self.state = "running"
        metrics.set_status("running")

        conn = await database.get_conn()
        await conn.execute(
            "INSERT INTO scrape_runs (id, started_at, mode, sources_run, leads_collected, leads_new, errors) "
            "VALUES (?, ?, ?, ?, 0, 0, '[]')",
            (self.current_run_id, database.now_iso(), "full", json.dumps(sources)),
        )
        await conn.commit()

        self._task = asyncio.create_task(self._run_sources(sources))
        # Auto-push to Google Sheets is DISABLED (Phase 7, 2026-06-28). Output is
        # now local files (scripts/export_final.py); Yashas injects into Sheets
        # manually once the Sheet itself is designed. Re-enabling this would
        # push every scrape to the live sheet and burn Sheets API calls. The
        # loop method is kept below for when a deliberate sync path is built.
        # if config.GOOGLE_SHEETS_SPREADSHEET_ID:
        #     asyncio.create_task(self._auto_export_loop())
        return {"ok": True, "run_id": self.current_run_id}

    async def _auto_export_loop(self) -> None:
        # Pushes newly-scored leads (deduped by phone) to the configured
        # Google Sheet every 60s while a run is active, so the sheet fills
        # live without anyone clicking "export." Silent no-op if creds
        # aren't set up yet — never blocks or crashes the scrape.
        import os
        from export.sheets import push_to_sheets

        while self.state in ("running", "paused"):
            await asyncio.sleep(60)
            if not os.path.exists(config.GOOGLE_SHEETS_CREDS_PATH):
                continue
            try:
                await push_to_sheets()
            except Exception as e:
                metrics.push_error(f"Auto-export to Sheets failed: {e}")

    async def _run_sources(self, sources: list[str]) -> None:
        """Runs all enabled sources concurrently — each agent sweeps its own
        full target list independently; shared dedup (core.dedup) prevents
        cross-source duplicates from both landing in the DB."""
        try:
            while self._pause_requested and not self._stop_requested:
                metrics.set_status("paused")
                await asyncio.sleep(0.5)
            if not self._stop_requested:
                metrics.set_status("running")
                await asyncio.gather(*(self._run_one_source(s) for s in sources))
        finally:
            await self._finalize_run()

    async def _run_one_source(self, source: str) -> None:
        try:
            from core import dedup
        except ImportError:
            dedup = None  # Phase 3 builds this

        try:
            AgentClass = _load_agent_class(source)
        except (KeyError, ImportError, ModuleNotFoundError) as e:
            metrics.push_error(f"Could not load agent '{source}': {e}")
            return

        async def _watch_for_stop(agent_ref):
            # Runs concurrently with the target loop below. Without this,
            # an in-flight agent.run_one(target) call — which for BBB means
            # paginating + fetching every profile for one city — can block
            # stop/pause for minutes, since the outer loop's stop check
            # only runs between targets, not during one.
            while True:
                await asyncio.sleep(0.5)
                if self._stop_requested or self._pause_requested:
                    agent_ref.request_stop()
                    return

        async def _run_target(agent_ref, target) -> None:
            # agent.run_one() already enters BaseAgent's own
            # Semaphore(max_workers) — this is what actually bounds
            # concurrency to the tuned-safe ceiling (config.WORKERS). We
            # just need to stop awaiting these one at a time.
            leads = await agent_ref.run_one(target)
            for lead in leads:
                await self._insert_lead(lead, dedup)

        # Optional per-source agent kwargs (e.g. record_limit / cities for a
        # bounded verification run). Default {} → identical to before.
        extra_kwargs = getattr(config, "AGENT_KWARGS", {}).get(source, {})
        try:
            async with AgentClass(workers=config.WORKERS.get(source), **extra_kwargs) as agent:
                watcher = asyncio.create_task(_watch_for_stop(agent))
                try:
                    pending: set[asyncio.Task] = set()
                    async for target in agent.targets():
                        if self._stop_requested or self._pause_requested:
                            break
                        pending.add(asyncio.create_task(_run_target(agent, target)))
                        # Don't let the pending set grow unbounded if
                        # targets() yields faster than run_one() drains —
                        # agent's own semaphore already caps concurrency,
                        # this just caps how many *queued* tasks pile up.
                        if len(pending) >= config.WORKERS.get(source, 10) * 3:
                            _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                finally:
                    watcher.cancel()
        except Exception as e:
            metrics.push_error(f"Agent '{source}' crashed: {e}")

    async def _insert_lead(self, lead: dict, dedup_module) -> None:
        self._leads_collected += 1
        phone_normalized = lead.get("phone_normalized", "")
        company_key = lead.get("company_key", "")

        # Cross-source merge (Phase 3): if this lead matches an existing one
        # on phone / company_key / license_number, fold it in instead of
        # inserting a duplicate. The same business appears in BBB AND in a
        # state-license extract; we want one enriched record, not two.
        if dedup_module is not None and hasattr(dedup_module, "find_existing_id"):
            try:
                existing_id = await dedup_module.find_existing_id(lead)
            except Exception:
                existing_id = None
            if existing_id:
                try:
                    await dedup_module.merge_into(existing_id, lead)
                    metrics.push_event("lead_merged", {
                        "company": lead.get("company_name", ""),
                        "source": lead.get("primary_source", ""),
                    })
                except Exception as e:
                    metrics.push_error(f"Merge failed for {lead.get('company_name', '?')}: {e}")
                return

        try:
            lead_id = await database.insert_lead(lead)
            self._leads_new += 1
            metrics.set_leads_total(await database.count_leads())
            metrics.push_event("lead_collected", {
                "company": lead.get("company_name", ""),
                "city": lead.get("city", ""),
                "state": lead.get("state", ""),
                "phone": lead.get("phone_biz", ""),
                "source": lead.get("primary_source", ""),
            })

            try:
                from scoring import runner as scoring_runner
                lead = await scoring_runner.score_lead(lead_id, lead)
                metrics.push_event("lead_scored", {
                    "company": lead.get("company_name", ""),
                    "tier": lead.get("tier", ""),
                    "reach": lead.get("reachability_score", 0),
                    "signal": lead.get("signal_score", 0),
                })
            except ImportError:
                pass  # Phase 6 builds this

            # Run full enrichment (carrier type, Google reviews, website
            # intel, etc.) as a background task so it never blocks
            # collection throughput — but bounded by the enrichment semaphore
            # so we never have more than WORKERS["enrichment"] heavy passes
            # in flight at once.
            t = asyncio.create_task(self._enrich_one(lead_id, lead))
            self._enrich_tasks.add(t)
            t.add_done_callback(self._enrich_tasks.discard)
        except Exception as e:
            metrics.push_error(f"Insert failed for {lead.get('company_name', '?')}: {e}")

    async def _enrich_one(self, lead_id: str, lead: dict) -> None:
        sem = self._enrich_sem
        timeout = getattr(config, "ENRICH_TIMEOUT", 45)
        try:
            if sem is not None:
                await sem.acquire()
            from enrichment.runner import enrich_lead
            # Hard ceiling per lead: a single stuck network call (a contractor
            # site that accepts the TCP connection then never responds, a
            # provider that black-holes the request) must never hold an
            # enrichment slot forever — with a bounded pool that would
            # deadlock the whole stage. On timeout we still advance the lead
            # to "enriched" so it's not retried forever; it keeps whatever
            # partial enrichment already landed.
            enriched = await asyncio.wait_for(enrich_lead(lead_id, lead), timeout=timeout)
            metrics.push_event("lead_enriched", {
                "company": lead.get("company_name", ""),
                "phone_type": (enriched or {}).get("phone_type", ""),
                "rating": (enriched or {}).get("google_rating"),
            })
        except asyncio.TimeoutError:
            metrics.push_error(f"Enrichment timed out (>{timeout}s) for {lead.get('company_name', '?')}")
            try:
                await database.update_lead(lead_id, {"pipeline_stage": "enriched"})
            except Exception:
                pass
        except Exception as e:
            metrics.push_error(f"Enrichment failed for {lead.get('company_name', '?')}: {e}")
        finally:
            if sem is not None:
                sem.release()

    async def pause(self) -> dict:
        if self.state != "running":
            return {"ok": False, "message": "Not running."}
        self._pause_requested = True
        self.state = "paused"
        await database.flush()
        metrics.set_status("paused")
        return {"ok": True}

    async def resume(self) -> dict:
        if self.state != "paused":
            return {"ok": False, "message": "Not paused."}
        self._pause_requested = False
        self.state = "running"
        metrics.set_status("running")
        return {"ok": True}

    async def stop(self) -> dict:
        self._stop_requested = True
        self._pause_requested = False
        if self._task is not None:
            await self._task
        return {"ok": True}

    async def _finalize_run(self) -> None:
        self.state = "stopped" if self._stop_requested else "idle"
        await database.flush()
        metrics.set_status(self.state)
        if self.current_run_id:
            conn = await database.get_conn()
            await conn.execute(
                "UPDATE scrape_runs SET completed_at = ?, leads_collected = ?, leads_new = ? WHERE id = ?",
                (database.now_iso(), self._leads_collected, self._leads_new, self.current_run_id),
            )
            await conn.commit()
        self._task = None


scheduler = Scheduler()
