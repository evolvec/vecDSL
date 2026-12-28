# The runner-to-adapter protocol

The runner (`run_tck.py`) is written once, in Python. Each host provides an adapter: a small program, written in the
host's language against the host's VDBC core, that executes one case at a time and reports what it observed. The
runner owns the cases and the expected values; the adapter never reads an expected file. This is what lets the
Python, TypeScript and Java adapters reuse every file of `expected/` and `programs/` unchanged: the comparison happens in
the runner, on observed values in one host-neutral shape.

Protocol version: 1.

## Transport

| aspect | rule |
|---|---|
| process | The runner starts `<adapter command>` (the `--adapter` value, split into words) with the repository root as the working directory. |
| framing | JSON Lines: one JSON object per line, UTF-8, on the adapter's standard input (runner to adapter) and standard output (adapter to runner). |
| order | Strictly request and answer: the runner sends one message and waits for exactly one answer. |
| standard error | Free for the adapter's own logging; the runner writes it to `work/adapter-<host>.log`. |
| paths | Every path in a message is relative to the repository root, with forward slashes. The `hello` message gives the root as an absolute native path. |
| end | The runner sends `shutdown`; the adapter answers `bye` and exits with status 0. |
| errors | A line that is not a JSON object, an answer of the wrong type, a missing answer or a non-zero exit status is a protocol error: the runner stops with exit status 2. |

## Messages

