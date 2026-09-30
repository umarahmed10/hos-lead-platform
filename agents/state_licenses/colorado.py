"""
Colorado (CO) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://apps2.colorado.gov/dora/licensing/Lookup/LicenseLookup.aspx

STATUS = "BLOCKED". Reason:
DORA LicenseLookup returns HTTP 405 to GET and carries captcha markers — POST-only behind bot protection, no bulk download.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if CO becomes a priority; the framework + FL/TX adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    'DORA LicenseLookup returns HTTP 405 to GET and carries captcha markers — POST-only behind bot protection, no bulk download.'
)


class ColoradoLicenseAgent(StateLicenseAgent):
    STATE_CODE = "CO"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
