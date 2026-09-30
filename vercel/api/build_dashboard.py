"""
POST /api/build_dashboard  — stateless dashboard builder for Vercel.

Body (JSON):
  { "leads": [ {Company, Phone Number, City, State, Reviews, BBB URL, ...}, ... ],
    "existing_xlsx_b64": "<optional base64 of an existing dashboard to merge into>",
    "include_generic_unverified": true }

Returns (JSON):
  { "ok": true, "xlsx_b64": "<base64 xlsx>", "total": N, "added": M }

No database, no disk — fits Vercel's serverless model. The scraper stays on a
container host / local; this companion only builds the deliverable.
"""
import sys, os, json, base64
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "_lib"))
import dashboard_builder  # noqa: E402


def _cors(self):
    self.send_header("Access-Control-Allow-Origin", "*")
    self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
    self.send_header("Access-Control-Allow-Headers", "Content-Type")


def _json(self, code, payload):
    body = json.dumps(payload).encode()
    self.send_response(code)
    self.send_header("Content-Type", "application/json")
    _cors(self)
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        _cors(self)
        self.end_headers()

    def do_POST(self):
        try:
            length = int(self.headers.get("content-length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception as e:
            return _json(self, 400, {"ok": False, "error": f"bad JSON: {e}"})

        leads = data.get("leads") or []
        if not isinstance(leads, list) or not leads:
            return _json(self, 400, {"ok": False, "error": "no leads provided"})

        # Optional: filter out generic-unverified unless asked to include
        if not data.get("include_generic_unverified", True):
            leads = [l for l in leads
                     if (l.get("_niche") or l.get("niche_class") or "") != "generic_unverified"]

        try:
            existing_b64 = data.get("existing_xlsx_b64")
            if existing_b64:
                existing = base64.b64decode(existing_b64)
                xlsx = dashboard_builder.merge_into_existing(leads, existing)
                added = data.get("_added_hint")  # merge computes internally; report total
            else:
                xlsx = dashboard_builder.build_dashboard_bytes(leads)
                added = len(leads)
            return _json(self, 200, {
                "ok": True,
                "xlsx_b64": base64.b64encode(xlsx).decode(),
                "total": len(leads),
                "added": added,
            })
        except Exception as e:
            return _json(self, 500, {"ok": False, "error": f"build failed: {e}"})
