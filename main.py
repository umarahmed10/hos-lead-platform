"""
HOS Scraper Master — FastAPI entrypoint.

Phase 1 scope: server starts, SQLite DB is created/migrated on startup,
dashboard skeleton loads, basic status + SSE endpoints work. Scheduler
orchestration (agents actually running) lands in Phase 2+.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import config
from config import HOST, PORT
from core import database, dedup, metrics
from core.refresh_scheduler import RefreshScheduler
from core.scheduler import scheduler

_DECAY_INTERVAL_SECONDS = 24 * 60 * 60


async def _decay_freshness_loop() -> None:
    refresh_scheduler = RefreshScheduler()
    while True:
        await asyncio.sleep(_DECAY_INTERVAL_SECONDS)
        try:
            await refresh_scheduler.decay_freshness()
        except Exception as e:
            metrics.push_error(f"Freshness decay failed: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The single biggest throughput fix: enlarge the loop's default thread
    # pool. asyncio.to_thread (every curl_cffi carrier/fetch call) AND
    # aiohttp's hostname resolution (getaddrinfo) both run on this pool. The
    # stdlib default is ~min(32, cpu+4); a few dead contractor domains whose
    # getaddrinfo blocks for the full OS DNS timeout would saturate it and
    # stall both collection and enrichment. 96 workers keeps slow DNS from
    # starving real work.
    import asyncio as _asyncio
    from concurrent.futures import ThreadPoolExecutor
    _asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=96, thread_name_prefix="hos")
    )
    await database.get_conn()  # creates data/leads.db + schema if missing
    await dedup.init()  # loads bloom filter from existing DB rows
    metrics.set_status("idle")
    decay_task = asyncio.create_task(_decay_freshness_loop())
    yield
    decay_task.cancel()
    await scheduler.stop()
    from enrichment.runner import close_http_session
    await close_http_session()
    await database.close_conn()


app = FastAPI(title="HOS Scraper Master", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")


async def _full_snapshot() -> dict:
    snap = metrics.snapshot()
    snap["leads_total"] = await database.count_leads()
    snap["by_tier"] = await database.stats_by("tier")
    snap["by_stage"] = await database.stats_by("pipeline_stage")
    conn = await database.get_conn()
    cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE phone_type = 'cell_confirmed'")
    snap["cell_confirmed"] = (await cur.fetchone())[0]
    # KPI strip totals (Phase 9): owners identified + confirmed licensees.
    cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE owner_first IS NOT NULL AND owner_first != ''")
    snap["owners"] = (await cur.fetchone())[0]
    cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE license_number IS NOT NULL AND license_number != ''")
    snap["licensed"] = (await cur.fetchone())[0]
    snap["enriched"] = snap["by_stage"].get("enriched", 0)
    return snap


@app.get("/api/status")
async def status():
    return await _full_snapshot()


@app.get("/api/leads")
async def leads_route(tier: str = "", state: str = "", source: str = "", limit: int = 200):
    conn = await database.get_conn()
    query = (
        "SELECT company_name, owner_first, owner_last, phone_biz, phone_best, phone_type, "
        "tier, reachability_score, signal_score, review_count_best, google_rating, "
        "call_at_ist, state, city, website, primary_source, all_sources, "
        "license_number, bbb_url, yelp_url "
        "FROM leads WHERE 1=1"
    )
    params: list = []
    if tier:
        query += " AND tier = ?"
        params.append(tier)
    if state:
        query += " AND state = ?"
        params.append(state.upper())
    if source:
        query += " AND primary_source LIKE ?"
        params.append(f"%{source}%")
    query += " ORDER BY reachability_score DESC, signal_score DESC LIMIT ?"
    params.append(limit)
    cur = await conn.execute(query, params)
    rows = await cur.fetchall()
    return [dict(row) for row in rows]


@app.post("/api/start")
async def start_route():
    result = await scheduler.start(config.ENABLED_SOURCES)
    return result


@app.post("/api/pause")
async def pause_route():
    return await scheduler.pause()


@app.post("/api/stop")
async def stop_route():
    return await scheduler.stop()


@app.get("/api/export/sheets")
async def export_sheets_route():
    from export.sheets import push_to_sheets

    try:
        result = await push_to_sheets()
    except RuntimeError as e:
        return {"ok": False, "message": str(e)}
    return {"ok": True, **result}


def _run_final_export() -> Optional[str]:
    """Run scripts/export_final.py as a subprocess (plain sqlite3, no event-loop
    collision, applies the YP/phoneless filters) and return its run timestamp,
    e.g. '20260629_153727', so we can serve the matching .xlsx / .csv pair.
    Returns None on failure."""
    import glob
    import os
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "scripts.export_final"],
        capture_output=True, text=True, timeout=180,
    )
    if result.returncode != 0:
        return None
    files = sorted(glob.glob(os.path.join("data", "exports", "hos_call_list_*.xlsx")))
    if not files:
        return None
    # 'hos_call_list_20260629_153727.xlsx' → '20260629_153727'
    return os.path.basename(files[-1])[len("hos_call_list_"):-len(".xlsx")]


@app.get("/api/export/xlsx")
async def export_xlsx_route():
    import os

    ts = await asyncio.to_thread(_run_final_export)
    if not ts:
        return Response(content="export failed", status_code=500)
    path = os.path.join("data", "exports", f"hos_call_list_{ts}.xlsx")
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"hos_call_list_{ts}.xlsx",
    )


@app.get("/api/export/csv")
async def export_csv_route():
    import os

    ts = await asyncio.to_thread(_run_final_export)
    if not ts:
        return Response(content="export failed", status_code=500)
    path = os.path.join("data", "exports", f"hos_call_list_{ts}.csv")
    return FileResponse(
        path,
        media_type="text/csv",
        filename=f"hos_call_list_{ts}.csv",
    )


@app.post("/api/snapshot")
async def snapshot_route():
    from export.snapshot import write_snapshot_file

    filename = await write_snapshot_file()
    return FileResponse(filename, filename=filename, media_type="application/json")


@app.get("/api/events")
async def events(request: Request):
    """Server-Sent Events stream — full snapshot on connect, then a mix of
    snapshot updates and granular per-lead events (lead_collected/enriched/
    scored/agent_warn) as they're pushed by the scheduler and agents."""

    async def gen():
        q = metrics.subscribe()
        try:
            yield f"data: {json.dumps(await _full_snapshot())}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=12.0)
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps(await _full_snapshot())}\n\n"
        finally:
            metrics.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=HOST, port=PORT, reload=False)
