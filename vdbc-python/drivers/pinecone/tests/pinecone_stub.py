"""A stateful stub of the Pinecone API 2026-07 for offline runs of the generated programs: indexes, namespaces,
documents (upsert, fetch, list, update, delete, search by dense vector, sparse vector, BM25 text and query_string), filters,
configure, describe_index_stats, backups, schedules, models, integrated embedding, Inference embed and rerank. Every index gets its own port, so index hosts
work as in on Pinecone; the system chooses it (port 0), so an index never takes a port a client already holds for one of its
own connections (a fixed next port collided with the clients' ephemeral ports, the bind failed and the
request that created the index was closed without an answer). Every answer says Connection: close: the handlers
answer HTTP/1.0 and close the connection, and Java's HttpClient kept such a connection in its pool and sent the next
request on it after the stub had closed it ("HTTP/1.1 header parser received no bytes"). Writes return x-pinecone-request-lsn; searches return x-pinecone-max-indexed-lsn, which trails
the committed position by one step per search, so the runtimes' wait loops poll. List pages hold two ids, so every
listing pages. Filtered fetches see a namespace as it was STUB_FILTER_LAG seconds earlier (default 1.5; deletes at once),
as on Pinecone. A namespace, the default one included, exists only after a write to it or its
creation, and deleting from a missing namespace answers 404, as on Pinecone. Euclidean scores are squared distances, as on Pinecone.
query_string (MAPPING.md note 41): field qualifiers, groups, AND/OR/NOT, + and -, boosts ^N, phrases with slop ~N
(in-order gaps), phrase prefixes "..."* (the last term expands to the first 50 matching terms), fuzzy terms ~ and ~N
(Levenshtein distance; automatic distance 0 under 4 characters, 1 for 4 to 7, 2 from 8; above 2 is a 400), regular
expressions /pattern/ on tokens; exact matches score twice a fuzzy match. Sparse vectors score by dot product over shared
indices, and only documents that share an index are returned (note 42; measured behavior unknown). An index with embed or
sparse_embed fields takes at most 96 documents per upsert or update and requires the embed field on every upserted document.
STAND-INS, not model output: embed and Inference embed use a hashed bag of words (one dimension per token, md5 modulo the
dimension), sparse_embed a hashed term count, and rerank the share of query tokens found in the rank field. They check request
shapes and the runtimes' control flow; the cloud's scores and orders differ.
Usage: pinecone_stub.py <control port>"""
import json
import copy
import hashlib
import math
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

LOCK = threading.RLock()
INDEXES = {}
BACKUPS = {}
SCHEDULES = {}
CONTROL_PORT = int(sys.argv[1])
COUNTER = [0]
PAGE = 2
FILTER_LAG = float(os.environ.get("STUB_FILTER_LAG", "1.5"))
REQUEST_LOG = os.environ.get("STUB_REQUEST_LOG")
EMBEDDED_BATCH = 96
MODELS = {"llama-text-embed-v2": ("embed", 1024), "multilingual-e5-large": ("embed", 1024), "pinecone-sparse-english-v0": ("embed", None),
          "bge-reranker-v2-m3": ("rerank", None), "cohere-rerank-4-fast": ("rerank", None)}


def record(plane, method, path, query, body, version):
    """Appends a request to STUB_REQUEST_LOG, for replay_prism.py."""
    if REQUEST_LOG:
        with open(REQUEST_LOG, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"plane": plane, "method": method, "path": path, "query": query, "body": body,
                                     "version": version}) + "\n")


def new_id(prefix):
    COUNTER[0] += 1
    return f"{prefix}-{COUNTER[0]}"


