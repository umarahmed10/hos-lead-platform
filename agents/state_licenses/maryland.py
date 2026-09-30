"""
Maryland (MD) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://www.dllr.state.md.us/cgi-bin/ElectronicLicensing/OP_Search/OP_search.cgi

STATUS = "BLOCKED". Reason:
DLLR licensing is a per-record CGI form (returns ~700-byte stub without a POST query); plumbing (Plumbing Board) and HVAC (MHIC) are separate systems and neither exposes a bulk extract.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if MD becomes a priority; the framework + FL/TX adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    'DLLR licensing is a per-record CGI form (returns ~700-byte stub without a POST query); plumbing (Plumbing Board) and HVAC (MHIC) are separate systems and neither exposes a bulk extract.'
)


class MarylandLicenseAgent(StateLicenseAgent):
    STATE_CODE = "MD"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
