"""
Claude context snapshot — one-click dump of the entire codebase + DB
stats + recent logs + config, so progress can be shared in a single file
without re-explaining the architecture each time.
"""

import os
from datetime import datetime, timezone
from typing import Any

import config
from core import database

INCLUDE_EXTENSIONS = (".py", ".html", ".json", ".md")
EXCLUDE_DIRS = {".git", "__pycache__", "node_modules", "vercel", ".deps_installed"}
EXCLUDE_FILES = {"leads.db", "leads.db-wal", "leads.db-shm", "leads.json", "pipeline_state.json", "city_coords.json"}
EXCLUDE_DIR_PREFIXES = ("logs",)


def _should_skip_dir(dirname: str) -> bool:
    return dirname in EXCLUDE_DIRS or dirname.startswith(".")


def _collect_codebase(root: str = ".") -> dict[str, str]:
    codebase: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
        rel_dir = os.path.relpath(dirpath, root)
        if any(rel_dir == p or rel_dir.startswith(p + os.sep) for p in EXCLUDE_DIR_PREFIXES):
            continue
        for filename in filenames:
            if filename in EXCLUDE_FILES:
                continue
            if not filename.endswith(INCLUDE_EXTENSIONS):
                continue
            full_path = os.path.join(dirpath, filename)
            rel_path = os.path.relpath(full_path, root).replace("\\", "/")
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    codebase[rel_path] = f.read()
            except OSError:
                continue
    return codebase


async def _db_stats() -> dict[str, Any]:
    return {
        "total_leads": await database.count_leads(),
        "by_tier": await database.stats_by("tier"),
        "by_stage": await database.stats_by("pipeline_stage"),
        "by_source": await database.stats_by("primary_source"),
        "by_state": await database.stats_by("state"),
        "schema": database.SCHEMA,
    }


def _recent_logs(n: int = 500) -> str:
    if not os.path.exists(config.LOG_PATH):
        return ""
    try:
        with open(config.LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        return "".join(lines[-n:])
    except OSError:
        return ""


def _config_snapshot() -> dict[str, str]:
    return {
        k: str(v) for k, v in vars(config).items()
        if not k.startswith("_") and k.isupper()
    }


async def generate_snapshot() -> dict:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project": "hos-scraper-master",
        "codebase": _collect_codebase("."),
        "database": await _db_stats(),
        "agent_metrics_last_hour": [],
        "recent_logs": _recent_logs(500),
        "active_errors": [],
        "config": _config_snapshot(),
    }


async def write_snapshot_file() -> str:
    import json

    snapshot = await generate_snapshot()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"snapshot_{ts}.json"
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)
    return filename