class Index:
    def __init__(self, name, schema, deployment, tags, protection):
        self.name, self.schema, self.tags, self.protection = name, schema, dict(tags or {}), protection or "disabled"
        self.deployment = {"deployment_type": "managed", **{k: v for k, v in deployment.items() if k != "deployment_type"}}
        self.embedded = {n: c for n, c in schema.items() if c.get("type") == "string" and ("embed" in c or "sparse_embed" in c)}
        self.namespaces = {}
        self.views = {}
        self.lsn = 0
        self.indexed = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def model(self):
        return {"name": self.name, "host": f"http://127.0.0.1:{self.port}", "status": {"ready": True, "state": "Ready"},
                "deployment": self.deployment, "schema": {"fields": stored_schema(self.schema)}, "deletion_protection": self.protection,
                "tags": self.tags or None}


def stored_schema(fields):
    result = {}
    for name, config in fields.items():
        entry = dict(config)
        if entry.get("type") == "string":
            entry["full_text_search"] = {"language": "en", "stemming": False, "stop_words": False, **(entry.get("full_text_search") or {})}
            entry["lowercase"] = True
            entry["max_term_len"] = 40
            if "embed" in entry:
                model = entry["embed"].get("model", "llama-text-embed-v2")
                entry["embed"] = {"model": model, "dimension": entry["embed"].get("dimension", MODELS[model][1]),
                                  "metric": entry["embed"].get("metric", "cosine"), "write_parameters": {}, "read_parameters": {}}
            if "sparse_embed" in entry:
                entry["sparse_embed"] = {"model": entry["sparse_embed"].get("model", "pinecone-sparse-english-v0"), "write_parameters": {},
                                         "read_parameters": {}}
            entry["store_text"] = True
        result[name] = entry
    return result


TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text):
    return TOKEN.findall(str(text).lower())


def text_fields(index):
    return [n for n, c in index.schema.items() if c.get("type") == "string"]


def matches(doc, clause, index):
    for key, condition in clause.items():
        if key == "$and":
            if not all(matches(doc, part, index) for part in condition):
                return False
            continue
        if key == "$or":
            if not any(matches(doc, part, index) for part in condition):
                return False
            continue
        if not field_matches(doc.get(key), condition, key in text_fields(index)):
            return False
    return True


def field_matches(value, condition, searched):
    for op, operand in condition.items():
        values = value if isinstance(value, list) else ([] if value is None else [value])
        if op == "$not":
            ok = not field_matches(value, operand, searched)
        elif op == "$exists":
            ok = (value is not None) == operand
        elif op == "$eq":
            ok = any(v == operand for v in values)
        elif op == "$ne":
            ok = not any(v == operand for v in values)
        elif op == "$in":
            ok = any(v in operand for v in values)
        elif op == "$nin":
            ok = not any(v in operand for v in values)
        elif op in ("$gt", "$gte", "$lt", "$lte"):
            compare = {"$gt": lambda a: a > operand, "$gte": lambda a: a >= operand, "$lt": lambda a: a < operand, "$lte": lambda a: a <= operand}[op]
            ok = any(isinstance(v, (int, float)) and not isinstance(v, bool) and compare(v) for v in values)
        elif op in ("$match_any", "$match_all", "$match_phrase"):
            if not searched:
                raise ValueError(f"{op} on a metadata field")
            have, want = tokens(value or ""), tokens(operand)
            if op == "$match_any":
                ok = any(t in have for t in want)
            elif op == "$match_all":
                ok = all(t in have for t in want)
            else:
                ok = any(have[i:i + len(want)] == want for i in range(len(have) - len(want) + 1))
        else:
            raise ValueError(f"unknown operator {op}")
        if not ok:
            return False
    return True


def similarity(metric, a, b):
    if metric == "euclidean":
        return sum((x - y) ** 2 for x, y in zip(a, b))
    dot = sum(x * y for x, y in zip(a, b))
    if metric == "dotproduct":
        return dot
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def bm25(docs, fields, query):
    terms = tokens(query)
    corpus = {doc_id: [t for f in fields for t in tokens(doc.get(f) or "")] for doc_id, doc in docs.items()}
    average = sum(len(v) for v in corpus.values()) / max(len(corpus), 1)
    scores = {}
    for doc_id, words in corpus.items():
        score = 0.0
        for term in terms:
            frequency = words.count(term)
            if not frequency:
                continue
            containing = sum(1 for w in corpus.values() if term in w)
            idf = math.log(1 + (len(corpus) - containing + 0.5) / (containing + 0.5))
            score += idf * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * len(words) / average))
        if score > 0:
            scores[doc_id] = score
    return scores


