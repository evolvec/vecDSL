"""A small stand-in for the Chroma server's HTTP API: what chromadb-client asks when it builds a client (identity,
tenant, database), the heartbeat and the version, and Chroma's error body for a database or path it does not know.
It records the method, path and authentication headers of every request, so that a test can see what the client
sends. Not a model of collections or records: programs run against a real server (VECDSL_TEST_CHROMA_URL)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

VERSION = "1.0.0"
"""What `chroma run` 1.5.9 answers on GET /api/v2/version (the frontend's API version)."""
DATABASES = ("default_database", "analytics")


class FakeChroma:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, str | None, str | None]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, status: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802 - the http.server interface
                owner.requests.append(("GET", self.path, self.headers.get("Authorization"),
                                       self.headers.get("X-Chroma-Token")))
                parts = self.path.split("?")[0].strip("/").split("/")
                if parts == ["api", "v2", "auth", "identity"]:
                    self._send(200, {"user_id": "", "tenant": "default_tenant", "databases": ["*"]})
                elif parts == ["api", "v2", "heartbeat"]:
                    self._send(200, {"nanosecond heartbeat": 1})
                elif parts == ["api", "v2", "version"]:
                    self._send(200, VERSION)
                elif parts[:3] == ["api", "v2", "tenants"] and len(parts) == 4:
                    self._send(200, {"name": parts[3]})
                elif parts[:3] == ["api", "v2", "tenants"] and len(parts) == 6 and parts[4] == "databases":
                    if parts[5] in DATABASES:
                        self._send(200, {"id": "00000000-0000-0000-0000-000000000001", "name": parts[5],
                                         "tenant": parts[3]})
                    else:
                        self._send(404, {"error": "NotFoundError", "message": f"Database {parts[5]} not found"})
                else:
                    self._send(404, {"error": "NotFoundError", "message": f"no route {self.path}"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
