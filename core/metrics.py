"""
In-memory stats + SSE stream for the dashboard.

scheduler.py and agents push updates here; main.py's /api/events route
streams snapshot() out as Server-Sent Events.
"""

import asyncio
import json
import time
from typing import Any

_state: dict[str, Any] = {
    "status": "idle",
    "started_at": None,
    "sources": {},  # agent_name -> {fetched, parsed, failed, rate_errors, leads_per_sec}
    "leads_total": 0,
    "errors": [],
}

_subscribers: list[asyncio.Queue] = []


def snapshot() -> dict[str, Any]:
    return dict(_state)


def set_status(status: str) -> None:
    _state["status"] = status
    if status == "running" and not _state["started_at"]:
        _state["started_at"] = time.time()
    if status in ("idle", "stopped"):
        _state["started_at"] = None
    _publish()


def update_source(agent: str, **kv) -> None:
    # TODO: per-source parsed counter lags during long runs because it only
    # updates at batch boundaries. Authoritative numbers are in the DB; the
    # Pipeline Theater KPI strip reads from snapshot which is correct. Fix
    # this after the next production scrape if it actually annoys Yashas.
    _state["sources"].setdefault(agent, {})
    _state["sources"][agent].update(kv)
    _publish()


def set_leads_total(n: int) -> None:
    _state["leads_total"] = n
    _publish()


def push_error(msg: str) -> None:
    _state["errors"].append({"ts": time.time(), "msg": msg})
    _state["errors"] = _state["errors"][-200:]
    _publish()


def push_event(event_type: str, data: dict) -> None:
    """Publish a per-lead pipeline event to all SSE subscribers (not folded into snapshot state)."""
    payload = json.dumps({"event": event_type, **data})
    for q in list(_subscribers):
        if not q.full():
            q.put_nowait(payload)


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=50)
    _subscribers.append(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    if q in _subscribers:
        _subscribers.remove(q)


def _publish() -> None:
    payload = json.dumps(snapshot())
    for q in list(_subscribers):
        if not q.full():
            q.put_nowait(payload)
