"""
BaseAgent — every source (BBB, Yelp, YP, Manta, Angi, Hotfrog, ...) inherits
this. It owns everything cross-cutting: session management, rate limiting,
backoff, worker pool sizing, throughput metrics. Subclasses only implement
fetch_one() / parse() — they never touch concurrency primitives directly.
"""

import abc
import asyncio
import random
import time
from typing import Any, AsyncIterator, Optional

import aiohttp

from core import metrics


class BaseAgent(abc.ABC):
    name: str = "base"
    max_workers: int = 10
    max_retries: int = 3
    base_backoff: float = 1.0

    def __init__(self, workers: Optional[int] = None):
        if workers is not None:
            self.max_workers = workers
        self._semaphore = asyncio.Semaphore(self.max_workers)
        self._session: Optional[aiohttp.ClientSession] = None
        self.fetched = 0
        self.parsed = 0
        self.failed = 0
        self.rate_errors = 0
        self._start_ts = 0.0
        self._should_stop = False

    def request_stop(self) -> None:
        """Called by the scheduler on pause/stop. Long-running agents whose
        fetch_one()/parse() internally loop over many pages (BBB's
        pagination + per-profile fetch loop, in particular) must check
        self._should_stop periodically so a single target doesn't block
        shutdown for minutes."""
        self._should_stop = True

    async def __aenter__(self) -> "BaseAgent":
        self._session = aiohttp.ClientSession()
        self._start_ts = time.monotonic()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._session:
            await self._session.close()
            self._session = None

    @abc.abstractmethod
    async def fetch_one(self, target: Any) -> Optional[str]:
        """Fetch raw HTML/JSON for one target (URL, query, etc.)."""
        raise NotImplementedError

    @abc.abstractmethod
    async def parse(self, raw: str, target: Any) -> list[dict]:
        """Parse raw response into zero or more lead dicts."""
        raise NotImplementedError

    @abc.abstractmethod
    async def targets(self) -> AsyncIterator[Any]:
        """Yield the work items for this run (search pages, queries, etc.)."""
        raise NotImplementedError

    async def run_one(self, target: Any) -> list[dict]:
        async with self._semaphore:
            for attempt in range(self.max_retries + 1):
                try:
                    raw = await self.fetch_one(target)
                    self.fetched += 1
                    if raw is None:
                        self.failed += 1
                        return []
                    leads = await self.parse(raw, target)
                    self.parsed += len(leads)
                    self._emit_metrics()
                    return leads
                except Exception:
                    self.rate_errors += 1
                    if attempt >= self.max_retries:
                        self.failed += 1
                        self._emit_metrics()
                        return []
                    backoff = self.base_backoff * (2 ** attempt) + random.uniform(0, 0.5)
                    await asyncio.sleep(backoff)
        return []

    async def run(self) -> list[dict]:
        """Drains targets() through run_one() at max_workers concurrency."""
        results: list[dict] = []
        tasks = []
        async for target in self.targets():
            tasks.append(asyncio.create_task(self.run_one(target)))
        for fut in asyncio.as_completed(tasks):
            results.extend(await fut)
        return results

    def _emit_metrics(self) -> None:
        elapsed = max(time.monotonic() - self._start_ts, 0.001)
        metrics.update_source(
            self.name,
            fetched=self.fetched,
            parsed=self.parsed,
            failed=self.failed,
            rate_errors=self.rate_errors,
            leads_per_sec=round(self.parsed / elapsed, 3),
        )
