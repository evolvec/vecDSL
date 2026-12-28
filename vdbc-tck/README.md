# vdbc-tck: the VDBC technology compatibility kit

The host-neutral conformance kit of VDBC 0.1 ([../vdbc/SPEC.md](../vdbc/SPEC.md)). It holds the list of checks, the
expected values every host must reproduce, the programs for the Core checks the corpus does not cover, a runner, and the
protocol through which the runner drives a host. The kit never contains VDBC code of a host: each host (Python,
TypeScript, Java) brings an adapter, a small program in the host's language that performs a case against the host's VDBC
core and reports what it observed. The runner compares the observations with the expected values, so the three hosts
share every expected file.

| file | content |
|---|---|
| [CHECKS.md](CHECKS.md) | every check, its level and its status per host; generated from the TCK checks table of [vdbc/TRACEABILITY.md](../vdbc/TRACEABILITY.md) |
| [ADAPTER.md](ADAPTER.md) | the runner-to-adapter protocol (JSON Lines over standard streams) |
| `run_tck.py` | the runner: list the checks, run a host adapter at a level, check that the expected files are reproducible |
| `expected/` | expected values recorded from the vecDSL toolchain, and the form of the recorded vendor results ([expected/README.md](expected/README.md)) |
| `programs/` | programs and expectations for the Core checks outside the corpus ([programs/README.md](programs/README.md)) |
| `tcklib/` | the runner's library: checks, cases, comparison; `tcklib/execute.py` holds the programs and cases of the Execute checks the corpus does not cover |
| `tools/checks_from_traceability.py` | writes CHECKS.md; `--check` reports a stale file |
| `tools/check_status.json` | the per-host status that CHECKS.md shows (implemented, not applicable; pending otherwise) |
| `tools/record_expected.py` | records `expected/` and the `vecdsl check` result of each program from the toolchain |
| `tools/record_results.py` | the recorder of vendor results: runs a sample's generated program standalone and writes `results.json` (Python host) |
| `tools/dummy_adapter.py` | an adapter that answers every case with skip; it proves the runner and the protocol |

## Levels

The kit follows the conformance levels of SPEC section 4.

| level | what runs | needs |
|---|---|---|
| Core | `prepare` and `Capabilities` from the core, the toolchain and the coverage index: Gate 3 checks (G3-1 to G3-3), preparation, binding, provenance, capabilities, versions, errors, instrumentation | the host's core and the toolchain; no vendor SDK, no vendor instance |
| Execute | the Core checks and every check that executes against a vendor instance (results, kinds, stop rule, timeouts, connections, vendor errors) | a vendor driver for the host and an instance of the vendor (`--url`) |
| Conformant | the Execute checks, run in continuous integration against a local instance for every change to the core or the driver | a CI job that runs the kit and records the run |

A check whose level is `none` (T-API-1, the type check of the interface sketches) is listed but never dispatched.

## How a host adapter plugs in

1. Write the adapter in the host's language: read JSON Lines from standard input, answer `hello`, perform each `case`
   message's steps against the host's VDBC core, answer `result` with the observed values, answer `shutdown` with
   `bye`. ADAPTER.md is the whole contract; `tools/dummy_adapter.py` is the smallest valid adapter.
2. Answer `skip` with a reason for the checks the adapter does not implement yet.
3. When a check passes for the host, list it under `implemented` for that host in `tools/check_status.json` and
   regenerate CHECKS.md.

The adapter receives inputs (program path or text, target, host options, steps with bound values, the connection URL
or `core`) and returns observations in the shapes of the expected files. It never reads `expected/` or `programs/*/
expected.json`.

## Running it

Python 3.11 or later, standard library only. From the repository root:

```
python vdbc-tck/run_tck.py --list
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level core
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --url vecdsl:duckdb::memory: --target duckdb
python vdbc-tck/run_tck.py --host dummy --adapter "python vdbc-tck/tools/dummy_adapter.py" --level core
python vdbc-tck/run_tck.py --check-expected --jar vecdsl-cli/target/vecdsl-cli.jar
python vdbc-tck/tools/checks_from_traceability.py --check
```

`--target t` (repeatable) restricts the cases to one target, `--check id` (repeatable) to one check, and
`--host-option key=value` passes options to the adapter. The report is written to `vdbc-tck/work/report-<host>-<level>.md`
and `.json` (per check: cases, passed, failed, skipped, and the differences of every failure). Exit status: 0 when no
case failed, 1 when one failed or an expected file is not reproducible, 2 on a usage or protocol error.