QUERY_TOKEN = re.compile(r'\s+|(?P<open>\()|(?P<close>\))(?P<boost>\^[^\s()]+)?|(?P<regex>/[^/]*/)'
                         r'|(?P<phrase>"[^"]*")(?P<prefix>\*)?(?P<slop>~\d+)?(?P<pboost>\^[^\s()]+)?'
                         r'|(?P<field>[A-Za-z_][A-Za-z0-9_]*):|(?P<word>[^\s()"]+)')


def lex(query):
    position, items = 0, []
    while position < len(query):
        m = QUERY_TOKEN.match(query, position)
        if m is None or m.end() == position:
            raise ValueError(f"query_string syntax error at {position}: {query!r}")
        position = m.end()
        if m.group(0).strip():
            items.append(m)
    return items


def boost_of(text):
    if text is None:
        return 1.0
    if not re.fullmatch(r"\^\d+(\.\d+)?", text):
        raise ValueError(f"invalid boost {text}")
    return float(text[1:])


def edits(a, b):
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


class QueryString:
    """Pinecone query_string as documented on the query-syntax page (MAPPING note 41), scored with the stub's BM25."""

    def __init__(self, docs, fields, query):
        self.docs, self.fields, self.items, self.at = docs, fields, lex(query), 0
        self.words = {d: {f: tokens(doc.get(f) or "") for f in fields} for d, doc in docs.items()}
        self.average = sum(len(w) for per in self.words.values() for w in per.values()) / max(1, len(docs) * len(fields))

    def scores(self):
        node = self.sequence(None)
        if self.at < len(self.items):
            raise ValueError("unbalanced parentheses in query_string")
        return {d: s for d in self.docs if (s := node(d)) is not None and s > 0}

    def idf(self, field, token):
        containing = sum(1 for per in self.words.values() if token in per[field])
        return math.log(1 + (len(self.docs) - containing + 0.5) / (containing + 0.5))

    def bm25(self, doc, field, token, weight=1.0):
        words = self.words[doc][field]
        frequency = words.count(token)
        if not frequency:
            return 0.0
        return weight * self.idf(field, token) * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * len(words) / max(self.average, 1e-9)))

    def sequence(self, field):
        clauses = []
        pending = None
        while self.at < len(self.items) and not self.items[self.at].group("close"):
            item = self.items[self.at]
            word = item.group("word")
            if word in ("AND", "OR", "NOT"):
                pending = word
                self.at += 1
                if word == "AND" and clauses:
                    clauses[-1] = ("+", clauses[-1][1])
                continue
            sign = None
            if word is not None and word[0] in "+-" and len(word) > 1:
                sign = word[0]
            node = self.clause(field)
            if pending == "AND":
                sign = "+"
            elif pending == "NOT":
                sign = "-"
            clauses.append((sign, node))
            pending = None
        required = [node for sign, node in clauses if sign == "+"]
        excluded = [node for sign, node in clauses if sign == "-"]
        optional = [node for sign, node in clauses if sign is None]

        def evaluate(doc):
            total = 0.0
            for node in required:
                score = node(doc)
                if score is None:
                    return None
                total += score
            if any(node(doc) is not None for node in excluded):
                return None
            matched = [score for node in optional if (score := node(doc)) is not None]
            if not required and not matched:
                return None
            return total + sum(matched)
        return evaluate

    def clause(self, field):
        item = self.items[self.at]
        self.at += 1
        if item.group("field"):
            return self.clause(item.group("field"))
        if item.group("open"):
            inner = self.sequence(field)
            if self.at >= len(self.items) or not self.items[self.at].group("close"):
                raise ValueError("unbalanced parentheses in query_string")
            weight = boost_of(self.items[self.at].group("boost"))
            self.at += 1
            return lambda doc: None if (score := inner(doc)) is None else score * weight
        targets = [field] if field else self.fields
        if item.group("regex"):
            pattern = re.compile(item.group("regex")[1:-1])
            return self.matcher(targets, lambda token: pattern.fullmatch(token) is not None, 1.0)
        if item.group("phrase"):
            return self.phrase(targets, tokens(item.group("phrase")), bool(item.group("prefix")),
                               int(item.group("slop")[1:]) if item.group("slop") else 0, boost_of(item.group("pboost")))
        word = item.group("word").lstrip("+-")
        weight = 1.0
        if "^" in word:
            word, raw = word.split("^", 1)
            weight = boost_of("^" + raw)
        distance = 0
        if "~" in word:
            word, raw = word.split("~", 1)
            distance = int(raw) if raw else (0 if len(word) < 4 else 1 if len(word) < 8 else 2)
            if distance > 2:
                raise ValueError(f"fuzzy distance {distance} above 2")
        if word.endswith("*"):
            return lambda doc: None
        term = word.lower()
        if distance == 0:
            return self.matcher(targets, lambda token: token == term, weight)
        return self.matcher(targets, lambda token: edits(token, term) <= distance, weight, exact=term)

    def matcher(self, targets, accept, weight, exact=None):
        def evaluate(doc):
            total, found = 0.0, False
            for field in targets:
                for token in set(self.words[doc][field]):
                    if accept(token):
                        found = True
                        total += self.bm25(doc, field, token, weight if exact is None or token == exact else weight / 2)
            return total if found else None
        return evaluate

    def phrase(self, targets, terms, prefix, slop, weight):
        expansions = None
        if prefix:
            if len(terms) < 2:
                return lambda doc: None
            vocabulary = sorted({t for per in self.words.values() for f in targets for t in per[f] if t.startswith(terms[-1])})
            expansions = set(vocabulary[:50])

        def at(words, start):
            position, gaps = start, 0
            for index, term in enumerate(terms[1:], 1):
                last = index == len(terms) - 1
                nxt = next((p for p in range(position + 1, len(words))
                            if (words[p] in expansions if prefix and last else words[p] == term)), None)
                if nxt is None:
                    return False
                gaps += nxt - position - 1
                position = nxt
            return gaps <= slop

        def evaluate(doc):
            total, found = 0.0, False
            for field in targets:
                words = self.words[doc][field]
                if any(words[i] == terms[0] and (len(terms) == 1 or at(words, i)) for i in range(len(words))):
                    found = True
                    total += sum(self.bm25(doc, field, t, weight) for t in terms if t in words)
            return total if found else None
        return evaluate


