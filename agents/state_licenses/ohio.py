"""
Ohio (OH) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://elicense.ohio.gov/oh_communitiessearch

STATUS = "BLOCKED". Reason:
Ohio eLicense is a JavaScript single-page portal (Salesforce-style) that needs session tokens; the static community-search URL 404s to a plain client. No static endpoint or bulk file.

Task-C retry (2026-06-28): probed the underlying Salesforce data layer directly
(the SPA is a Salesforce Experience/Community site). The /services/data/vNN.0/
queryAll endpoints return text/html — a Salesforce Aura/Visualforce auth page,
not JSON — to an unauthenticated client. The Aura framework needs a live session
+ CSRF/aura.token bootstrapped by executing the page's JS, which a plain HTTP
client (even curl_cffi) cannot mint. Confirmed genuinely BLOCKED short of a
browser session. No public bulk extract from the OH eLicense system either.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if OH becomes a priority; the framework + FL/NC adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    "Ohio eLicense is a Salesforce Experience SPA. Task-C retry probed the "
    "/services/data/vNN.0/queryAll layer directly — it returns an Aura/Visualforce "
    "auth HTML page (not JSON) without a session; minting the aura.token/CSRF needs "
    "the page's JS (Playwright). No static endpoint or public bulk file."
)


class OhioLicenseAgent(StateLicenseAgent):
    STATE_CODE = "OH"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
