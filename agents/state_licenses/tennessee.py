"""
Tennessee (TN) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://verify.tn.gov/

STATUS = "BLOCKED". Reason:
verify.tn.gov is a JS single-page verification app with per-record search only and no downloadable dataset.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if TN becomes a priority; the framework + FL/TX adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    'verify.tn.gov is a JS single-page verification app with per-record search only and no downloadable dataset.'
)


class TennesseeLicenseAgent(StateLicenseAgent):
    STATE_CODE = "TN"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