def query_string(docs, fields, query):
    return QueryString(docs, fields, query).scores()


def stand_in_dense(text, dimension):
    """STAND-IN for a hosted dense model: a hashed bag of words."""
    vector = [0.0] * dimension
    for token in tokens(text):
        vector[int(hashlib.md5(token.encode()).hexdigest(), 16) % dimension] += 1.0
    return vector


def stand_in_sparse(text):
    """STAND-IN for a hosted sparse model: hashed term counts."""
    weights = {}
    for token in tokens(text):
        index = int(hashlib.md5(token.encode()).hexdigest(), 16) % 4294967296
        weights[index] = weights.get(index, 0.0) + 1.0
    return weights


def sparse_dot(stored, query):
    weights = dict(zip(stored.get("indices", []), stored.get("values", [])))
    shared = [i for i in query if i in weights]
    return sum(weights[i] * query[i] for i in shared) if shared else None


def make_handler(index):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body=None, headers=None):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for key, value in (headers or {}).items():
                self.send_header(key, str(value))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")  # see the module text
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else {}

        def handle_any(self):
            parts = urlsplit(self.path)
            try:
                with LOCK:
                    if INDEXES.get(index.name) is not index:
                        return self.reply(404, {"error": {"message": "index not found"}})
                    payload = self.body()
                    record("data", self.command, parts.path, parts.query, payload if int(self.headers.get("Content-Length") or 0) else None,
                           self.headers.get("X-Pinecone-Api-Version"))
                    status, body, headers = route_data(index, self.command, parts.path, parse_qs(parts.query), payload)
                self.reply(status, body, headers)
            except ValueError as error:
                self.reply(400, {"error": {"code": "INVALID_ARGUMENT", "message": str(error)}})

        do_GET = do_POST = do_DELETE = do_PATCH = handle_any
    return Handler


