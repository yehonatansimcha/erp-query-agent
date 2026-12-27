"""A local HTTP server that speaks the OpenAI chat format, for testing the app without a key.

It is NOT a language model: it knows fixed scripts for a few questions. Use it only in tests.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from tests.scripted import say, solve

SHIPPERS = (
    'SELECT s.CompanyName AS "משלח", COUNT(*) AS "מספר הזמנות" FROM Orders o '
    "JOIN Shippers s ON s.ShipperID = o.ShipVia GROUP BY s.ShipperID ORDER BY 2 DESC"
)
REVENUE = (
    'SELECT ROUND(SUM(d.UnitPrice * d.Quantity * (1 - d.Discount)), 2) AS "הכנסות" '
    'FROM "Order Details" d JOIN Orders o ON o.OrderID = d.OrderID '
    "WHERE o.OrderDate >= '2022-01-01' AND o.OrderDate < '2023-01-01'"
)
SCRIPTS = {
    "2022": solve(
        REVENUE,
        ["Orders", "Order Details"],
        "[[ANSWER]]\nההכנסות בשנת 2022 היו 39742066.18.",
    ),
    "משלח": solve(
        SHIPPERS,
        ["Orders", "Shippers"],
        "[[ANSWER]]\nהמשלח המוביל הוא United Package עם 5486 הזמנות.\nהנחה: נספרו כל ההזמנות במסד.",
    ),
    "רווח": [say("[[NO_DATA]]\nאין במסד עלות מוצר, ולכן אי אפשר לחשב שולי רווח.")],
}


class Handler(BaseHTTPRequestHandler):
    """Answers POST /chat/completions from SCRIPTS. A question with 429 gets a rate limit."""

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body["messages"]
        start = max(i for i, m in enumerate(messages) if m["role"] == "user")
        question = messages[start]["content"]
        if "429" in question:
            return self._send(429, {"error": {"message": "limit"}}, {"retry-after": "3600"})
        if "500" in question:
            return self._send(400, {"error": {"message": "secret internal detail"}})
        script = next(
            (s for word, s in SCRIPTS.items() if word in question), [say("[[CLARIFY]] על מה?")]
        )
        done = sum(m["role"] == "assistant" for m in messages[start:])
        reply = {"index": 0, "finish_reason": "stop", "message": script[done]}
        usage = {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100}
        head = {"id": "x", "object": "chat.completion", "created": 0, "model": "fake"}
        return self._send(200, {**head, "choices": [reply], "usage": usage})

    def _send(self, code: int, data: dict, headers: dict | None = None) -> None:
        payload = json.dumps(data).encode()
        self.send_response(code)
        for name, value in {"Content-Type": "application/json", **(headers or {})}.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_: object) -> None:
        """Keep the test output quiet."""


def start(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """Start the server in the background and return it with its base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/v1"
