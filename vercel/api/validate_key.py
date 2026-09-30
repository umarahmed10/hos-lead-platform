"""POST /api/validate_key — { "api_key": "..." } → { ok, valid, message }"""
import sys, os, json
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "_lib"))
import gmaps_reviewer  # noqa: E402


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
        key = (data.get("api_key") or os.environ.get("GOOGLE_PLACES_API_KEY", "")).strip()
        if not key:
            return _json(self, 200, {"ok": True, "valid": False, "message": "no key provided"})
        valid, message = gmaps_reviewer.validate_api_key(key)
        return _json(self, 200, {"ok": True, "valid": valid, "message": message})