def page(items, token, limit):
    start = int(token or 0)
    chunk = items[start:start + limit]
    result = {"pagination": {"next": str(start + limit)}} if start + limit < len(items) else {}
    return chunk, result


def route_data(index, method, path, query, body):
    lsn_headers = {}

    def write():
        index.lsn += 1
        lsn_headers["x-pinecone-request-lsn"] = index.lsn
        index.views.setdefault(ns, []).append((time.monotonic(), copy.deepcopy(docs)))

    def filtered_view(ns, docs):
        moment = time.monotonic() - FILTER_LAG
        seen = {}
        for written, state in index.views.get(ns, []):
            if written <= moment:
                seen = state
        return {i: d for i, d in seen.items() if i in docs}

    m = re.fullmatch(r"/namespaces/([^/]+)/documents/(\w+)", path)
    if m:
        ns, op = unquote(m.group(1)), m.group(2)
        docs = index.namespaces.get(ns)
        if docs is None:
            if op in ("upsert",):
                docs = index.namespaces.setdefault(ns, {})
            elif op in ("fetch", "list", "search"):
                docs = {}
            else:
                return 404, {"error": {"message": f"namespace {ns} not found"}}, {}
        usage = {"read_units": 1}
        if op in ("upsert", "update") and index.embedded and len(body.get("documents") or []) > EMBEDDED_BATCH:
            raise ValueError(f"an index that embeds a field accepts at most {EMBEDDED_BATCH} documents per request")
        if op == "upsert":
            for doc in body["documents"]:
                missing = [n for n, c in index.embedded.items() if "embed" in c and not isinstance(doc.get(n), str)]
                if missing:
                    raise ValueError(f"document {doc.get('_id')} lacks the embed field {missing[0]}")
            for doc in body["documents"]:
                docs[doc["_id"]] = {k: v for k, v in doc.items() if k != "_id"}
            write()
            return 202, {"upserted_count": len(body["documents"]), "usage": {"embed_total_tokens": 0}}, lsn_headers
        if op == "fetch":
            include = body.get("include_fields")
            if "ids" in body:
                selected = [i for i in body["ids"] if i in docs]
                extra = {}
            else:
                selected, extra = page(sorted(i for i, d in filtered_view(ns, docs).items() if matches(d, body["filter"], index)), body.get("pagination_token"),
                                       min(body.get("limit", 100), PAGE))
            found = {i: {"_id": i, **{k: v for k, v in docs[i].items() if not include or include == ["*"] or k in include}} for i in selected}
            return 200, {"documents": found, "namespace": ns, "usage": usage, **extra}, {}
        if op == "list":
            ids = sorted(i for i in docs if i.startswith(body.get("prefix", "")))
            chunk, extra = page(ids, body.get("pagination_token"), min(body.get("limit", 100), PAGE))
            return 200, {"documents": [{"_id": i} for i in chunk], "namespace": ns, "usage": usage, **extra}, {}
        if op == "update":
            if "filter" in body:
                raise ValueError("the stub supports updates by id only")
            for patch in body["documents"]:
                doc = docs.get(patch["_id"])
                if doc is None:
                    continue
                for key, value in patch.items():
                    if key not in ("_id", "_remove_fields"):
                        doc[key] = value
                for key in patch.get("_remove_fields", []):
                    doc.pop(key, None)
            write()
            return 202, {"usage": {"embed_total_tokens": 0}}, lsn_headers
        if op == "delete":
            if body.get("delete_all"):
                docs.clear()
            elif "ids" in body:
                for i in body["ids"]:
                    docs.pop(i, None)
            else:
                raise ValueError("the stub supports deletes by id or delete_all")
            write()
            return 202, {}, lsn_headers
        if op == "search":
            pool = {i: d for i, d in docs.items() if body.get("filter") is None or matches(d, body["filter"], index)}
            clause = body["score_by"][0]
            if clause["type"] == "dense_vector":
                field = clause.get("field") or clause["fields"][0]
                metric = index.schema[field]["metric"]
                scored = {i: similarity(metric, d[field], clause["values"]) for i, d in pool.items() if d.get(field) is not None}
                order = sorted(scored, key=lambda i: (scored[i] if metric == "euclidean" else -scored[i], i))
            elif clause["type"] == "text":
                scored = bm25(pool, clause.get("fields") or [clause["field"]], clause["query"])
                order = sorted(scored, key=lambda i: (-scored[i], i))
            elif clause["type"] == "query_string":
                scored = query_string(pool, text_fields(index), clause["query"])
                order = sorted(scored, key=lambda i: (-scored[i], i))
            elif clause["type"] == "sparse_vector":
                field = clause.get("field") or clause["fields"][0]
                if index.schema.get(field, {}).get("type") != "sparse_vector":
                    raise ValueError(f"{field} is not a sparse_vector field")
                wanted = dict(zip(clause["sparse_values"]["indices"], clause["sparse_values"]["values"]))
                scored = {i: s for i, d in pool.items() if d.get(field) is not None and (s := sparse_dot(d[field], wanted)) is not None}
                order = sorted(scored, key=lambda i: (-scored[i], i))
            elif clause["type"] in ("embed", "sparse_embed"):
                field = clause.get("field") or clause["fields"][0]
                config = stored_schema(index.schema)[field].get(clause["type"])
                if config is None:
                    raise ValueError(f"{field} does not declare {clause['type']}")
                if clause["type"] == "embed":
                    wanted = stand_in_dense(clause["query"], config["dimension"])
                    scored = {i: similarity(config["metric"], stand_in_dense(d[field], config["dimension"]), wanted)
                              for i, d in pool.items() if isinstance(d.get(field), str) and any(stand_in_dense(d[field], config["dimension"]))}
                    order = sorted(scored, key=lambda i: (scored[i] if config["metric"] == "euclidean" else -scored[i], i))
                else:
                    wanted = stand_in_sparse(clause["query"])
                    scored = {}
                    for i, d in pool.items():
                        weights = stand_in_sparse(d.get(field) or "")
                        score = sparse_dot({"indices": list(weights), "values": list(weights.values())}, wanted)
                        if score is not None:
                            scored[i] = score
                    order = sorted(scored, key=lambda i: (-scored[i], i))
            else:
                raise ValueError("unsupported scoring")
            include = body.get("include_fields") or []
            hits = [{"_id": i, "_score": scored[i], **{k: v for k, v in docs[i].items() if include == ["*"] or k in include}}
                    for i in order[:body["top_k"]]]
            index.indexed = min(index.lsn, index.indexed + 1)
            return 200, {"matches": hits, "namespace": ns, "usage": usage}, {"x-pinecone-max-indexed-lsn": index.indexed}
    if path == "/namespaces" and method == "POST":
        if body["name"] in index.namespaces and body["name"] != "__default__":
            return 409, {"error": {"message": "exists"}}, {}
        index.namespaces[body["name"]] = {}
        return 200, {"name": body["name"], "record_count": "0"}, {}
    if path == "/namespaces" and method == "GET":
        names = sorted(n for n, d in index.namespaces.items() if n != "__default__" or d)
        chunk, extra = page(names, (query.get("paginationToken") or [None])[0], PAGE)
        return 200, {"namespaces": [{"name": n, "record_count": str(len(index.namespaces[n]))} for n in chunk], **extra}, {}
    m = re.fullmatch(r"/namespaces/([^/]+)", path)
    if m:
        ns = unquote(m.group(1))
        if ns not in index.namespaces:
            return 404, {"error": {"message": "namespace not found"}}, {}
        if method == "DELETE":
            del index.namespaces[ns]
            return 200, {}, {}
        return 200, {"name": ns, "record_count": str(len(index.namespaces[ns]))}, {}
    if path == "/describe_index_stats":
        counts = {n: {"vectorCount": len(d)} for n, d in index.namespaces.items() if d}
        return 200, {"namespaces": counts, "totalVectorCount": sum(c["vectorCount"] for c in counts.values()), "indexFullness": 0}, {}
    return 404, {"error": {"message": f"no route {method} {path}"}}, {}


