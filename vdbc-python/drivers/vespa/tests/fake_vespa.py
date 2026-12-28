"""A small in-memory model of a single Vespa node's HTTP APIs, served on two local ports like the compose file's node:
the config server (health, the deploy API with prepareandactivate, the application listing, the deployed schemas and
services.xml, serviceconverge, reindex and reindexing, application removal, /ApplicationStatus) and the container (status
page, the query API with a totalCount, document/v1 GET, PUT and DELETE).

Enough for the driver's checks at connect and in isValid, the error translation, and the generated programs' deployment
path; queries return no hits. The reindexing status keeps the last run of each type, as Vespa's does: a new run first
sits in `pending`, then becomes `ready` with a later `readyMillis` and the state `successful` after `reindex_polls`
polls (D26). No Vespa engine is needed."""

from __future__ import annotations

import io
import json
import math
import re
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

VERSION = "8.781.11"
_INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default"


def _balanced(text: str) -> bool:
    depth = 0
    for character in text:
        depth += 1 if character == "(" else -1 if character == ")" else 0
        if depth < 0:
            return False
    return depth == 0


class FakeVespa:
    def __init__(self) -> None:
        self.files: dict[str, str] | None = None
        self.session = 1
        self.documents: dict[str, dict[str, Any]] = {}
        self.requests: list[tuple[str, str, str | None]] = []
        self.queries: list[dict[str, Any]] = []  # the bodies of POST /search/
        """(method, path, Authorization header) of every request, in order."""
        self.reindexing: dict[str, dict[str, Any]] = {}
        self.pending: dict[str, int] = {}
        self.reindex_polls = 2
        self.fail: dict[str, tuple[int, Any]] = {}
        """path prefix -> (status, body) answered instead."""
        self.change_actions: dict[str, Any] | None = None
        self.refuse: str | None = None  # a validation message: prepareandactivate answers 400, as Vespa without an override
        """The configChangeActions the next prepareandactivate answers with (D39), then cleared."""
        self.kept: dict[str, str] = {}
        """As observed on a node: the schemas of an application that was removed (DELETE) stay on the content node; a
        type deployed again with other attribute fields answers a filter with HTTP 500 "attribute not found" (`stale`).
        A schema removed by a deployment (schema-removal) leaves nothing behind."""
        self.stale: set[str] = set()
        self.delay = 0.0
        """Seconds each document/v1 request takes, outside the lock (a node's write latency)."""
        self.inflight = 0
        self.peak = 0
        """The most document/v1 requests in flight at once so far."""
        self.answers_queries = False
        """When set, /search/ evaluates a small subset of YQL (see _evaluated) instead of answering no hits."""
        self.visits = 0
        self.lock = threading.Lock()
        self.config = self._serve(self._config)
        self.query = self._serve(self._container)
        self.config_url = f"http://127.0.0.1:{self.config.server_address[1]}"
        self.url = f"http://127.0.0.1:{self.query.server_address[1]}"

    def _serve(self, handle: Any) -> ThreadingHTTPServer:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # every answer has a Content-Length: clients may keep the connection

            def log_message(self, *args: Any) -> None:
                pass

            def _answer(self, status: int, body: Any, content_type: str = "application/json") -> None:
                data = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body
                                                             ).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _do(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                document = self.path.startswith("/document/v1/") and fake.delay > 0
                if document:
                    with fake.lock:
                        fake.inflight += 1
                        fake.peak = max(fake.peak, fake.inflight)
                    time.sleep(fake.delay)
                    with fake.lock:
                        fake.inflight -= 1
                with fake.lock:
                    fake.requests.append((self.command, self.path, self.headers.get("Authorization")))
                    for prefix, (status, answer) in fake.fail.items():
                        if self.path.startswith(prefix):
                            self._answer(status, answer)
                            return
                    status, answer, kind = handle(self.command, self.path, body)
                self._answer(status, answer, kind)

            do_GET = do_POST = do_PUT = do_DELETE = _do  # noqa: N815

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def close(self) -> None:
        for server in (self.config, self.query):
            server.shutdown()
            server.server_close()

    def count(self, method: str, path: str) -> int:
        """How many requests of the method went to the path (query string aside)."""
        return sum(1 for m, p, _ in self.requests if m == method and urlsplit(p).path == path)

    def deployments(self) -> int:
        """Package deployments (prepareandactivate) and application removals so far (D39 counts both)."""
        return (self.count("POST", "/application/v2/tenant/default/prepareandactivate")
                + self.count("DELETE", "/application/v2/tenant/default/application/default"))

    def types(self) -> list[str]:
        return sorted(name[len("schemas/"):-3] for name in (self.files or {}) if name.startswith("schemas/"))

    def deploy_foreign(self) -> None:
        """An application that is not a vecDSL package (no content cluster vecdsl)."""
        self.files = {"services.xml": '<services version="1.0"><content id="music" version="1.0"/></services>',
                      "schemas/music.sd": "schema music { document music { } }"}

    # ------------------------------------------------------------------------------------------------ config server
    def _config(self, method: str, path: str, body: bytes) -> tuple[int, Any, str]:
        route = urlsplit(path).path
        query = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
        if route == "/state/v1/health":
            return 200, {"status": {"code": "up"}}, "application/json"
        if route == "/ApplicationStatus":
            return 200, {"application": {"vespa": {"version": VERSION}}}, "application/json"
        if route == "/application/v2/tenant/default/application/":
            listed = [f"{self.config_url}/application/v2/tenant/default/application/default"] if self.files else []
            return 200, listed, "application/json"
        if route == "/application/v2/tenant/default/prepareandactivate" and method == "POST":
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                files = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
            removed = set(self.types()) - {n[len("schemas/"):-3] for n in files if n.startswith("schemas/")}
            if removed and "schema-removal" not in files.get("validation-overrides.xml", ""):
                return 400, {"error-code": "INVALID_APPLICATION_PACKAGE", "message": "Invalid application: schema-removal: "
                             f"Schema {sorted(removed)} is removed in content cluster 'vecdsl'. This will cause loss of all "
                             "data in this schema"}, "application/json"
            if self.refuse is not None:
                return 400, {"error-code": "INVALID_APPLICATION_PACKAGE", "message": "Invalid application: " + self.refuse}, \
                    "application/json"
            self.files = files
            for name in self.types():
                kept = self.kept.pop(name, None)
                if kept is not None and kept != self.files[f"schemas/{name}.sd"]:
                    self.stale.add(name)
            self.stale &= set(self.types())
            self.session += 1
            answer = {"session-id": str(self.session), "message": "activated"}
            if self.change_actions is not None:
                answer["configChangeActions"], self.change_actions = self.change_actions, None
            return 200, answer, "application/json"
        if route == "/application/v2/tenant/default/application/default" and method == "DELETE":
            self.kept.update({name: self.files[f"schemas/{name}.sd"] for name in self.types()} if self.files else {})
            self.files = None
            return 200, {"message": "deleted"}, "application/json"
        if route == "/application/v2/tenant/default/application/default":
            return 200, {"generation": self.session}, "application/json"
        if route == _INSTANCE + "/serviceconverge":
            return 200, {"converged": True, "currentGeneration": self.session, "wantedGeneration": self.session}, \
                "application/json"
        if route == _INSTANCE + "/content/schemas/":
            if not self.files:
                return 404, {"error-code": "NOT_FOUND"}, "application/json"
            return 200, [f"{self.config_url}{_INSTANCE}/content/schemas/{t}.sd" for t in self.types()], \
                "application/json"
        match = re.fullmatch(re.escape(_INSTANCE) + r"/content/(.+)", route)
        if match and self.files and match.group(1) in self.files:
            return 200, self.files[match.group(1)], "text/plain"
        if route == _INSTANCE + "/reindex" and method == "POST":
            self.pending[query["documentType"]] = self.reindex_polls
            return 200, {"message": "Reindexing document types [x] in 'vecdsl' of application default.default"}, \
                "application/json"
        if route == _INSTANCE + "/reindexing":
            pending: dict[str, int] = {}
            for name, left in list(self.pending.items()):
                if left <= 0:
                    del self.pending[name]
                    stamp = int(time.time() * 1000) + len(self.reindexing)
                    self.reindexing[name] = {"readyMillis": stamp, "startedMillis": stamp, "endedMillis": stamp,
                                             "state": "successful", "progress": 1.0}
                else:
                    self.pending[name] = left - 1
                    pending[name] = self.session
            return 200, {"clusters": {"vecdsl": {"pending": pending, "ready": dict(self.reindexing)}}}, \
                "application/json"
        return 404, {"error-code": "NOT_FOUND", "message": f"no route {method} {route}"}, "application/json"

    def _evaluated(self, request: dict[str, Any]) -> dict[str, Any]:
        """The subset of YQL the prefetch and copy tests send: from <type>; {targetHits: n}nearestNeighbor(f, vecdsl_q)
        ranked by the angular (cosine) or euclidean distance; tests `x = @p` and `x contains @p`, combined with `and` and, inside
        parentheses, `or` (as the staged keys are); `true`. hits 0 answers the count only. Ties go by key."""
        yql = request.get("yql", "")
        document_type = re.search(r"from (\w+)", yql).group(1)
        where = yql.split(" where ", 1)[1]
        documents = {k.split("::", 1)[1]: dict(v) for k, v in self.documents.items() if k.startswith(document_type + "::")}

        def value(name: str) -> Any:
            return request[name]

        def split(text: str, word: str) -> list[str]:
            parts, depth, start, index = [], 0, 0, 0
            while index < len(text):
                if text[index] in "({":
                    depth += 1
                elif text[index] in ")}":
                    depth -= 1
                elif depth == 0 and text.startswith(word, index):
                    parts.append(text[start:index])
                    index += len(word)
                    start = index
                    continue
                index += 1
            return parts + [text[start:]]

        def bare(term: str) -> str:
            term = term.strip()
            while term.startswith("(") and term.endswith(")") and len(split(term[1:-1], "\0")) == 1 and \
                    _balanced(term[1:-1]):
                term = term[1:-1].strip()
            return term

        def test(fields: dict[str, Any], term: str) -> bool:
            term = bare(term)
            if term == "true":
                return True
            if len(split(term, " and ")) > 1:
                return all(test(fields, part) for part in split(term, " and "))
            if len(split(term, " or ")) > 1:
                return any(test(fields, part) for part in split(term, " or "))
            match = re.fullmatch(r"(\w+) (=|contains) @(\w+)", term)
            if match is None:
                return True  # nearestNeighbor and anything else this model does not evaluate
            stored = fields.get(match.group(1))
            return stored is not None and str(stored) == str(value(match.group(3))) if match.group(2) == "contains" \
                else stored is not None and float(stored) == float(value(match.group(3)))

        matched = [(key, fields) for key, fields in documents.items() if test(fields, where)]
        nearest = re.search(r"\{targetHits: (\d+)[^}]*\}nearestNeighbor\((\w+), vecdsl_q\)", yql)
        hits: list[dict[str, Any]] = []
        if nearest is not None:
            target, field = int(nearest.group(1)), nearest.group(2)
            query = request["input"]["query(vecdsl_q)"]
            scored = []
            for key, fields in matched:
                vector = fields.get(field)
                if vector is None:
                    continue
                if "euclidean" in self.files.get(f"schemas/{document_type}.sd", "") and "distance-metric: euclidean" in \
                        self.files[f"schemas/{document_type}.sd"]:
                    distance = math.sqrt(sum((a - b) ** 2 for a, b in zip(vector, query)))
                else:
                    norm = math.sqrt(sum(a * a for a in vector)) * math.sqrt(sum(b * b for b in query))
                    distance = math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(vector, query)) / norm)))
                scored.append((distance, key, fields))
            scored.sort(key=lambda item: (item[0], item[1]))
            matched_count = len(scored[:target])
            for distance, key, fields in scored[:target][:int(request.get("hits", 10))]:
                hits.append({"id": f"id:vecdsl:{document_type}::{key}", "relevance": 1 / (1 + distance),
                             "fields": {**fields, "matchfeatures": {f"distance(field,{field})": distance}}})
        else:
            matched_count = len(matched)
            for key, fields in sorted(matched, key=lambda item: item[0])[:int(request.get("hits", 10))]:
                hits.append({"id": f"id:vecdsl:{document_type}::{key}", "relevance": 0.0, "fields": fields})
        return {"root": {"fields": {"totalCount": matched_count}, "coverage": {"full": True}, "children": hits}}

    # ------------------------------------------------------------------------------------------------ container
    def _container(self, method: str, path: str, body: bytes) -> tuple[int, Any, str]:
        route = urlsplit(path).path
        if not self.files:
            return 503, {"message": "no application"}, "application/json"  # nothing listens before a deployment
        if route == "/status.html":
            return 200, "<html>OK</html>", "text/html"
        if route == "/ApplicationStatus":
            return 200, {"application": {"vespa": {"version": VERSION}}}, "application/json"
        if route == "/search/":
            request = json.loads(body or b"{}")
            self.queries.append(request)
            if self.answers_queries:
                return 200, self._evaluated(request), "application/json"
            types = self.types()
            match = re.search(r"from (\w+)", request.get("yql", ""))
            if match and match.group(1) in self.stale and " where true" not in request.get("yql", ""):
                return 500, {"root": {"errors": [{"code": 0, "summary": "Internal server error.",
                                                  "message": "attribute not found: title"}]}}, "application/json"
            if match and match.group(1) not in types:
                return 400, {"root": {"errors": [{"code": 4, "summary": "Invalid query parameter",
                                                  "message": f"Could not find document type '{match.group(1)}'"}]}}, \
                    "application/json"
            return 200, {"root": {"fields": {"totalCount": 0}, "coverage": {"full": True}}}, "application/json"
        whole = re.fullmatch(r"/document/v1/vecdsl/(\w+)/docid/?", route)
        if whole and method == "GET":  # a visit: pages of wantedDocumentCount documents with a continuation
            query = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
            keys = sorted(k for k in self.documents if k.startswith(whole.group(1) + "::"))
            start = int(query.get("continuation", "0"))
            size = int(query.get("wantedDocumentCount", "1000"))
            page = keys[start:start + size]
            answer = {"documents": [{"id": f"id:vecdsl:{k}", "fields": dict(self.documents[k])} for k in page],
                      "documentCount": len(page)}
            if start + size < len(keys):
                answer["continuation"] = str(start + size)
            self.visits += 1
            return 200, answer, "application/json"
        if whole and method == "DELETE":
            for key in [k for k in self.documents if k.startswith(whole.group(1) + "::")]:
                del self.documents[key]
            return 200, {"pathId": route}, "application/json"
        match = re.fullmatch(r"/document/v1/vecdsl/(\w+)/docid/(.+)", route)
        if match:
            key = f"{match.group(1)}::{match.group(2)}"
            if method == "GET":
                if key in self.documents:
                    return 200, {"id": f"id:vecdsl:{key}", "fields": self.documents[key]}, "application/json"
                return 404, {"id": f"id:vecdsl:{key}"}, "application/json"
            if method == "POST":
                self.documents[key] = json.loads(body or b"{}").get("fields", {})
                return 200, {"id": f"id:vecdsl:{key}"}, "application/json"
            if method == "PUT":  # a partial update: {"field": {"assign": value}}
                if key not in self.documents:
                    return 412, {"message": "condition not met"}, "application/json"
                for name, change in json.loads(body or b"{}").get("fields", {}).items():
                    self.documents[key][name] = change.get("assign") if isinstance(change, dict) else change
                return 200, {"id": f"id:vecdsl:{key}"}, "application/json"
            if method == "DELETE":
                self.documents.pop(key, None)
                return 200, {"id": f"id:vecdsl:{key}"}, "application/json"
        return 404, {"message": f"no route {method} {route}"}, "application/json"
