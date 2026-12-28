"""A fake Elasticsearch server for the driver's tests: plain HTTP on 127.0.0.1, a small in-memory model of the REST API.

It is not an engine. It answers what the tests send: `GET /` (the version), indices (create, exists, delete, `_count`,
`_bulk` of index operations), aliases, the object APIs the TCK's reset lists (index and component templates, ingest
pipelines, snapshot repositories, snapshot lifecycle policies, roles, data streams), `_cat/indices` and `_cat/aliases`,
and `/_status/<code>` for an error of that status with Elasticsearch's error body. Every answer carries the header
`X-Elastic-Product: Elasticsearch`, which the official client checks. Each request's Authorization header is kept in
`requests`, so a test can see which credential the client sent (the tests never print it).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

VERSION = "9.5.6"
KINDS = {"_index_template": "index_templates", "_component_template": "component_templates",
         "_ingest": "pipelines", "_snapshot": "repositories", "_slm": "policies", "_security": "roles",
         "_data_stream": "data_streams"}


def error_body(status: int, kind: str, reason: str, **extra: Any) -> dict[str, Any]:
    cause = {"type": kind, "reason": reason, **extra}
    return {"error": {"root_cause": [cause], **cause}, "status": status}


class FakeElasticsearch:
    """The server and its state; `url` is its address, `close()` stops it."""

    def __init__(self) -> None:
        self.indices: dict[str, dict[str, Any]] = {}
        self.docs: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.objects: dict[str, dict[str, Any]] = {kind: {} for kind in KINDS.values()}
        self.objects["roles"]["superuser"] = {"metadata": {"_reserved": True}}
        self.requests: list[tuple[str, str, str | None]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                fake.requests.append((self.command, self.path, self.headers.get("Authorization")))
                status, body = fake.handle(self.command, self.path, raw)
                data = b"" if body is None else json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("X-Elastic-Product", "Elasticsearch")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = _answer

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ------------------------------------------------------------------ the REST model

    def handle(self, method: str, target: str, raw: bytes) -> tuple[int, Any]:
        parts = urlsplit(target)
        path = [p for p in parts.path.split("/") if p]
        query = parse_qs(parts.query)
        body: Any = None
        if raw:
            text = raw.decode("utf-8")
            body = [json.loads(line) for line in text.splitlines() if line.strip()] if "_bulk" in path else \
                json.loads(text)
        if not path:
            return 200, {"name": "fake", "cluster_name": "fake", "version": {"number": VERSION},
                         "tagline": "You Know, for Search"}
        head = path[0]
        if head == "_status":
            status = int(path[1])
            kinds = {404: "index_not_found_exception", 409: "version_conflict_engine_exception",
                     400: "resource_already_exists_exception", 429: "es_rejected_execution_exception",
                     401: "security_exception", 503: "unavailable_shards_exception"}
            return status, error_body(status, kinds.get(status, "exception"), f"status {status} from the fake")
        if head == "_cat":
            if path[1] == "indices":
                return 200, [{"index": name} for name in sorted(self.indices)]
            return 200, [{"alias": alias, "index": index} for alias, index in sorted(self.aliases.items())]
        if head == "_aliases" and method == "POST":
            for action in (body or {}).get("actions", []):
                for verb, spec in action.items():
                    if verb == "add":
                        self.aliases[spec["alias"]] = spec["index"]
                    elif verb == "remove":
                        self.aliases.pop(spec["alias"], None)
            return 200, {"acknowledged": True}
        if head == "_bulk":
            items = []
            for action, document in zip(body[0::2], body[1::2]):
                (verb, spec), = action.items()
                self.docs.setdefault(spec["_index"], {})[str(spec["_id"])] = document
                items.append({verb: {"_index": spec["_index"], "_id": spec["_id"], "status": 201}})
            return 200, {"errors": False, "items": items}
        if head in KINDS:
            kind = KINDS[head]
            name = path[-1] if len(path) > 1 + (head in ("_ingest", "_slm", "_security")) else None
            store = self.objects[kind]
            if method == "GET":
                if kind == "index_templates":
                    return 200, {"index_templates": [{"name": n, "index_template": v} for n, v in store.items()]}
                if kind == "component_templates":
                    return 200, {"component_templates": [{"name": n, "component_template": v}
                                                         for n, v in store.items()]}
                if kind == "data_streams":
                    return 200, {"data_streams": [{"name": n} for n in store]}
                return 200, dict(store)
            if name is None:
                return 400, error_body(400, "action_request_validation_exception", "a name is required")
            if method == "PUT" or method == "POST":
                store[name] = body or {}
                return 200, {"acknowledged": True}
            if method == "DELETE":
                if store.pop(name, None) is None:
                    return 404, error_body(404, "resource_not_found_exception", f"{name} missing")
                return 200, {"acknowledged": True}
        index = head
        if len(path) == 1:
            if method == "HEAD":
                return (200 if index in self.indices else 404), None
            if method == "PUT":
                if index in self.indices:
                    return 400, error_body(400, "resource_already_exists_exception",
                                           f"index [{index}] already exists", index=index)
                self.indices[index] = body or {}
                return 200, {"acknowledged": True, "index": index}
            if method == "DELETE":
                if index not in self.indices:
                    return 404, error_body(404, "index_not_found_exception", f"no such index [{index}]",
                                           index=index)
                self.indices.pop(index)
                self.docs.pop(index, None)
                for alias in [a for a, i in self.aliases.items() if i == index]:
                    self.aliases.pop(alias)
                return 200, {"acknowledged": True}
        if len(path) >= 2 and path[1] == "_alias" and method == "DELETE":
            self.aliases.pop(path[2], None)
            return 200, {"acknowledged": True}
        if index not in self.indices:
            return 404, error_body(404, "index_not_found_exception", f"no such index [{index}]", index=index)
        if path[1] == "_count":
            return 200, {"count": len(self.docs.get(index, {})), "_shards": {"total": 1}}
        if path[1] == "_refresh":
            return 200, {"_shards": {"total": 1}}
        del query
        return 400, error_body(400, "illegal_argument_exception", f"the fake does not answer {method} {target}")