**Level Execute.** Install the drivers next to the core (`pip install -e vdbc-python/core -e
vdbc-python/drivers/duckdb -e vdbc-python/drivers/lancedb -e vdbc-python/drivers/qdrant -e
vdbc-python/drivers/pgvector -e "vdbc-python/drivers/milvus[lite]" -e vdbc-python/drivers/elasticsearch -e
vdbc-python/drivers/chroma -e vdbc-python/drivers/weaviate -e vdbc-python/drivers/opensearch -e
vdbc-python/drivers/redis -e vdbc-python/drivers/mongodb -e vdbc-python/drivers/vespa`), then run one target per run with
its URL:

```
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target duckdb --url vecdsl:duckdb::memory:
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target lancedb --url vecdsl:lancedb:<folder>
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target qdrant --url vecdsl:qdrant:http://localhost:6333
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target pgvector --url vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target milvus --url vecdsl:milvus:http://localhost:19530
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target milvus --url "vecdsl:milvus:lite:{tmp}/tck.db"
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target elasticsearch --url vecdsl:elasticsearch:http://127.0.0.1:9200
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target chroma --url vecdsl:chroma:http://127.0.0.1:8000
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target weaviate --url vecdsl:weaviate:http://127.0.0.1:8080
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target opensearch --url vecdsl:opensearch:http://127.0.0.1:9201
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target redis --url vecdsl:redis:redis://127.0.0.1:6379
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target mongodb --url "vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true"
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target vespa --url vecdsl:vespa:http://127.0.0.1:8090
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target oracledb --url vecdsl:oracledb:127.0.0.1:1521/FREEPDB1
python vdbc-tck/run_tck.py --host python --adapter "<adapter command>" --level execute --target pinecone --url vecdsl:pinecone:https://api.pinecone.io
```

