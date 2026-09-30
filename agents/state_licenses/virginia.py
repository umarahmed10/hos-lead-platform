"""
Virginia (VA) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://www.dpor.virginia.gov/LicenseLookup/

STATUS = "BLOCKED". Reason:
DPOR LicenseLookup is an interactive ASP.NET/JS app with per-record search only and no downloadable dataset; results require a stateful browser session.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if VA becomes a priority; the framework + FL/TX adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    'DPOR LicenseLookup is an interactive ASP.NET/JS app with per-record search only and no downloadable dataset; results require a stateful browser session.'
)


class VirginiaLicenseAgent(StateLicenseAgent):
    STATE_CODE = "VA"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