class Control(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")  # see the module text
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        parts = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        with LOCK:
            record("control", self.command, parts.path, parts.query, body if length else None, self.headers.get("X-Pinecone-Api-Version"))
            status, result = route_control(self.command, parts.path, body)
        self.reply(status, result)

    do_GET = do_POST = do_DELETE = do_PATCH = handle_any


def route_control(method, path, body):
    if path == "/indexes" and method == "GET":
        return 200, {"indexes": [i.model() for i in INDEXES.values()]}
    if path == "/indexes" and method == "POST":
        if body["name"] in INDEXES:
            return 409, {"error": {"code": "ALREADY_EXISTS", "message": "index exists"}}
        INDEXES[body["name"]] = Index(body["name"], body["schema"]["fields"], body.get("deployment") or {"cloud": "aws", "region": "us-east-1"},
                                      body.get("tags"), body.get("deletion_protection"))
        return 201, INDEXES[body["name"]].model()
    m = re.fullmatch(r"/indexes/([^/]+)", path)
    if m:
        index = INDEXES.get(unquote(m.group(1)))
        if index is None:
            return 404, {"error": {"code": "NOT_FOUND", "message": "index not found"}}
        if method == "DELETE":
            if index.protection == "enabled":
                return 403, {"error": {"code": "FORBIDDEN", "message": "deletion protection is enabled"}}
            del INDEXES[index.name]
            index.server.shutdown()
            return 202, None
        if method == "PATCH":
            for key, value in (body.get("tags") or {}).items():
                if value == "":
                    index.tags.pop(key, None)
                else:
                    index.tags[key] = value
            if "deletion_protection" in body:
                index.protection = body["deletion_protection"]
            return 200, index.model()
        return 200, index.model()
    m = re.fullmatch(r"/indexes/([^/]+)/backups", path)
    if m:
        index = INDEXES.get(unquote(m.group(1)))
        if method == "POST":
            backup = {"backup_id": new_id("backup"), "source_index_name": index.name, "source_index_id": index.name, "name": body.get("name"),
                      "description": body.get("description"), "status": "Ready", "cloud": "aws", "region": "us-east-1",
                      "created_at": f"2026-11-12T00:00:{COUNTER[0]:02d}Z", "snapshot": json.loads(json.dumps({"schema": index.schema, "namespaces": index.namespaces}))}
            BACKUPS[backup["backup_id"]] = backup
            return 201, public(backup)
        return 200, {"data": [public(b) for b in BACKUPS.values() if b["source_index_name"] == index.name]}
    if path == "/backups":
        return 200, {"data": [public(b) for b in BACKUPS.values()]}
    m = re.fullmatch(r"/backups/([^/]+)(/create-index)?", path)
    if m:
        backup = BACKUPS.get(unquote(m.group(1)))
        if backup is None:
            return 404, {"error": {"message": "backup not found"}}
        if m.group(2):
            restored = Index(body["name"], backup["snapshot"]["schema"], {"cloud": "aws", "region": "us-east-1"}, None, None)
            restored.namespaces = json.loads(json.dumps(backup["snapshot"]["namespaces"]))
            INDEXES[body["name"]] = restored
            return 202, {"restore_job_id": new_id("restore"), "index_id": body["name"]}
        if method == "DELETE":
            del BACKUPS[backup["backup_id"]]
            return 202, None
        return 200, public(backup)
    if re.fullmatch(r"/restore-jobs/[^/]+", path):
        return 200, {"restore_job_id": path.rsplit("/", 1)[1], "status": "Completed", "backup_id": "x", "target_index_name": "x",
                     "target_index_id": "x", "created_at": "2026-11-12T00:00:00Z"}
    m = re.fullmatch(r"/indexes/([^/]+)/backup-schedules", path)
    if m:
        name = unquote(m.group(1))
        if method == "POST":
            schedule = {"schedule_id": new_id("schedule"), "name": body["name"], "index_id": name, "project_id": "p", "schedule_type": "time-based",
                        "frequency": body["schedule"]["frequency"], "retention_expire_after_days": body["retention"]["expire_after_days"],
                        "enabled": True, "next_scheduled_run": "2026-11-13T00:00:00Z", "created_at": "2026-11-12T00:00:00Z"}
            SCHEDULES[schedule["schedule_id"]] = schedule
            return 201, schedule
        return 200, {"data": [s for s in SCHEDULES.values() if s["index_id"] == name]}
    m = re.fullmatch(r"/backup-schedules/([^/]+)", path)
    if m and method == "DELETE":
        SCHEDULES.pop(unquote(m.group(1)), None)
        return 202, None
    m = re.fullmatch(r"/models/([^/]+)", path)
    if m:
        model = unquote(m.group(1))
        if model not in MODELS:
            return 404, {"error": {"message": "model not found"}}
        return 200, {"model": model, "type": MODELS[model][0], "short_description": "stub", "supported_parameters": []}
    if path == "/embed" and method == "POST":
        model = body["model"]
        if MODELS.get(model, ("",))[0] != "embed":
            return 400, {"error": {"code": "INVALID_ARGUMENT", "message": f"unknown embedding model {model}"}}
        if MODELS[model][1] is None:
            data = []
            for item in body["inputs"]:
                weights = stand_in_sparse(item["text"])
                data.append({"vector_type": "sparse", "sparse_indices": list(weights), "sparse_values": list(weights.values())})
        else:
            dimension = int((body.get("parameters") or {}).get("dimension", MODELS[model][1]))
            data = [{"vector_type": "dense", "values": stand_in_dense(item["text"], dimension)} for item in body["inputs"]]
        return 200, {"model": model, "vector_type": data[0]["vector_type"] if data else "dense", "data": data, "usage": {"total_tokens": 1}}
    if path == "/rerank" and method == "POST":
        if MODELS.get(body.get("model"), ("",))[0] != "rerank":
            return 400, {"error": {"code": "INVALID_ARGUMENT", "message": f"unknown reranking model {body.get('model')}"}}
        fields = body.get("rank_fields") or ["text"]
        if body["model"] == "bge-reranker-v2-m3" and len(fields) != 1:
            return 400, {"error": {"code": "INVALID_ARGUMENT", "message": "bge-reranker-v2-m3 takes one rank field"}}
        wanted = set(tokens(body["query"]))
        ranking = []
        for position, document in enumerate(body["documents"]):
            if fields[0] not in document:
                return 400, {"error": {"code": "INVALID_ARGUMENT", "message": f"document {position} lacks rank field {fields[0]}"}}
            have = set(tokens(document[fields[0]]))
            ranking.append({"index": position, "score": len(wanted & have) / max(1, len(wanted))})
        ranking.sort(key=lambda item: (-item["score"], item["index"]))
        ranking = ranking[:int(body.get("top_n", len(ranking)))]
        return 200, {"model": body["model"], "data": ranking, "usage": {"rerank_units": 1}}
    return 404, {"error": {"message": f"no route {method} {path}"}}


def public(backup):
    return {k: v for k, v in backup.items() if k != "snapshot"}


server = ThreadingHTTPServer(("127.0.0.1", CONTROL_PORT), Control)
server.serve_forever()