The Core checks run in the same run (restricted to the target); the Execute checks use the URL, and the results cases
open fresh instances of their own (ADAPTER.md, "Results cases"). **Server targets** (Qdrant, PostgreSQL with
pgvector, Milvus, Elasticsearch, Chroma, Weaviate, OpenSearch, Redis, MongoDB, Vespa and Oracle, the docker-compose files of
`org.ftn.vecDSL.tests/generated/qdrant/`, `.../pgvector/`, `.../milvus/`, `.../elasticsearch/`, `.../chroma/`,
`.../weaviate/`, `.../opensearch/`, `.../redis/`, `.../mongodb/`, `.../vespa/` and `.../oracledb/`, and a Pinecone
project, whose control plane is the URL; `bash ci/tests.sh` writes the folder `generated`) are shared by every case of a
run: the adapter takes an
inventory of the server before each Execute case and drops what the case created after it (collections and aliases;
tables, views, text search configurations, schemas and databases; Milvus databases, collections, aliases and
snapshots; Elasticsearch indices, aliases, templates, pipelines and the other objects ADAPTER.md lists, never a system
object; Chroma databases and collections; Weaviate collections, aliases and tenants; OpenSearch indices, aliases,
templates, ingest and search pipelines, snapshots, snapshot management policies and roles; Redis query-engine indexes,
aliases, keys and ACL users, the keys by SCAN, never FLUSHALL; MongoDB databases, collections, views, indexes, search
indexes, users and roles, never in `admin`, `config` or `local`; the Vespa application, removed after a case that
deployed one on an empty node; the Oracle user's own tables, views, indexes, sequences, Oracle Text preferences and
roles, never another schema; the Pinecone indexes created after the inventory, never one that existed;
`tcklib/servers.py`), so no case sees another's
leftovers and the run leaves the server as it found it. The
credentials come from `VECDSL_QDRANT_API_KEY`, `VECDSL_PGVECTOR_PASSWORD`, `VECDSL_MILVUS_TOKEN`,
`VECDSL_ELASTICSEARCH_PASSWORD`, `VECDSL_CHROMA_TOKEN`, `VECDSL_WEAVIATE_API_KEY`, `VECDSL_OPENSEARCH_PASSWORD` (user
`admin`, or `VECDSL_OPENSEARCH_USER`), `VECDSL_REDIS_PASSWORD` (the default user, or `VECDSL_REDIS_USER`),
`VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD` (the compose file's root user), `VECDSL_VESPA_TOKEN` (optional),
`VECDSL_ORACLEDB_PASSWORD` (user `VECDSL`, or `VECDSL_ORACLEDB_USER`) and `VECDSL_PINECONE_API_KEY`, the
variables the drivers read
(Weaviate's gRPC port: `VECDSL_WEAVIATE_GRPC_PORT`, default 50051). Without a server, `vecdsl:qdrant::memory:` runs the
Qdrant cases in qdrant-client's local mode and `vecdsl:milvus:lite:{tmp}/tck.db` the Milvus cases in Milvus Lite;
both differ from the server where `vdbc-python/drivers/qdrant/README.md` and `vdbc-python/drivers/milvus/README.md`
say. Elasticsearch, Chroma, Weaviate, OpenSearch, Redis, MongoDB, Vespa, Oracle and Pinecone have no embedded engine: their
Execute runs need the server (Pinecone: a project; the compose file's API mock stores nothing and serves only the driver's
request-shape test; the Pinecone tests' in-memory stub, `vdbc-python/drivers/pinecone/tests/pinecone_stub.py`, also runs
the Execute checks, as a fake and never for recordings; for Redis, a source build of Redis 8.10.3 with RediSearch and RedisJSON loaded is the same server without
Docker, TROUBLESHOOTING.md; for Chroma,
`chroma run` of the full `chromadb` package is the same server without Docker; for Weaviate, the release binary started
as the compose file starts the image, TROUBLESHOOTING.md).

The recorded results are in `expected/<sample>/<target>/results.json`, written by `tools/record_results.py`:

```
python vdbc-tck/tools/record_results.py --sample duckdb_demo --target duckdb --host python --url vecdsl:duckdb::memory:
python vdbc-tck/tools/record_results.py --sample lancedb_demo --target lancedb --host python --url "vecdsl:lancedb:{tmp}/lancedb"
python vdbc-tck/tools/record_results.py --target qdrant --url vecdsl:qdrant:http://localhost:6333
python vdbc-tck/tools/record_results.py --target pgvector --url vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl
python vdbc-tck/tools/record_results.py --target milvus --url vecdsl:milvus:http://localhost:19530
python vdbc-tck/tools/record_results.py --target elasticsearch --url vecdsl:elasticsearch:http://127.0.0.1:9200
python vdbc-tck/tools/record_results.py --target chroma --url vecdsl:chroma:http://127.0.0.1:8000
python vdbc-tck/tools/record_results.py --target weaviate --url vecdsl:weaviate:http://127.0.0.1:8080
python vdbc-tck/tools/record_results.py --target opensearch --url vecdsl:opensearch:http://127.0.0.1:9201
python vdbc-tck/tools/record_results.py --target redis --url vecdsl:redis:redis://127.0.0.1:6379
python vdbc-tck/tools/record_results.py --target mongodb --url "vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true" --repeat 3
python vdbc-tck/tools/record_results.py --target vespa --url vecdsl:vespa:http://127.0.0.1:8090 --repeat 3
python vdbc-tck/tools/record_results.py --target oracledb --url vecdsl:oracledb:127.0.0.1:1521/FREEPDB1 --repeat 3
python vdbc-tck/tools/record_results.py --target pinecone --url vecdsl:pinecone:https://api.pinecone.io --repeat 3
```

`--repeat 3` records each sample three times and marks `tieAtCut` on a statement whose recordings differ only in which
rows of equal score at the limit they hold (D27); any other difference between the runs is printed as `DIFFERS BETWEEN
RUNS` and must be explained (a visibility gap, D26) before the files are committed.

The recorder runs the generated program standalone (a Python process with the generated runtime, not VDBC), in a
folder that holds the generator's `environment/` files, and normalizes the values itself. Without `--sample` it records
the target's own samples and every other sample that runs on the target (no unsupported construct in its explain.json,
no `rt.unsupported` call in its generated program). For a server target the file's `connect` step is `{connection}`
(the run's `--url`), `recorded.engine` names what ran the program (`qdrant-client ... local mode`, an embedded
PostgreSQL, or `server`) and `recorded.server` the server's version; what the program created is dropped afterwards. A
recording is reviewed once, then `recorded.reviewed` is set to true.

**The Python adapter on Windows** (more in [TROUBLESHOOTING.md](TROUBLESHOOTING.md)). Run the adapter with the
virtual environment's interpreter by its path:

```
export VECDSL_CLI_JAR=vecdsl-cli/target/vecdsl-cli.jar
python vdbc-tck/run_tck.py --host python --adapter ".venv-vdbc/Scripts/python.exe vdbc-tck/tools/python_adapter.py" --level core
```

A venv's `python.exe` on Windows is a redirector that starts the base interpreter, so the runner resolves a bare
`python` to the base installation, which has no `vecdsl`: every case is then skipped with "No module named 'vecdsl'".
The adapter makes a relative `VECDSL_CLI_JAR` absolute, because its self checks start children in other folders.

`--check-expected` records every expected file again with the named jar (the one `ci/build-cli.sh` builds) into a
temporary folder and compares it with `expected/` and the recorded files of `programs/` byte for byte, the discipline of
the coverage index's `--check`. It takes about three minutes.

## Updating the kit

| change | then |
|---|---|
| the TCK checks table of vdbc/TRACEABILITY.md | `python vdbc-tck/tools/checks_from_traceability.py` |
| the toolchain, a coverage matrix, a sample or the corpus | `python vdbc-tck/tools/record_expected.py --jar <jar>`, review the diff |
| a program of `programs/` | `python vdbc-tck/tools/record_expected.py --jar <jar>` (rewrites its `.check.json`) |
| a check implemented by a host | `tools/check_status.json`, then regenerate CHECKS.md |
