"""
POST /api/check_reviews  — stateless Google-review checker for Vercel.

Serverless functions are time-limited (≈10s Hobby, 60s Pro), so this processes
a SMALL BATCH per call. The frontend chunks the full list and shows progress.

Body (JSON):
  { "api_key": "AIza...",
    "businesses": [ {"company","city","state","phone","gmaps_query"}, ... ] }

Returns (JSON):
  { "ok": true, "results": [ {"company","reviews","rating","status"}, ... ] }
"""
import sys, os, json
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "_lib"))
import gmaps_reviewer  # noqa: E402

MAX_BATCH = 12  # hard cap so we never blow the function timeout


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

        api_key = (data.get("api_key") or os.environ.get("GOOGLE_PLACES_API_KEY", "")).strip()
        if not api_key:
            return _json(self, 400, {"ok": False, "error": "missing api_key"})

        businesses = (data.get("businesses") or [])[:MAX_BATCH]
        results = []
        for b in businesses:
            company = b.get("company", "")
            count, rating, status = gmaps_reviewer.get_review_count(
                company=company,
                city=b.get("city", ""),
                state=b.get("state", ""),
                phone=b.get("phone", ""),
                api_key=api_key,
                gmaps_query=b.get("gmaps_query", ""),
            )
            results.append({
                "company": company,
                "reviews": count,
                "rating": rating,
                "status": status,
            })
        return _json(self, 200, {"ok": True, "results": results})
