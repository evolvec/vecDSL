#!/usr/bin/env python3
"""Record vdbc-tck/expected/<sample>/<target>/results.json by running the sample's generated program against a vendor.

The generated program runs standalone, not through VDBC: `vecdsl gen` writes it, a fresh Python process imports it
with its own generated runtime library, and calls the generated method of every statement in the order of its `run`
function, with the parameter defaults that `run` sets. The values are normalized here, independently of the VDBC core,
to the form of expected/README.md, "results.json". See vdbc-tck/ADAPTER.md for the steps the file carries.

Usage:
  python vdbc-tck/tools/record_results.py --sample duckdb_demo --target duckdb --host python \\
      --url vecdsl:duckdb::memory: [--out vdbc-tck/expected] [--jar vecdsl-cli/target/vecdsl-cli.jar]
  python vdbc-tck/tools/record_results.py --target qdrant --url vecdsl:qdrant:http://localhost:6333 [--engine TEXT]
  python vdbc-tck/tools/record_results.py --target pgvector --url vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl
  python vdbc-tck/tools/record_results.py --target milvus --url "vecdsl:milvus:lite:{tmp}/tck.db"
  python vdbc-tck/tools/record_results.py --target milvus --url vecdsl:milvus:http://localhost:19530
  python vdbc-tck/tools/record_results.py --target elasticsearch --url vecdsl:elasticsearch:http://127.0.0.1:9200
  python vdbc-tck/tools/record_results.py --target chroma --url vecdsl:chroma:http://127.0.0.1:8000
  python vdbc-tck/tools/record_results.py --target weaviate --url vecdsl:weaviate:http://127.0.0.1:8080
  python vdbc-tck/tools/record_results.py --target opensearch --url vecdsl:opensearch:http://127.0.0.1:9201
  python vdbc-tck/tools/record_results.py --target redis --url vecdsl:redis:redis://127.0.0.1:6379
  python vdbc-tck/tools/record_results.py --target mongodb --url "vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true"
  python vdbc-tck/tools/record_results.py --target vespa --url vecdsl:vespa:http://127.0.0.1:8090 --repeat 3
  python vdbc-tck/tools/record_results.py --target oracledb --url vecdsl:oracledb:127.0.0.1:1521/FREEPDB1 --repeat 3
  python vdbc-tck/tools/record_results.py --target pinecone --url vecdsl:pinecone:https://api.pinecone.io --repeat 3

Without `--sample` the recorder records the target's own samples and every other sample whose statements, apart
from its connection statement, have no unsupported construct on the target (the samples' explain.json in
expected/), and reports each sample it could not record; `--host` defaults to python.

`--url` may contain `{tmp}`, a fresh empty folder of the recording; the file keeps the placeholder, and the adapter
replaces it with a fresh folder of the case (ADAPTER.md, "Results cases"). Only the Python host is filled.

Server targets (Qdrant, pgvector, Milvus, Elasticsearch, Chroma, Weaviate, OpenSearch, Redis, MongoDB, Vespa): the file's
`connect` step is
`{connection}`, so a case runs against the server of the TCK run's `--url`, and `connection` keeps the recorded URL.
Credentials come from `VECDSL_QDRANT_API_KEY`, `VECDSL_PGVECTOR_PASSWORD`, `VECDSL_MILVUS_TOKEN`,
`VECDSL_ELASTICSEARCH_PASSWORD` (or `VECDSL_ELASTICSEARCH_API_KEY`), `VECDSL_WEAVIATE_API_KEY`, the OpenSearch, Redis and
MongoDB users and passwords and `VECDSL_VESPA_TOKEN`, which the recorder passes to the generated program (no other
VECDSL_ variable); Weaviate's gRPC port is `VECDSL_WEAVIATE_GRPC_PORT` (default 50051), Vespa's config server
`VECDSL_VESPA_CONFIG_URL` (default the URL's host with port 19071), passed as the program's `config_url`. The generated Chroma programs send no token (the open-source server has none), so a Chroma server
behind a token cannot be recorded. After
a recording on a server, what the program created is dropped (tcklib/servers.py). `recorded.engine` says which engine
ran the program: `qdrant-client local mode` for `vecdsl:qdrant::memory:` and `vecdsl:qdrant:local:<folder>`, `Milvus
Lite` for `vecdsl:milvus:lite:<file.db>`, else what `--engine` says (default `server`); `recorded.server` is the
server's version (Qdrant `GET /`, PostgreSQL `server_version` and the pgvector extension's version, Milvus
`get_server_version()`, Elasticsearch `GET /`, Chroma `GET /api/v2/version` (the server's API version: "1.0.0" for
Chroma 1.5.9), Weaviate `GET /v1/meta`, OpenSearch `GET /`, Redis `INFO server` and the Query Engine's module version,
MongoDB `buildInfo`, Vespa `/ApplicationStatus` of the config server), or null for an embedded engine.

A generated module may hold more than one Python file: the program, its runtime (`vecdsl_<target>_runtime.py`) and the
shared result-shape module (`vecdsl_shapes.py`, OpenSearch and MongoDB). The program file is the one that is neither.

`--repeat N` records each sample N times against the same server (the reset runs between them) and compares the
recordings statement by statement (D27): when they differ only in which rows of the last run of equal
canonical score a ROWS statement returns, with the same scores and the same count, a statement rule `"compare":
"tieAtCut"` naming the statement (target, sample, index, label) is added to vdbc-tck/volatility.json (D34; with
`--out` other than the kit's expected folder, to `<out>/volatility.json`, a copy of the model) and the differing
recordings are kept beside the file as `results.run<i>.json` evidence (not part of the kit); any other difference is
reported as a difference between runs (a timing or visibility problem, D26, to be fixed before the file is committed).
The file written is the first recording. The multiset rules of D28 (`multiset`, `multisetAtCut`; SPEC 6.6, item 7)
are not added by the recorder: three recordings of one day can agree while the target's scores move later (segment
merges, quantized vectors), so they are added to volatility.json by hand for a statement whose scores differed between
TCK runs, with those runs as evidence; `--repeat` compares such a statement's recordings the way the TCK compares it,
so a moving score is not reported. A recording carries no mark of its own (D34): a rule stays valid while a statement
with its index and label exists (tcklib/tests/test_volatility.py fails on a stale rule, which a human then moves or
drops).

Rules the recorder applies (and VDBC must reproduce):

1. The sample's targets line is replaced by `targets [ <target> ]` (removed for duckdb), as for G3-2.
2. A connection statement (`create connection`) is never called: its entry is SKIPPED with the reason of SPEC 6.3,
   item 10 (D12). Every other statement's generated method is called.
3. The generated program runs in `<fixture>/python`, where `<fixture>` holds the files of the generator's
   `environment/` folder (the programs read `file://../books.jsonl` and siblings relative to the working directory) and a
   file the sample imports that only its own vendor's folder has;
   a program that reads a file gets a `fixture` step, so VDBC runs it the same way.
4. Hits: the key is the row's key field (DuckDB and pgvector: the collection's primary key field; LanceDB: `id`,
   under which the LanceDB runtime puts every key; Qdrant, Milvus, Chroma and Weaviate: `id` for a hit of a statement
   with a score, the key field for a record of get, scroll and sample; Elasticsearch: the key field); `score` is taken
   out of the row for a
   statement whose IR node has a `$norm.score`; on Elasticsearch, OpenSearch, Vespa, Oracle and Milvus `highlight` and `explanation`
   (on Weaviate `explanation`), on
   MongoDB `highlights` (or the shared module's `highlight`) and `explanation`, are taken out when the statement asks
   for them (they are not fields under VDBC either);
   with `with-vectors` the vector fields are not fields; grouped hits are listed group by group; `{hits, total,
   aggregations}` contributes its hits.
5. Scores: the canonical similarity as a string rounded to 6 fraction digits from its exact binary value, half to even.
6. COUNT: `counts` is the runtime's map, `count` its first value. VALUE: the value. DONE: `applied` is the runtime's
   boolean `applied` when it reports one, else null. BATCH: one entry per item, in the kind of its query or step.
7. Random choices (server targets and LanceDB): a `sample` without `method first` and a `distance-matrix` choose records
   at random (PostgreSQL `ORDER BY random()`, Qdrant's random sample, LanceDB's, Chroma's and Weaviate's random sample
   in the runtime), so their rows or value are not reproducible. Which statements on which targets is the `random`
   section of vdbc-tck/volatility.json (D34), which the recorder and the TCK read alike. Their entry carries `size` (the
   number of rows, or of the value's items) instead of `rows` or `value`; the comparison checks the kind, the size, and
   for a sample that no record repeats. The DuckDB files keep their rows.
8. Volatile describes (Milvus, Elasticsearch, OpenSearch, Redis): the value of a `describe` is the server's own answer,
   which carries ids and timestamps the server assigns (Milvus collection_id, created and update timestamps;
   Elasticsearch creation_date and uuid) and the progress of index builds, compaction and merges (Milvus indexed and
   pending rows, index state, segment counts; the Elasticsearch statistics element; the Redis background scan). Which
   keys, per target, is the `describe` section of vdbc-tck/volatility.json (D34): those keys are left out of the
   recording (before D34 they were recorded as "<volatile>"), a statistics element keeps only `docs.count`, and the
   comparison applies the same projection to the observed value (`tcklib.compare.stable_describe`). The value of an
   `await index` is the same kind of answer and gets the same projection; what an awaited index must be (finished,
   nothing pending) is the model's `constraints`, checked on the observed value. Milvus aliases are compared as a
   sorted list. Every other key is compared as recorded.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tcklib import servers  # noqa: E402
from tcklib import volatility  # noqa: E402
from tcklib.compare import compare_volatile_rows, stable_describe  # noqa: E402
from tcklib.common import HOSTS, KIT, ROOT, load_json, read_text, run, vecdsl_command, vendors, with_targets, write_json  # noqa: E402

FORMAT = "vdbc-tck results 1"
SKIPPED_REASON = "connection statements are not executed under VDBC"
GENERATORS = "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
KINDS = {
    "ROWS": ("VectorSearch", "KeywordSearch", "HybridSearch", "RecommendSearch", "GetById", "Scroll", "Sample",
             "GenerativeSearch"),
    "COUNT": ("Insert", "Upsert", "Update", "Delete", "BulkImport"),
    "VALUE": ("Count", "Describe", "DistanceMatrix", "ListObjects", "AwaitIndex"),
    "BATCH": ("BatchQuery", "Transaction"),
}
KIND_OF = {cls: kind for kind, classes in KINDS.items() for cls in classes}
CONNECT = {
    "duckdb": lambda part: {"path": part},
    "lancedb": lambda part: {"uri": part, "interval": 0},
    "qdrant": lambda part: {"__local__": part} if part == ":memory:" or part.startswith("local:") else {
        "uri": part, "__api_key_env__": "VECDSL_QDRANT_API_KEY"},
    "pgvector": lambda part: {"url": part, "password_variable": "VECDSL_PGVECTOR_PASSWORD"},
    "milvus": lambda part: {"uri": part[len("lite:"):]} if part.startswith("lite:") else {
        "uri": part, "__token_env__": "VECDSL_MILVUS_TOKEN"},
    "elasticsearch": lambda part: {"url": part, "user": "elastic", "password_variable": "VECDSL_ELASTICSEARCH_PASSWORD",
                                   "api_key_variable": "VECDSL_ELASTICSEARCH_API_KEY"},
    "chroma": lambda part: {"uri": part},
    "weaviate": lambda part: {"uri": part, "grpc_port": int(os.environ.get("VECDSL_WEAVIATE_GRPC_PORT") or 50051),
                              "__api_key_env__": "VECDSL_WEAVIATE_API_KEY"},
    "opensearch": lambda part: {"url": part, "user": "admin", "user_variable": "VECDSL_OPENSEARCH_USER",
                                "password_variable": "VECDSL_OPENSEARCH_PASSWORD"},
    "redis": lambda part: {"url": part, "user_variable": "VECDSL_REDIS_USER", "password_variable": "VECDSL_REDIS_PASSWORD"},
    "mongodb": lambda part: {"url": part, "user_variable": "VECDSL_MONGODB_USER",
                             "password_variable": "VECDSL_MONGODB_PASSWORD"},
    "vespa": lambda part: {"url": part, "config_url": os.environ.get("VECDSL_VESPA_CONFIG_URL") or _vespa_config(part),
                           "token_variable": "VECDSL_VESPA_TOKEN"},
    "oracledb": lambda part: {"dsn": part, "user": os.environ.get("VECDSL_ORACLEDB_USER") or "VECDSL",
                               "password_variable": "VECDSL_ORACLEDB_PASSWORD"},
    "pinecone": lambda part: {"uri": part.rstrip("/"), "index_host": None, "__api_key_env__": "VECDSL_PINECONE_API_KEY"},
}
"""How the generated `connect(**overrides)` of a target takes the vendor part of a VDBC URL. The credential is always
read from the variable the driver reads by default (a sample's connection statement may name another one, and VDBC
never executes it); the child process reads the Qdrant key itself, so it never appears on a command line."""
HIT_KEY = {"duckdb": None, "lancedb": "id", "qdrant": "id-if-scored", "pgvector": None, "milvus": "id-if-scored",
           "elasticsearch": None, "chroma": "id-if-scored", "weaviate": "id-if-scored", "opensearch": None, "redis": "id",
           "mongodb": None, "vespa": "id", "oracledb": None, "pinecone": "id-if-scored"}
"""Where each runtime puts the key of a hit: None for the collection's key field; "id-if-scored" for `id` in a hit of a
statement with a score and the key field otherwise (the Qdrant runtime's `_hit` and `_row`, the Milvus runtime's
`hits` and its rows of get and query, the Chroma and Weaviate runtimes' `_hits` and `_row`); "id" for `id` in every
record (the Redis and Vespa runtimes' `_project`). Oracle's JSON rows carry the key column; Pinecone's `_hit` puts the
key under `id` and its `_row` (get, scroll) under the key field."""
SDK = {"duckdb": "duckdb", "lancedb": "lancedb", "qdrant": "qdrant-client", "pgvector": "psycopg", "milvus": "pymilvus",
       "elasticsearch": "elasticsearch", "chroma": "chromadb-client", "weaviate": "weaviate-client",
       "opensearch": "opensearch-py", "redis": "redis", "mongodb": "pymongo", "vespa": "python-stdlib",
       "oracledb": "oracledb", "pinecone": "pinecone"}
PASSED_ENV = ("VECDSL_QDRANT_API_KEY", "VECDSL_PGVECTOR_PASSWORD", "VECDSL_MILVUS_TOKEN", "VECDSL_ELASTICSEARCH_PASSWORD",
              "VECDSL_ELASTICSEARCH_API_KEY", "VECDSL_WEAVIATE_API_KEY", "VECDSL_OPENSEARCH_USER",
              "VECDSL_OPENSEARCH_PASSWORD", "VECDSL_REDIS_USER", "VECDSL_REDIS_PASSWORD", "VECDSL_MONGODB_USER",
              "VECDSL_MONGODB_PASSWORD", "VECDSL_VESPA_TOKEN", "VECDSL_ORACLEDB_USER", "VECDSL_ORACLEDB_PASSWORD",
              "VECDSL_PINECONE_API_KEY", "VECDSL_PINECONE_WAIT_SECONDS", "VECDSL_PINECONE_INDEX_TIMEOUT",
              # the Milvus runtime reads these for external collections
              "VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID", "VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE", "VECDSL_MILVUS_EXTFS_REGION",
              "VECDSL_MILVUS_EXTFS_ANONYMOUS", "VECDSL_MILVUS_EXTFS_USE_IAM")
SERVER_TARGETS = ("qdrant", "pgvector", "milvus", "elasticsearch", "chroma", "weaviate", "opensearch", "redis", "mongodb",
                  "vespa", "oracledb", "pinecone")
"""Targets recorded against a server (or qdrant-client's local mode): `{connection}` steps, `recorded.engine`."""
"""The only VECDSL_ variables the generated program sees: the credentials of a server target."""
# Targets whose sample is random (rule 7) are the `random` section of vdbc-tck/volatility.json since D34.


def _vespa_config(part: str) -> str:
    """Vespa's config server: the URL's scheme and host with port 19071 (the driver's default)."""
    from urllib.parse import urlsplit

    endpoint = urlsplit(part)
    return f"{endpoint.scheme}://{endpoint.hostname}:19071"


def program_file(folder: Path) -> Path:
    """The program of a generated Python module: the file that is neither a runtime nor the shared result-shape module."""
    programs = [p for p in folder.glob("*.py") if not p.name.endswith("_runtime.py") and p.name != "vecdsl_shapes.py"]
    if len(programs) != 1:
        raise SystemExit(f"expected one program file, found {[p.name for p in programs]}")
    return programs[0]


@dataclass(frozen=True)
class Recording:
    """What one recording needs: the sample of spec/conformance, the target, the host whose generated program runs,
    and the connection URL of the vendor instance (no secrets in it; credentials come from the environment)."""

    sample: str
    target: str
    host: str
    url: str


def kind_of(node: dict[str, Any]) -> str:
    cls = str(node.get("$type"))
    definition = node.get("definition")
    if cls == "Create" and isinstance(definition, dict) and definition.get("$type") == "Connection":
        return "SKIPPED"
    return KIND_OF.get(cls, "DONE")


def program_text(recording: Recording) -> str:
    text = read_text(ROOT / "spec" / "conformance" / recording.sample / "program.vecDSL")
    return with_targets(text, None if recording.target == "duckdb" else recording.target)


def generate(recording: Recording, jar: str | None, workdir: Path) -> Path:
    """Write the generated module of the sample for the target and host (`vecdsl gen --target t --lang host`) into
    `workdir` and return the module's folder."""
    source = workdir / f"{recording.sample}.vecDSL"
    source.write_text(program_text(recording), encoding="utf-8", newline="")
    command = vecdsl_command(jar)
    generated = run(command, "gen", str(source), "--target", recording.target, "--lang", recording.host, "-o",
                    str(workdir / "gen"))
    if generated.status != 0:
        raise SystemExit(f"vecdsl gen failed ({generated.status}): {generated.stderr[-800:]}")
    return workdir / "gen" / recording.target / recording.host


CHILD = r"""
import ast, json, os, sys
sys.path.insert(0, os.getcwd())
program_file, overrides = sys.argv[1], json.loads(sys.argv[2])
kinds = json.loads(sys.argv[3])
source = open(program_file, encoding="utf-8").read()
tree = ast.parse(source)
run = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run")
defaults, calls, class_name = {}, [], None
for node in ast.walk(run):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "setdefault":
        defaults[node.args[0].value] = ast.literal_eval(node.args[1])
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "program":
        class_name = node.value.func.id
    if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
        for key, value in zip(node.value.keys, node.value.values):
            calls.append((key.value, value.func.attr, {k.arg: k.value.slice.value for k in value.keywords}))
module_name = os.path.basename(program_file)[:-3]
module = __import__(module_name)
runtime = sys.modules[[m for m in sys.modules if m.startswith("vecdsl_") and m.endswith("_runtime")][0]]
assert os.path.dirname(os.path.abspath(runtime.__file__)) == os.getcwd(), runtime.__file__
local = overrides.pop("__local__", None)
key_variable = overrides.pop("__api_key_env__", None)
if key_variable is not None:
    overrides["api_key"] = os.environ.get(key_variable)
token_variable = overrides.pop("__token_env__", None)
if token_variable is not None and os.environ.get(token_variable):
    overrides["token"] = os.environ[token_variable]  # Milvus: an unset variable means no token
if local is not None:
    # qdrant-client's local mode: the runtime's Client is QdrantClient, built here as the driver builds it
    client = runtime.Client(location=":memory:") if local == ":memory:" else runtime.Client(path=local[len("local:"):])
else:
    client = module.connect(**overrides)
program = getattr(module, class_name)(client)
raws = []
for (label, method, arguments), kind in zip(calls, kinds):
    if kind == "SKIPPED":
        raws.append(None)
        continue
    raws.append(getattr(program, method)(**{k: defaults[v] for k, v in arguments.items()}))
client.close()
print(json.dumps({"raw": raws, "calls": [c[0] for c in calls]}, default=str))
"""


def fixture_files(recording: Recording) -> list[Path]:
    """The files a program finds beside its folder (rule 3): those of the target's environment folder, and each file the sample
    imports that only the environment of the sample's own vendor has (duckdb_coverage on Milvus reads DuckDB's shelf.jsonl)."""
    def of(vendor: str) -> dict[str, Path]:
        folder = ROOT / GENERATORS / vendor / "environment"
        return {p.name: p for p in sorted(folder.iterdir()) if p.is_file() and p.name != "README.md"} if folder.is_dir() else {}

    files, own = of(recording.target), of(recording.sample.split("_")[0])
    for name in re.findall(r"file://\.\./([\w.-]+)\"", program_text(recording)):
        if name not in files:
            if name not in own:
                raise SystemExit(f"no environment folder of {recording.target} or of the sample's vendor has {name}")
            files[name] = own[name]
    return [files[name] for name in sorted(files)]


def run_module(recording: Recording, module: Path, workdir: Path, kinds: list[str]) -> list[Any]:
    """Run the generated module's statements against the instance the URL names and return each raw value."""
    fixture = workdir / "fixture"
    fixture.mkdir(parents=True)
    for item in fixture_files(recording):
        shutil.copy(item, fixture / item.name)
    shutil.copytree(module, fixture / "python")
    programs = [program_file(fixture / "python")]
    if "{tmp}" in recording.url:
        (workdir / "instance").mkdir(exist_ok=True)  # Milvus Lite creates its file, not its folder
    part = recording.url.split(":", 2)[2].replace("{tmp}", str(workdir / "instance"))
    overrides = CONNECT[recording.target](part)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VECDSL_") or k in PASSED_ENV}
    # a program's own connection may read another vendor's variable (pinecone_demo: env("VECDSL_PINECONE_API_KEY"));
    # connect() evaluates it before the recording's overrides replace uri and api_key, so give it a placeholder
    for name in re.findall(r'rt\.env\("(VECDSL_[A-Z0-9_]+)"\)', programs[0].read_text(encoding="utf-8")):
        env.setdefault(name, "unused-replaced-by-the-recording-overrides")
    completed = subprocess.run([sys.executable, "-c", CHILD, str(programs[0]), json.dumps(overrides), json.dumps(kinds)],
                               cwd=fixture / "python", capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env={**env, "PYTHONIOENCODING": "utf-8"}, timeout=1800)
    if completed.returncode != 0:
        raise SystemExit(f"the generated program failed: {completed.stderr[-2000:]}")
    lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
    value: dict[str, Any] = json.loads(lines[-1])
    raw: list[Any] = value["raw"]
    return raw


def canonical(score: Any) -> str | None:
    """Rule 5: the score grid of vdbc-tck/volatility.json (6 fraction digits, half to even, D34)."""
    return volatility.load().canonical_score(score)


def collections(program: dict[str, Any]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("$type") == "VectorCollection" and isinstance(node.get("name"), str):
                found.setdefault(node["name"], node)
            for key, value in node.items():
                if key != "$norm":
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(program.get("methods", []))
    return found


def rows(target: str, node: dict[str, Any], declared: dict[str, dict[str, Any]], raw: Any) -> tuple[str, list[Any]]:
    name = node.get("collection")
    collection = declared.get(name) if isinstance(name, str) else None
    primary = collection.get("primaryKey") if collection else None
    key_field = str(primary).split(".", 1)[-1] if primary else "id"
    vector_fields = {f["name"] for f in (collection or {}).get("fields", []) if f.get("$type") == "VectorField"}
    scored = "score" in ((node.get("$norm") or {}))
    if isinstance(raw, dict):
        raw = raw.get("groups") or raw.get("hits") or []
    hits: list[Any] = []
    for item in raw or []:
        if isinstance(item, dict) and "group" in item and "hits" in item:
            hits.extend(item["hits"])
        else:
            hits.append(item)
    result = []
    for hit in hits:
        fields = dict(hit)
        where = HIT_KEY[target]
        if where == "id-if-scored":
            where = "id" if scored else key_field
        key = fields.pop(where or key_field, None)
        score = fields.pop("score", None) if scored else None
        if node.get("withVectors"):
            for vector in vector_fields:
                fields.pop(vector, None)
        if target in ("elasticsearch", "opensearch", "vespa", "mongodb", "oracledb", "weaviate", "milvus"):
            if node.get("highlighted"):
                fields.pop("highlight", None)
                if target == "mongodb":
                    fields.pop("highlights", None)
            if node.get("explain"):
                fields.pop("explanation", None)
        result.append({"key": key, "score": canonical(score), "fields": fields})
    return key_field, result


def entry(target: str, node: dict[str, Any], declared: dict[str, dict[str, Any]], raw: Any) -> dict[str, Any]:
    kind = kind_of(node)
    value: dict[str, Any] = {"kind": kind}
    if volatility.load().random_rule(target, node) is not None and kind in ("ROWS", "VALUE"):
        # Recorded without the chosen records (rule 7, D34): the kind and the number of rows or list items.
        size = len(rows(target, node, declared, raw)[1]) if kind == "ROWS" else len(raw) if isinstance(raw, list) else None
        value["size"] = size
        return value
    if kind == "ROWS":
        value["keyField"], value["rows"] = rows(target, node, declared, raw)
    elif kind == "COUNT":
        counts = {str(k): int(v) for k, v in (raw or {}).items() if isinstance(v, (int, float))}
        value["count"] = next(iter(counts.values())) if counts else 0
        value["counts"] = counts
    elif kind == "VALUE":
        value["value"] = (stable_describe(target, raw, f"Method {node.get('$type')}")
                          if node.get("$type") in ("Describe", "AwaitIndex") else raw)
    elif kind == "DONE":
        applied = raw.get("applied") if isinstance(raw, dict) else raw if isinstance(raw, bool) else None
        value["applied"] = applied if isinstance(applied, bool) else None
    elif kind == "BATCH":
        children = node.get("queries") if node.get("$type") == "BatchQuery" else node.get("methods")
        value["results"] = [entry(target, child, declared, item) for child, item in zip(children or [], raw or [])]
    else:
        value["reason"] = SKIPPED_REASON
    return value


def normalize(recording: Recording, raw: list[Any], ir: dict[str, Any], explain: dict[str, Any] | None,
              recorded: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Turn the raw values into the results.json document (`reviewed: false`)."""
    program = ir["program"]
    declared = collections(program)
    explained = (explain or {}).get("statements") or []
    statements = []
    for index, (node, value) in enumerate(zip(program["methods"], raw)):
        label = node.get("name") if isinstance(node.get("name"), str) else None
        item: dict[str, Any] = {"index": index, "label": label, "construct": f"Method {node['$type']}"}
        item.update(entry(recording.target, node, declared, value))
        if index < len(explained):
            item["provenance"] = explained[index]["constructs"]
        statements.append(item)
    return {"format": FORMAT, "sample": recording.sample, "target": recording.target, "recorded": recorded,
            "connection": recording.url, "steps": steps, "statements": statements}


class NotRunnable(SystemExit):
    """The generated program refuses a statement (a `rt.unsupported(...)` call, VC003 under VDBC): the sample does not
    run on the target, so there is nothing to record."""


def refused_statements(module: Path, kinds: list[str]) -> list[str]:
    """Labels of the statements (connection statements aside) whose generated method calls `rt.unsupported`."""
    import ast

    program = program_file(module)
    tree = ast.parse(program.read_text(encoding="utf-8"))
    refusing: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and any(
                isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "unsupported"
                for c in ast.walk(node)):
            refusing.add(node.name)
    run_function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run")
    calls = []
    for node in ast.walk(run_function):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            calls = [(str(getattr(k, "value", "")), getattr(v.func, "attr", "")) for k, v in
                     zip(node.value.keys, node.value.values) if isinstance(v, ast.Call)]
    return [label for (label, method), kind in zip(calls, kinds) if method in refusing and kind != "SKIPPED"]


def engine_of(recording: Recording, engine: str | None) -> tuple[str, str | None]:
    """The engine that ran the program (`recorded.engine`) and the server version (`recorded.server`)."""
    vendor, part = servers.vendor_part(recording.url)
    if recording.target not in SERVER_TARGETS:
        return engine or "embedded", None
    if vendor == "qdrant" and not servers.is_server(recording.url):
        from importlib import metadata
        return engine or f"qdrant-client {metadata.version('qdrant-client')} local mode (QdrantLocal, no server)", None
    if vendor == "milvus" and not servers.is_server(recording.url):
        from importlib import metadata
        return engine or f"milvus-lite {metadata.version('milvus-lite')} (Milvus Lite, no server)", None
    if vendor == "milvus":
        client = servers._milvus(part)
        try:
            version = client.get_server_version()
        finally:
            client.close()
        return engine or "server", f"Milvus {version}"
    if vendor == "elasticsearch":
        client = servers._es(part)
        try:
            version = client.info()["version"]["number"]
        finally:
            client.close()
        return engine or "server", f"Elasticsearch {version}"
    if vendor == "opensearch":
        client = servers._os(part)
        try:
            version = client.info()["version"]["number"]
        finally:
            client.close()
        return engine or "server", f"OpenSearch {version}"
    if vendor == "redis":
        client = servers._redis(part)
        try:
            version = client.info("server")["redis_version"]
            search = next((m.get("ver") for m in client.module_list() if m.get("name") == "search"), None)
        finally:
            client.close()
        return engine or "server", f"Redis {version}" + (f", Query Engine {search}" if search else "")
    if vendor == "mongodb":
        client = servers._mongo(part)
        try:
            version = client.admin.command("buildInfo")["version"]
        finally:
            client.close()
        return engine or "server", f"MongoDB {version}"
    if vendor == "vespa":
        client = servers._vespa(part)
        status, answer = client.request("GET", client.config_url, "/ApplicationStatus")
        version = answer.get("application", {}).get("vespa", {}).get("version") if isinstance(answer, dict) else None
        return engine or "server", None if status != 200 or version is None else f"Vespa {version}"
    if vendor == "oracledb":
        connection = servers._oracle(part)
        try:
            version = connection.version
        finally:
            connection.close()
        return engine or "server", f"Oracle AI Database {version}"
    if vendor == "pinecone":
        import vecdsl_pinecone_runtime as pinecone_runtime  # type: ignore[import-untyped]
        return engine or "server", f"Pinecone serverless, API {pinecone_runtime.API_VERSION}"
    if vendor == "chroma":
        client = servers._chroma(part, "default_database")
        try:
            version = client.get_version()
        finally:
            client.close()
        return engine or "server", f"Chroma API {version}"
    if vendor == "weaviate":
        client = servers._weaviate(part)
        try:
            version = client.get_meta()["version"]
        finally:
            client.close()
        return engine or "server", f"Weaviate {version}"
    if vendor == "qdrant":
        client = servers._qdrant(part)
        try:
            version = client.info().version
        finally:
            client.close()
        return engine or "server", None if version is None else f"Qdrant {version}"
    with servers._pg(part) as connection:
        row = connection.execute("SELECT current_setting('server_version'), (SELECT extversion FROM pg_extension "
                                 "WHERE extname = 'vector')").fetchone()
    return engine or "server", f"PostgreSQL {row[0]}; pgvector {row[1]}"


def record(recording: Recording, jar: str | None, out: Path, engine: str | None = None) -> Path:
    if recording.host != "python":
        raise SystemExit(f"record_results.py: only the Python host is filled, not {recording.host}")
    if recording.target not in CONNECT:
        raise SystemExit(f"record_results.py: no recording rule for the target {recording.target} yet")
    with tempfile.TemporaryDirectory(prefix="vdbc-tck-results-") as tmp:
        workdir = Path(tmp)
        module = generate(recording, jar, workdir)
        command = vecdsl_command(jar)
        source = workdir / f"{recording.sample}.vecDSL"
        ir_run = run(command, "ir", str(source), "-o", str(workdir / "ir.json"))
        if ir_run.status != 0:
            raise SystemExit(f"vecdsl ir failed: {ir_run.stderr[-800:]}")
        ir = load_json(workdir / "ir.json")
        hashed = run(command, "ir", str(source), "--hash").stdout.strip().splitlines()[-1]
        version_lines = [line for line in run(command, "version").stdout.splitlines() if line.startswith("vecdsl-cli:")]
        toolchain = version_lines[0].split()[1] if version_lines else None
        kinds = [kind_of(node) for node in ir["program"]["methods"]]
        refused = refused_statements(module, kinds)
        if refused:
            raise NotRunnable(f"the generated program refuses {len(refused)} statement(s) on {recording.target} "
                              f"(rt.unsupported, VC003 under VDBC): {', '.join(refused[:6])}")
        with servers.clean(recording.url) as dropped:
            raw = run_module(recording, module, workdir, kinds)
        if dropped:
            print(f"{recording.sample}@{recording.target}: dropped after the recording: {', '.join(dropped)}")
    explain_path = KIT / "expected" / recording.sample / recording.target / "explain.json"
    explain = load_json(explain_path) if explain_path.is_file() else None
    files = [p.relative_to(ROOT).as_posix() for p in fixture_files(recording)]
    steps: list[dict[str, Any]] = []
    if files and "file://" in program_text(recording):
        steps.append({"op": "fixture", "files": files, "cwd": "python"})
    url = "{connection}" if recording.target in SERVER_TARGETS else recording.url
    steps += [{"op": "connect", "url": url},
              {"op": "prepare", "targets": None if recording.target == "duckdb" else recording.target},
              {"op": "execute"}]
    from importlib import metadata
    try:
        sdk_version = metadata.version(SDK[recording.target])
    except metadata.PackageNotFoundError:
        sdk_version = None
    if SDK[recording.target] == "python-stdlib":
        import platform
        sdk_version = platform.python_version()  # no vendor SDK: the standard library of the host that ran it
    engine_name, server = engine_of(recording, engine)
    recorded: dict[str, Any] = {"host": recording.host, "toolchain": toolchain, "irHash": hashed,
                                "sdk": {"package": SDK[recording.target], "version": sdk_version}, "server": server,
                                "date": datetime.date.today().isoformat(), "reviewed": False}
    if recording.target in SERVER_TARGETS:
        recorded["engine"] = engine_name
    document = normalize(recording, raw, ir, explain, recorded, steps)
    path = out / recording.sample / recording.target / "results.json"
    refused = volatility.recording_problems(document)
    if refused:  # D34: the recorder writes no exception into a recording
        raise SystemExit(f"record_results.py: the recording would carry exceptions of its own: {refused[:3]}")
    write_json(path, document)
    return path


def tie_at_cut(first: list[dict[str, Any]], other: list[dict[str, Any]]) -> bool | None:
    """Two recordings of one ROWS statement: True when they differ only in which rows of the last run of equal
    canonical score they hold (same count, same scores in order, earlier runs equal as multisets of key and fields);
    None when they are equal; False for any other difference (D27)."""
    if first == other:
        return None
    if len(first) != len(other) or [r.get("score") for r in first] != [r.get("score") for r in other]:
        return False
    if not first or first[-1].get("score") is None:
        return False
    last = first[-1]["score"]
    start = len(first)
    while start > 0 and first[start - 1].get("score") == last:
        start -= 1

    def runs(rows: list[dict[str, Any]]) -> list[list[str]]:
        found: list[list[str]] = []
        previous: Any = object()
        for row in rows[:start]:
            if row.get("score") != previous or row.get("score") is None:
                found.append([])
                previous = row.get("score")
            found[-1].append(json.dumps({"key": row.get("key"), "fields": row.get("fields")}, sort_keys=True))
        return [sorted(group) for group in found]

    return runs(first) == runs(other)


def compare_runs(documents: list[dict[str, Any]],
                 model: volatility.Model | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """The statements of the first document that differ only at a tie at the cut (their tieAtCut rules, D27 and D34,
    without evidence yet), and the labels of every other difference between the recordings."""
    model = model or volatility.load()
    marked: list[dict[str, Any]] = []
    differing: list[str] = []
    first = documents[0]
    for index, statement in enumerate(first["statements"]):
        label = str(statement.get("label") or index)
        rule = model.statement_rule(first.get("target"), first.get("sample"), statement.get("index"), statement.get("label"))
        verdicts = []
        for other in documents[1:]:
            twin = other["statements"][index]
            if rule and rule["compare"] in ("multiset", "multisetAtCut") and "rows" in statement and "rows" in twin:
                # a statement of a D28 rule: runs agree when the TCK would accept one for the other
                same = compare_volatile_rows(twin["rows"], statement["rows"], rule["compare"] == "multisetAtCut")
                verdicts.append(None if same is None else False)
            elif statement.get("kind") == "ROWS" and "rows" in statement and "rows" in twin:
                verdicts.append(tie_at_cut(statement["rows"], twin["rows"]))
            else:
                verdicts.append(None if statement == twin else False)
        if any(v is False for v in verdicts):
            differing.append(label)
        elif any(v is True for v in verdicts) and not (rule and rule["compare"] == "tieAtCut"):
            marked.append({"id": f"V-{first.get('target')}-{first.get('sample')}-{label}-tie".upper(),
                           "target": first.get("target"), "sample": first.get("sample"),
                           "index": statement.get("index"), "label": statement.get("label"), "compare": "tieAtCut",
                           "why": "D27: the statement's limit cuts a group of rows of equal canonical score, so which "
                                  "members it keeps is target-defined (record_results.py --repeat)"})
    return marked, differing


class Differs(Exception):
    """Two recordings of one sample differ in more than the rows of a tie at the cut; the first one is written."""


def record_repeated(recording: Recording, jar: str | None, out: Path, engine: str | None, repeat: int) -> Path:
    """`repeat` recordings into a scratch folder; the first is written, its tieAtCut rules go to the model, the others are kept as
    evidence beside it when a statement was marked."""
    documents = []
    with tempfile.TemporaryDirectory(prefix="vdbc-tck-repeat-") as scratch:
        for run_index in range(repeat):
            written = record(recording, jar, Path(scratch) / str(run_index), engine)
            documents.append(load_json(written))
            print(f"{recording.sample}@{recording.target}: run {run_index + 1} of {repeat} recorded")
    marked, differing = compare_runs(documents)
    path = out / recording.sample / recording.target / "results.json"
    write_json(path, documents[0])
    if marked:
        for run_index, document in enumerate(documents[1:], start=2):
            write_json(path.with_name(f"results.run{run_index}.json"), document)
        model_path = volatility.MODEL if out.resolve() == (KIT / "expected").resolve() else out / "volatility.json"
        if not model_path.is_file():
            shutil.copyfile(volatility.MODEL, model_path)
        for rule in marked:
            rule["evidence"] = (f"record_results.py --repeat {len(documents)} on {datetime.date.today().isoformat()}: "
                                f"{path.with_name('results.run2.json').as_posix()} and after")
            volatility.add_statement_rule(rule, model_path)
        print(f"{recording.sample}@{recording.target}: tieAtCut rules for {', '.join(r['label'] for r in marked)} in "
              f"{model_path} (evidence: results.run2.json and after, not part of the kit)")
    if differing:
        raise Differs(f"DIFFERS BETWEEN RUNS {recording.sample}@{recording.target}: {', '.join(differing)}")
    else:
        print(f"{recording.sample}@{recording.target}: the {repeat} recordings agree"
              + (" apart from the marked ties" if marked else ""))
    return path


def runnable_samples(target: str) -> list[str]:
    """The target's own samples, and every sample whose statements other than its connection statement have no
    unsupported construct on the target (expected/<sample>/<target>/explain.json)."""
    chosen = []
    for path in sorted((KIT / "expected").glob(f"*/{target}/explain.json")):
        sample = path.parent.parent.name
        explained = load_json(path)
        refused = [s for s in explained["statements"] if any(c[1] == "unsupported" for c in s["constructs"])
                   and not any(c[0] == "Concept Connection" for c in s["constructs"])]
        if not refused or sample.startswith(f"{target}_"):
            chosen.append(sample)
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", help="a sample of spec/conformance, for example duckdb_demo (default: every "
                                         "sample that runs on the target)")
    parser.add_argument("--target", required=True, choices=vendors(), help="the vendor id")
    parser.add_argument("--host", default="python", choices=HOSTS, help="the host whose generated program runs")
    parser.add_argument("--url", required=True, help="the connection URL of the vendor instance")
    parser.add_argument("--out", type=Path, default=KIT / "expected", help="output folder (default vdbc-tck/expected)")
    parser.add_argument("--jar", help="the vecdsl-cli jar used to generate the program")
    parser.add_argument("--engine", help="what runs the target, written to recorded.engine (default: qdrant-client "
                                         "local mode for the local URLs, else server)")
    parser.add_argument("--repeat", type=int, default=1, help="record each sample this many times and mark tieAtCut "
                                                              "where the recordings differ only at a tie at the cut")
    args = parser.parse_args(argv)
    samples = [args.sample] if args.sample else runnable_samples(args.target)
    failed = []
    recorded = 0
    for sample in samples:
        recording = Recording(sample, args.target, args.host, args.url)
        try:
            path = (record_repeated(recording, args.jar, args.out, args.engine, args.repeat) if args.repeat > 1
                    else record(recording, args.jar, args.out, args.engine))
        except NotRunnable as refusal:
            print(f"not runnable {sample}@{args.target}: {refusal.code}")
            continue
        except SystemExit as error:
            if args.sample:
                raise
            failed.append(sample)
            print(f"NOT RECORDED {sample}@{args.target}: {str(error.code)[-1500:]}")
            continue
        except Differs as difference:
            failed.append(sample)
            print(difference)
            continue
        except Exception as error:  # noqa: BLE001 - reported as a failure; the other samples are still recorded
            failed.append(sample)
            print(f"NOT RECORDED {sample}@{args.target}: {type(error).__name__}: {str(error)[-1500:]}")
            continue
        recorded += 1
        print(f"wrote {path}")
    print(f"{args.target}: {recorded} of {len(samples)} samples recorded, {len(samples) - recorded - len(failed)} not runnable, {len(failed)} failed"
          + (f": {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
