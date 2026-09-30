"""
Oklahoma (OK) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://www.ok.gov/cib/

STATUS = "BLOCKED". Reason:
CIB portal connection timed out from this environment and offers only an interactive search form — no bulk extract.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if OK becomes a priority; the framework + FL/TX adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    'CIB portal connection timed out from this environment and offers only an interactive search form — no bulk extract.'
)


class OklahomaLicenseAgent(StateLicenseAgent):
    STATE_CODE = "OK"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
