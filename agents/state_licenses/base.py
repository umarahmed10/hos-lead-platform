"""
StateLicenseAgent — base class for state contractor-license scrapers.

Subclasses a state portal into the same BaseAgent contract the scheduler
already drives (targets / fetch_one / parse / run_one). A state adapter only
needs to implement fetch_active_licenses(license_type) returning normalized
license dicts; this base wires that into the agent lifecycle and tags every
record with the standard shape + primary_source.

Output shape per license (missing fields -> "" is fine; phone/email are
frequently absent and that's expected):

    {
      "company_name": str,
      "owner_first": str,
      "owner_last": str,
      "license_number": str,
      "license_type": str,           # "plumbing" | "hvac" | "mechanical"
      "license_status": str,         # "active" | "expired" | "suspended"
      "license_issued_date": str,    # ISO date
      "license_expiration_date": str,
      "address": str,
      "city": str,
      "state": str,                  # 2-letter
      "zip": str,
      "phone": str,
      "email": str,
      "primary_source": str,         # "state_license_FL", etc.
    }
"""

import re
from abc import abstractmethod
from typing import Any, AsyncIterator, Optional

from agents.base import BaseAgent
from core.dedup import company_key

# License types every state adapter should attempt, mapped to a canonical tag.
LICENSE_TYPES = ("plumbing", "hvac")


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


class StateLicenseAgent(BaseAgent):
    """Base for state contractor license scrapers.

    Adapters set STATE_CODE and STATUS, and implement fetch_active_licenses().
    STATUS = "BLOCKED" adapters yield nothing (the scheduler skips them) but
    stay registered so the blocker reason is documented in one place.
    """

    STATE_CODE: str = ""        # subclass sets, e.g. "FL"
    STATUS: str = "active"      # "active" | "BLOCKED"

    def __init__(self, workers: Optional[int] = None):
        super().__init__(workers=workers or 4)
        self.name = f"state_license_{self.STATE_CODE}"

    @abstractmethod
    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        """Return a list of normalized license dicts for one license_type."""
        raise NotImplementedError

    # ── BaseAgent contract ────────────────────────────────────────────────
    async def targets(self) -> AsyncIterator[Any]:
        if self.STATUS == "BLOCKED":
            return
        for lt in LICENSE_TYPES:
            yield lt

    async def fetch_one(self, target: Any) -> Optional[str]:
        # State adapters do their own fetching inside fetch_active_licenses
        # (forms/CSV/API differ per state), so fetch_one is a pass-through
        # marker and parse() calls the real work. Returning the license_type
        # string keeps run_one()'s "raw is None -> failed" contract intact.
        if self.STATUS == "BLOCKED":
            return None
        return str(target)

    async def parse(self, raw: str, target: Any) -> list[dict]:
        if self.STATUS == "BLOCKED":
            return []
        license_type = raw
        records = await self.fetch_active_licenses(license_type)
        out = []
        for r in records:
            out.append(self._normalize(r, license_type))
        return out

    def _normalize(self, r: dict, license_type: str) -> dict:
        company = (r.get("company_name") or "").strip()
        state = (r.get("state") or self.STATE_CODE).upper()[:2]
        phone = r.get("phone", "") or ""
        phone_norm = normalize_phone(phone)
        lead = {
            "company_name": company,
            "owner_first": (r.get("owner_first") or "").strip(),
            "owner_last": (r.get("owner_last") or "").strip(),
            "license_number": (r.get("license_number") or "").strip(),
            "license_state": state,
            "license_confirmed": 1 if r.get("license_number") else 0,
            "license_type": r.get("license_type") or license_type,
            "license_status": r.get("license_status") or "",
            "license_issued_date": r.get("license_issued_date") or "",
            "license_expiration_date": r.get("license_expiration_date") or "",
            "license_issuer": r.get("license_issuer") or "",
            "address": (r.get("address") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "state": state,
            "zip": (r.get("zip") or "").strip(),
            "phone_biz": phone,
            "phone_normalized": phone_norm,
            "primary_source": self.name,
            "all_sources": f'["{self.name}"]',
            "company_key": company_key(company, state),
            "pipeline_stage": "collected",
        }
        return lead
