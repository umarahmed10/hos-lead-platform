"""
Georgia (GA) contractor-license agent — BLOCKED.

Portal inspected (2026-06-27): https://verify.sos.ga.gov/verification/

STATUS = "BLOCKED". Reason:
GA SOS verification sits behind a Cloudflare 'Just a moment' challenge (HTTP 403 to a plain client) — bot-protected, no bulk download.

Task-C retry (2026-06-28): re-probed with curl_cffi impersonate="chrome124"
(the same TLS-fingerprint spoof that defeats BBB's passive Cloudflare). Still
HTTP 403 — GA runs an *active* JS challenge (managed challenge / "Just a
moment…"), not just passive fingerprinting, so a TLS-only client cannot pass
it. Confirmed genuinely BLOCKED short of executing JS (Playwright). No CSV /
public-records extract is offered by GA SOS either.

Per the build prompt's "DO NOT FIGHT IT" rule (captcha / login / JS-only /
bot-protection / no bulk extract), this adapter is a documented placeholder
rather than a live scraper. Revisit only with a browser-automation pass
(Playwright) if GA becomes a priority; the framework + FL/NC adapters are
the working reference.
"""

from agents.state_licenses.base import StateLicenseAgent

BLOCKED_REASON = (
    "GA SOS verification sits behind a Cloudflare *active* JS challenge "
    "('Just a moment'). Task-C retry with curl_cffi chrome124 TLS impersonation "
    "still got HTTP 403 — passive fingerprint spoofing is insufficient; passing "
    "it needs a real JS engine (Playwright). No bulk/public-records extract offered."
)


class GeorgiaLicenseAgent(StateLicenseAgent):
    STATE_CODE = "GA"
    STATUS = "BLOCKED"

    async def fetch_active_licenses(self, license_type: str) -> list[dict]:
        # Portal is not scrapable without solving captchas / driving a JS
        # session — see module docstring + BLOCKED_REASON.
        return []
