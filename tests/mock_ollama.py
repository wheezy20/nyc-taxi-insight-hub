"""
Minimal stand-in for the Ollama /api/chat endpoint, for automated tests without a GPU/model.
It returns canned plans keyed on the question so the rest of the pipeline (validation, governed
SQL, provenance, narrative number-check, Superset draft) is exercised deterministically.

    python tests/mock_ollama.py   # listens on :11555
"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

PLANS = {
    "how many trips": {"intent": "metric_query", "metrics": ["trips"], "group_by": [], "filters": [],
                       "date_range": {"start": "2025-03-01", "end": "2025-04-01"}, "chart": "big_number"},
    "biggest drop": {"intent": "ranking", "metrics": ["trips", "total_revenue"], "group_by": ["pickup_zone"],
                     "filters": [], "date_range": {"start": "2025-03-01", "end": "2025-04-01"},
                     "comparison": "previous_month", "sort": "change_asc", "limit": 5, "chart": "table"},
    "only manhattan": {"intent": "ranking", "metrics": ["trips", "total_revenue"], "group_by": ["pickup_zone"],
                       "filters": [{"field": "pickup_borough", "values": ["Manhattan"]}],
                       "date_range": {"start": "2025-03-01", "end": "2025-04-01"},
                       "comparison": "previous_month", "sort": "change_asc", "limit": 5, "chart": "table"},
    "unknown metric": {"intent": "metric_query", "metrics": ["driver_happiness"], "group_by": [], "filters": []},
    "2031": {"intent": "metric_query", "metrics": ["trips"], "date_range": {"start": "2031-01-01", "end": "2031-02-01"}},
    "brooklyn and queens": {"intent": "metric_query", "metrics": ["trips"],
                            "filters": [{"field": "pickup_borough", "values": ["Brooklyn"]},
                                        {"field": "pickup_borough", "values": ["Queens"]}]},
    "staten island at 4am": {"intent": "metric_query", "metrics": ["trips"],
                             "filters": [{"field": "pickup_borough", "values": ["Staten Island"]},
                                         {"field": "hour", "values": [4]},
                                         {"field": "payment_type", "values": ["Dispute"]}],
                             "date_range": {"start": "2025-03-01", "end": "2025-03-02"}},
    "how is it going": {"intent": "clarify", "clarification_question": "Which metric: trips, revenue or average fare?"},
    "weekly demand report": {
        "intent": "dashboard", "title": "Manhattan weekly demand", "metrics": ["trips", "airport_trips"],
        "dimensions": ["week"], "filters": [{"field": "pickup_borough", "values": ["Manhattan"]}],
        "date_range": {"start": "2024-10-01", "end": "2025-04-01"},
        "charts": [{"title": "Weekly trips, Manhattan", "metrics": ["trips"], "time_grain": "week", "chart_type": "line"},
                   {"title": "Airport trips Mar vs Feb 2025", "metrics": ["airport_trips"], "time_grain": "month",
                    "chart_type": "bar", "date_range": {"start": "2025-02-01", "end": "2025-04-01"}}],
        "explanation": "test"},
}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"models": [{"name": "qwen2.5:3b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body["messages"]
        system = msgs[0]["content"]
        user = msgs[-1]["content"].lower()
        if system.startswith("You explain"):
            data = json.loads(msgs[-1]["content"])
            if "hallucinate" in data["question"].lower():
                text = "Trips rose to 987,654 which is a record."          # number not in the result
            else:
                rows = data["RESULT"]
                first = rows[0] if rows else {}
                nums = [v for v in first.values() if isinstance(v, (int, float))] if isinstance(first, dict) else []
                text = (f"In the selected period the first result row shows {nums[0]:,.0f}." if nums
                        else "Here is the requested data.")
            out = {"narrative": text, "suggested_chart": "table", "follow_up_question": "Break it down by borough?"}
        else:
            key = next((k for k in PLANS if k in user), None)
            plan = PLANS.get(key, {"intent": "clarify", "clarification_question": "Which metric?"})
            if "ReportRequest" in system and key != "weekly demand report":
                plan = {"intent": "clarify", "clarification_question": "Which metrics should the report show?"}
            out = plan
        self._send({"message": {"role": "assistant", "content": json.dumps(out)}})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 11555), H).serve_forever()