| message | direction | fields |
|---|---|---|
| `hello` | runner to adapter | `type`, `kit` (`vdbc-tck/0.1`), `protocol` (1), `vdbc` (`0.1`), `root`, `host`, `level` (`core` or `execute`), `hostOptions` (the `--host-option key=value` pairs) |
| `hello` | adapter to runner | `type`, `protocol` (1), `adapter` (a name), `version`, `host`, `implements` (check ids the adapter answers, informational) |
| `case` | runner to adapter | `type`, `check` (check id), `case` (case id, unique within the check), `host`, `level`, `kitData` (false when the kit holds no expected values for the check, so the adapter's verdict stands alone), `inputs`, `observe` |
| `result` | adapter to runner | `type`, `check`, `case` (both echoed), `status` (`pass`, `fail` or `skip`), `reason` (required for `skip`), `observed` (the observed values, below) |
| `shutdown` | runner to adapter | `type` |
| `bye` | adapter to runner | `type` |

## Inputs of a case

| field | content |
|---|---|
| `program` | null, or `{"path": ..., "name": ...}` (a program file), or `{"text": ..., "name": ...}` (program text; the runner sends text when it rewrote the program's `targets` line for the case) |
| `target` | the vendor id the case prepares for, or null |
| `connection` | `"core"` (no driver: level Core, the registry's detached preparation or `capabilities(vendor)`, also when a driver for the vendor is installed), or a VDBC URL such as `vecdsl:duckdb::memory:` for Execute checks (`--url`) |
| `hostOptions` | the host options of `hello`, repeated |
| `steps` | the operations to perform, in order, on one connection or registry (table below) |

| step `op` | fields | meaning |
|---|---|---|
| `fixture` | `files` (repository paths), `cwd` | copy the files into a fresh folder of the case and make its sub-folder `cwd` the working directory for the following steps (programs that read `file://../books.jsonl` and siblings); restored at the end of the case |
| `connect` | `url`, `options` (optional) | open a connection from the URL; `{tmp}` in the URL is a fresh empty folder of the case, `{connection}` the case's `connection` |
| `prepare` | `options` (optional, for example `{"concealed": "deny"}` or `{"nativeScore": true}`), `targets` (optional) | prepare `program` for `target`; with `targets`, the program's targets line is first replaced by `targets [ <targets> ]` (removed when null), as the runner does for G3-2 |
| `prepareIr` | `ir` (path of an IR document), `options` | prepare an IR document for `target` |
| `bind` | `name`, `value` | bind a parameter of the last prepared program |
| `bindings` | `statement` (label) | report the effective values the statement would receive (bound values, else defaults) |
| `execute` | `statement` (label, or absent for the whole program), `options` (`onError`: `stop` or `continue`; `timeoutMs`) | execute |
| `commit`, `rollback` | | `commit()` or `rollback()` of the connection |
| `check` | | `check(program)` (SPEC 7.3) for `target` |
| `capabilities` | | `capabilities()` for `target` |

A step that raises ends the case's steps: the adapter reports the raised error on that step and performs no further
step.

**Values.** A bound value is a JSON value, converted to the host type of SPEC 6.4 ("Binding"): a JSON array of numbers
for `vector`, an object `{"indices": [...], "values": [...]}` for `sparse_vector`, an array of arrays for
`multi_vector`, a string for `text`, an integer for `int`, a number for `float`, a boolean for `bool`, an array of
strings for `string_list`, an array of objects for `records`, any JSON value for `json`. The object
`{"$host": "non-json"}` asks the adapter to bind a host value that has no JSON form (a Python `set`, a JavaScript
function, a Java `Object`), the one way to give a `json` parameter a value of the wrong type.

## Observed values

`observed` is an object with `steps`, one entry per step performed, in order:

| field of a step | content |
|---|---|
| `op` | the step's operation |
| `ok` | true when the step completed |
| `raised` | null, or the error the step raised: `code` (VDBC code), `category`, `message`, `transient`, `statement` (`{"index", "label"}` or null), `parameter` (for binding errors, the parameter's name), `diagnostics` (list), `class` (the host's exception class name); for an `ExecutionError` also `failedIndex`, `failedLabel` and `completed` (labels of the completed statements); `cause` (`type`, `message`) when the error has one; `vendor` (`code`, `message`, `exceptionType`) for a vendor error |
| `diagnostics` | the diagnostics of the prepared program (SPEC 8.1): `severity`, `code`, `detail`, `source`, `message`, `statement` (`{"index", "label"}` or null), `construct`, `line`, `column` |
| `irHash` | `observe` has `irHash`: the IR hash of the prepared program |
| `provenance` | `observe` has `provenance`: per statement in document order, `{"label", "statement", "constructs", "sha256"}`, where `constructs` lists `[construct, status]` or `[construct, status, "pending"]` (the form of `expected/<sample>/<target>/explain.json`) and `sha256` lists the index SHA-256 values its entries carry |
| `report` | `observe` has `report`: the `ProgramReport` of a `check` step, `{"runnable", "statements"}` with statements in the provenance form plus `runnable` |
| `parameters` | `observe` has `parameters`: `[{"name", "type", "hasDefault", "default"}]` |
| `statements` | `observe` has `statements`: `[{"index", "label", "construct", "kind", "parameters"}]`, `parameters` being the names the statement reads in document order |
| `scoreInfo` | `observe` has `scoreInfo`: `[{"index", "label", "score", "metric"}]` for every statement whose IR node has a score |
| `rows` | `observe` has `rows`: every coverage row of `capabilities()`, `[{"construct", "status", "pending", "reason"}]` |
| `coverage` | `observe` has `coverage`: `capabilities().coverage()` as `{"vendor", "source", "sha256", "rows", "counts"}`, `counts` per status with pending rows counted apart (`native`, `concealed`, `unsupported`, `not-applicable`, `pending`) |
| `bindings` | a `bindings` step: the effective values by parameter name |
| `capabilities` | a `capabilities` step: at least `{"vendor"}` |

`observed` also holds `results` when `observe` has `results` or `execution`: `{"statements", "errors"}`, the statement
entries in the form of `expected/README.md`, "results.json" (scores as the host's numbers, unrounded: the runner rounds
them), for every statement that completed, and the positions that failed (`index`, `label`, `code`). When the whole
program fails with an `ExecutionError`, `statements` holds the completed ones.

## Results cases

T-RS-1 and T-EXEC-1 run the recorded `expected/<sample>/<target>/results.json` files: the runner sends the file's
`steps`, normally `fixture` (when the program reads files), `connect` with the recorded URL (`{tmp}` for a target that
needs a folder or a file, so each case starts from a fresh instance), `prepare` with `targets`, and `execute`. The
adapter answers `skip` when the pre-flight check refuses the program (`VC001`, `VC002`, `VC003`, `VC006`): the recorded
standalone run then has no VDBC counterpart, and the reason names the refused statement and its finding.

The files of a server target (Qdrant, pgvector, Milvus, Elasticsearch, Chroma, Weaviate, OpenSearch, Redis, MongoDB,
Vespa) connect
to `{connection}`,
the run's `--url`,
so the same file runs against any server of the target (and, for Qdrant, against qdrant-client's local mode; for
Milvus, against Milvus Lite). A statement that chooses
records at random (a `sample` without `method first`, a `distance-matrix`) is recorded with `random` and `size`
instead of `rows` or `value`; the runner then compares its kind and the number of rows or items only
(`tools/record_results.py`, rule 7).

When such a file runs on an embedded stand-in of the server (qdrant-client's local mode, Milvus Lite) and the execution
stops at a vendor error (`VE...`), the adapter answers `skip` naming the statement, the error and the missing server:
the stand-in lacks what the statement needs (shard keys and snapshots in local mode; snapshots, field changes and
analyzers on Milvus Lite), so the server's recording has no counterpart there. An execution that completes is compared
as usual, so a stand-in that gives other values still fails.

On a Weaviate server, a results case whose execution stops because a backup the program creates exists already
(`VE002`, "backup "nightly" already exists": `weaviate_full`) is skipped with that reason: Weaviate has no API that
deletes a backup, so the reset cannot remove the one an earlier run made (the recording, or the other results case of
the same file), and such a file runs once per server volume. With a fresh volume the first of the two cases of
`weaviate_full` (T-EXEC-1) runs and is compared, and the second (T-RS-1) is skipped.

## Server targets

A URL that names a server (`vecdsl:qdrant:http(s)://...`, `vecdsl:pgvector:postgresql://...`,
`vecdsl:milvus:http(s)://...`, `vecdsl:elasticsearch:http(s)://...`, `vecdsl:chroma:http(s)://...`,
`vecdsl:weaviate:http(s)://...`, `vecdsl:opensearch:http(s)://...`, `vecdsl:redis:redis://...` and `rediss://...`,
`vecdsl:mongodb:mongodb://...`, `vecdsl:vespa:http(s)://...`, `vecdsl:oracledb:<host>:<port>/<service>`,
`vecdsl:pinecone:http(s)://...`)
is shared by every case of the run. Before each
case whose `connection` is such a URL the adapter takes an inventory of the server (Qdrant: collections and aliases;
PostgreSQL: the databases, and in each the tables, views, extensions, text search configurations and schemas outside
the system ones; Milvus: the databases, and in each the collections, aliases and snapshots; Elasticsearch: indices,
aliases, data streams, index and component templates, ingest pipelines, snapshot repositories, snapshot lifecycle
policies and roles that are not reserved, never a system object whose name starts with "."; Chroma: the databases of
the tenant `default_tenant`, and in each the collections; Weaviate: collections, aliases and the tenants of
multi-tenant collections; OpenSearch: indices, aliases, index and component templates, ingest and search pipelines,
snapshot repositories and their snapshots, snapshot management policies (`_plugins/_sm`) and roles that are neither
reserved, static nor hidden (`_plugins/_security`), never a system object whose name starts with "."; Redis:
query-engine indexes (`FT._LIST`), their aliases (`FT.ALIASLIST`), their synonym groups (listed only), every key of
database 0 (SCAN) and the ACL users; MongoDB: the databases other than `admin`, `config` and `local`, and in each the
collections and views (never `system.*`), the ordinary and search indexes of each collection, the users and the roles;
Vespa: the active application, as its session, and the document count of each deployed type; Oracle: the connecting
user's own tables, views, indexes (`index@table:type`, vector and Oracle Text indexes included), sequences, Oracle Text
preferences and the roles it created (`USER_ROLE_PRIVS` with the admin option), read from the `USER_*` views only, so
never another schema, and never an object Oracle creates for an index or a constraint (`DR$`, `DR#`, `VECTOR$`, `SYS_`,
`ISEQ$$_`, `BIN$`, `MLOG$_`, `RUPD$_`); Pinecone: the project's index names), and after the case it
drops whatever is new, so no case sees another case's objects and the run leaves the server as it found it
(`tcklib/servers.py`). Objects that existed before a case are not touched; a case that drops one is not repaired. The
adapter's log lists what each reset dropped (names only). A failing inventory or reset fails the case with that
reason. Credentials come from `VECDSL_QDRANT_API_KEY`, `VECDSL_PGVECTOR_PASSWORD`, `VECDSL_MILVUS_TOKEN`,
`VECDSL_ELASTICSEARCH_PASSWORD` (user `elastic`) or `VECDSL_ELASTICSEARCH_API_KEY`, `VECDSL_CHROMA_TOKEN` and
`VECDSL_WEAVIATE_API_KEY`, `VECDSL_OPENSEARCH_PASSWORD` (user `admin` or `VECDSL_OPENSEARCH_USER`) and
`VECDSL_REDIS_PASSWORD` (the default user or `VECDSL_REDIS_USER`), `VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD`
(authentication database `admin`), `VECDSL_VESPA_TOKEN`, and are never written to the log or the report; Vespa's config
server is `VECDSL_VESPA_CONFIG_URL` (default the URL's host with port 19071); Weaviate's gRPC port is
`VECDSL_WEAVIATE_GRPC_PORT` (default 50051), which the adapter passes as the option `grpcPort`. A reset cannot reach a
tenant a case created on Chroma (Chroma has no API that lists or deletes tenants; the generated programs create none)
or a Weaviate backup (no API deletes one; the kit's programs make none), or a Redis synonym group added to an index
that existed before the case (FT.SYNUPDATE adds, nothing removes; a new index goes with its groups; the samples create
none). A Redis reset drops a new index without its documents (`FT.DROPINDEX` without `DD`) and then deletes the new
keys with UNLINK in batches; it never runs FLUSHALL or FLUSHDB, so keys that were there before stay. A MongoDB reset
removes, in this order, the new search indexes and ordinary indexes of kept collections, new views, new collections,
the new users and roles of each database (all of them in a database the case created, with `dropUser` and `dropRole`)
and new databases; it never writes to `admin`, `config` or `local` and never drops a database that existed. A Vespa node
deploys whole application packages (every DDL statement replaces the application), so the TCK needs a node of its own:
the inventory refuses a node whose application is not a vecDSL package (no content cluster `vecdsl`); a case that
changed nothing costs nothing; after a case that deployed an application on a node without one, the reset deletes the
documents of every deployed type and removes the application, then waits until it is gone (at most 300 s); an
application that existed before the case and was changed by it is reported, not restored. An Oracle reset
drops, in this order, the new indexes of kept tables (a domain index with `FORCE`), new views, new tables (`CASCADE
CONSTRAINTS PURGE`, which takes their indexes and Oracle Text tables along), new sequences, new Oracle Text preferences
(`CTX_DDL.DROP_PREFERENCE`) and new roles. A Pinecone reset deletes only the indexes created after the inventory (an
index created with deletion protection gets it disabled first) and waits until they are gone (at most 300 s); an index
that existed is never touched, so a project shared with other work is safe as long as it holds no index named like the
kit's collections. Pinecone index names are the collection's
lower-case words joined by `-` (`booksCopy` is `books-copy`). Milvus Lite (`vecdsl:milvus:lite:<file.db>`) is not a server: like a folder target, each case gets a fresh
file (`vecdsl:milvus:lite:{tmp}/tck.db`).

Where a check opens connections to a "fresh instance" (below), a server URL stays the same URL: the fresh instance of
a server is the server after the reset. A check that wraps the application's own client builds it from the URL the
way an application would (`QdrantClient(url=..., api_key=...)`, `psycopg.connect(...)`, `MilvusClient(uri=...,
token=...)`, `Elasticsearch(url, basic_auth=...)`, `chromadb.HttpClient(host=..., port=...)`,
`weaviate.connect_to_custom(...)`, `OpenSearch(hosts=[url], http_auth=...)`, `redis.Redis(host=..., port=...,
password=...)`, `MongoClient(url, username=..., password=..., authSource="admin")`,
`oracledb.connect(user=..., password=..., dsn=...)`, `Pinecone(api_key=..., host=url)`, and for Vespa the generated
runtime's own `Client(url, config_url, token, timeout)`, which the driver wraps). The runtime's Vespa `Client` holds no
connection (urllib per request) and its `close()` changes nothing: T-CONN-1 reads the mark the driver's `close()` sets on
an owned client, and T-CONN-3's wrapped half passes when the wrapped client stays valid after the application's
`close()`. Vespa has no SDK: T-VER-2 is skipped as not applicable and T-VER-3 checks that the generated
`requirements.txt` pins nothing. MongoDB answers a read of a missing collection with no documents, so T-EXEC-3
and T-ERR-1 take `tck_order` with a `collMod` of the missing collection as the statement that fails at the vendor
(`order_program`). chromadb-client marks a closed client but keeps answering on it, so T-CONN-1 and T-CONN-3 read a
Chroma client's own closed mark. redis-py's `close()` is not terminal either (the next command takes a new connection
from the pool): T-CONN-1 reads a single-connection client's own mark (the connection it gave up), and T-CONN-3's
wrapped half on Redis ends the driver's own connection with `CLIENT KILL ID` after the application's `close()` and
reports that the application's client and the wrapped connection still answered after that `close()`.

## Execute checks without kit data

Until the runner sends cases for them (`tcklib/execute.py`), an Execute
check reaches the adapter as one case without steps and with `connection` set to `--url`. The adapter then verifies
the check itself against a fresh instance of the URL's kind (`:memory:` stays; a file or folder moves to a fresh
temporary folder; a server URL stays, see "Server targets") and answers `pass` or `fail` with its reason, or `skip`
naming what is missing. The kit's read-only program of T-EXEC-5 is `tck_readonly` (three `list` statements), or
`tck_readonly_aliases` for a target without logical databases (Qdrant and Weaviate refuse `list databases`;
Elasticsearch and OpenSearch, which have no logical databases either, list the name prefixes of their indices for
`list databases`, so they take `tck_readonly`; Redis lists the name prefixes of its query-engine indexes in database
0, the only database the Query Engine indexes, so it takes `tck_readonly` too; MongoDB has databases; Vespa lists the
name prefixes of its document types and answers empty lists on a node without an application; Chroma has databases). On a target that makes a full-text field the record's document (Chroma), the
equality test of `tck_exec` on that field with a bound value is refused by the generator (VC003: its document pattern
is built from a literal), so T-SEC-2 and the refused write of T-EXEC-5 take `tck_exec_plain`, the same program with a
plain `title` (`tcklib/execute.py`, `exec_program`). A case whose URL
names a vendor without an installed driver is skipped with that reason.

T-INS-4 and T-INS-5 (the recorder, SPEC 13 item 5) are performed and judged by the adapter: the recorder's file is
read only by the host. The kit gives the programs (`tck_ins`; the target's `tck_exec` or `tck_exec_plain`, and its
order program for the failing statement `countMissing`) and the sentinels (`INS_SENTINELS`). T-EXEC-7 has kit data:
the steps, rows and values of `tck_visibility` (D26), which the adapter answers with its generic steps. The three
adapters implement all three.

## T-EXEC-6

Cancellation needs a statement that is running and a second thread, which steps cannot express, so the runner sends
two cases per target without kit data (`tcklib/execute.py`) and the adapter performs and judges them on `tck_slow`
(a bulk import of 100000 rows):

| case | what the adapter does | pass when |
|---|---|---|
| `running@<target>` | `cancel()` from a timer thread 200 ms into `bulkLoad` | `features().cancel` true: the statement raises `VT002` (`VdbcTimeoutError`, transient, detail `vecdsl.cancelled`) whose cause is the vendor's interrupt error (not a VDBC error), and the connection counts rows afterwards; false: `cancel()` raises `VC007` and the import runs to its end |
| `not-started@<target>` | one `execute()` of the whole program; a listener calls `cancel()` when `createItems` has ended | true: the execution stops with `ExecutionError` `VT002` at `bulkLoad`, completed `dropItems` and `createItems`, the statement's own `VT002` has no vendor cause, and the driver received no plan for `bulkLoad`; false: `cancel()` raises `VC007` and every statement runs |

## Verdicts

| adapter status | runner verdict |
|---|---|
| `skip` | skip, with the adapter's reason |
| `fail` | fail, with the adapter's reason and any differences the runner finds |
| `pass` | pass when the observed values match the case's expected values (or the check has no kit data); otherwise fail, with the differences |

The runner skips a case without sending it when the check is not applicable to the host (`CHECKS.md`) or when the kit
cannot state an expectation (the reason is in the report).

## Host adapters

| host | adapter | levels |
|---|---|---|
| Python | `tools/python_adapter.py` | Core, Execute |
| TypeScript | `vdbc-typescript/tck/adapter.mjs` (`node vdbc-typescript/tck/adapter.mjs` as the `--adapter` value, after `npm ci && npm run build` in `vdbc-typescript/core`) | Core; Execute for the vendors with a built TypeScript driver (`vdbc-typescript/drivers`: duckdb and lancedb; qdrant and pgvector); an Execute case of another vendor is answered `skip` |

The TypeScript adapter binds `{"$host": "non-json"}` as a function, and reports error classes by their TypeScript names (`InternalError` for `VI000`, `BindingError` for every `VB` code, vdbc.d.ts).

At level Execute the TypeScript adapter registers every built driver of `vdbc-typescript/drivers` (npm has no discovery, so T-REG-3 checks `registerDriver` and the package's exported `driver`) and answers the Execute checks in `vdbc-typescript/tck/execute.mjs`, the branches of the Python adapter for the same vendors. It reads the programs and constants of `tcklib/execute.py` from that file. Differences, each for a reason: T-VER-2 installs the old SDK with npm next to a copy of the driver and the core and connects in a child Node process; T-VER-3 compares the driver's range with the generated `package.json`; T-CAP-4 expects `async` "native" (D4); error classes are vdbc.d.ts's (`VendorError` for every `VE` code, `TimeoutError`, `ConnectionError`). The host option `observed=<file>` appends the observed results of every results case as JSON Lines, for run-to-run comparisons.

Server targets in the TypeScript adapter: with `--url` naming a Qdrant or PostgreSQL server, every case uses that server, and the adapter takes the server's inventory before the case and drops what the case created after it with `tcklib/servers.py`, run unchanged by `vdbc-typescript/tck/server_reset.py` (JSON Lines over standard input and output), so both hosts reset a shared server in one way. The helper's Python is the host option `python=<interpreter>`, else `VECDSL_TCK_PYTHON`, else the repository's `.venv-vdbc`, else `python`; it needs qdrant-client and psycopg, which the Python adapter's venv has. Differences from the Python adapter, each for a reason: `@qdrant/js-client-rest` has no local mode, so `vecdsl:qdrant::memory:` and `local:` URLs are refused with `VC007`; its `QdrantClient` has no `close()`, so T-CONN-3 expects a wrapped Qdrant client to stay valid after the application is done with it (as the Python adapter does for Vespa) and T-CONN-1 probes the closed mark the driver sets on an owned client; node-postgres has no autocommit switch, so T-CONN-2 on pgvector checks the transaction status instead of psycopg's autocommit.

Chroma and Weaviate in the TypeScript adapter: both are server targets, reset between cases as above (`tcklib/servers.py` knows them). Their branches are in `vdbc-typescript/tck/execute_chroma_weaviate.mjs` (the old SDKs of T-VER-2, the T-REG-2 options, the application clients of wrap, T-SPI-1 as `chroma_spi1` and `weaviate_spi1`, the gRPC port from `VECDSL_WEAVIATE_GRPC_PORT`, and the skip of a Weaviate results case that stops at a backup an earlier run left); `execute.mjs` and `adapter.mjs` call them from one line each.

OpenSearch and Redis in the TypeScript adapter: both are server targets, reset between cases as above (`tcklib/servers.py` knows them; the reset venv needs opensearch-py and redis). Their branches are in `vdbc-typescript/tck/execute_opensearch_redis.mjs` (the old SDKs of T-VER-2, the T-REG-2 options, the application clients of wrap, T-SPI-1 as the Python adapter's `check_spi1_calls` for both); T-SPI-2 on OpenSearch injects the refusal into `request` as on Elasticsearch. Differences from the Python adapter, each for a reason: the Node clients' `close()` is terminal (opensearch-py's and redis-py's are not), so T-CONN-1 and T-CONN-3 need no closed marks; a wrapped Redis connection runs on a RESP2 duplicate of the application's client and is valid only while that client is open, so T-CONN-3 needs no CLIENT KILL.

Milvus and Elasticsearch in the TypeScript adapter: `milvus` and `elasticsearch` are vendors with a built TypeScript driver as well, and their servers are reset between cases in the same way (the helper's Python needs pymilvus and elasticsearch). Differences from the Python adapter, each for a reason: `@zilliz/milvus2-sdk-node` has no embedded mode, so `vecdsl:milvus:lite:<file.db>` is refused with `VC007` (the Python adapter runs such a URL on Milvus Lite) and the Milvus cases need a server; the application clients of T-CONN-1 to T-CONN-3 are a `MilvusClient` and a `Client` of `@elastic/elasticsearch` (its CommonJS build), closed with `closeConnection()` and `close()`; T-SPI-1 wraps the runtime's camel-case functions and, for Milvus, `MilvusClient.prototype`'s `search`, `hybridSearch` and `createCollection` (the Node SDK takes `fields` and `index_params` where pymilvus takes a schema object); T-SPI-2 injects the refusal into `request()` on Elasticsearch, as the Python adapter does; T-VER-2 installs `@zilliz/milvus2-sdk-node@2.6.17` and `@elastic/elasticsearch@9.4.3`, the previous minor of each SDK.

MongoDB and Vespa in the TypeScript adapter: `mongodb` and `vespa` are vendors with a built TypeScript driver, server targets reset between cases as above (`tcklib/servers.py` knows them; the helper's Python needs pymongo). Their branches are in `vdbc-typescript/tck/execute_mongodb_vespa.mjs` (the old SDK of T-VER-2, `mongodb@7.8.0`; the T-REG-2 options; the application clients of wrap; Vespa's config server from `VECDSL_VESPA_CONFIG_URL`; T-SPI-1 as `_mongo_call` and `_vespa_call`; T-SPI-2 into MongoDB's `aggregate()`), called from one line each in `execute.mjs`. Differences from the Python adapter, each for a reason: the generated Vespa TypeScript uses Node's fetch and no vendor SDK, so T-VER-2 is skipped as on the Python host and T-VER-3 checks that the generated `package.json` pins nothing (the Python adapter checks `requirements.txt`); the application client of Vespa's T-CONN checks is a `Client` of the driver's compiled runtime (the Python adapter's is the runtime's own class), which has no closed state, so T-CONN-3 expects the wrapped client to stay valid, as on the Python host.

Oracle and Pinecone in the TypeScript adapter: `oracledb` and `pinecone` are vendors with a built TypeScript driver, server targets reset between cases as above (`tcklib/servers.py` knows them; the helper's Python needs python-oracledb for Oracle, and for Pinecone the repository's Python core and Pinecone driver with the pinecone SDK, since servers.py reads the project's indexes through `vecdsl_pinecone_runtime`). Their branches are in `vdbc-typescript/tck/execute_oracledb_pinecone.mjs` (the old SDKs of T-VER-2, `oracledb@7.0.1` and `@pinecone-database/pinecone@9.1.0`; the T-REG-2 options; the application clients of wrap; T-SPI-1 as the Python adapter's SQL branch for Oracle and `_pinecone_call` for Pinecone; T-SPI-2 into Oracle's `value()` and Pinecone's `count()`), called from one line each in `execute.mjs`. Differences from the Python adapter, each for a reason: the TypeScript SDK's `Pinecone` has no `close()`, so the application client of T-CONN-1 cannot be closed and a connection's `close()` marks an owned client instead (the probe honours the mark, as for Qdrant); the SDK keeps one index-host cache per process (keyed by API key and index name), so on the Python driver's stub, which gives a re-created index a new port, a case that reads an index another process deleted meets the old port (on a project an index keeps its host).

## A minimal adapter

`tools/dummy_adapter.py` answers `hello`, `skip` for every case and `bye`. A host adapter keeps that loop and replaces
the `case` branch with: open a registry or connection, perform `inputs.steps`, fill `observed` with the views `observe`
names, answer `pass` (the runner then compares) or `skip` with a reason for checks it does not implement yet.
