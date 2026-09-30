"""
State contractor-license collection agents (Phase 2).

Each state portal that yields plumbing/HVAC licensee records gets an adapter
here, subclassing StateLicenseAgent. Adapters that hit captchas, logins, or
JS-only portals are marked STATUS = "BLOCKED" and skipped rather than fought
(per the build prompt's "DO NOT FIGHT IT" rule).
"""
