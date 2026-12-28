# Troubleshooting the TCK

Problems seen when running the kit, and what to do. The commands are for Git Bash on Windows unless a line says
otherwise; on Linux and macOS use `.venv-vdbc/bin/python` where these use `.venv-vdbc/Scripts/python.exe`.

## Every case is skipped with "No module named 'vecdsl'"

On Windows a venv's `python.exe` is a redirector that starts the base interpreter, and the runner resolves a bare
`python` in `--adapter` to the base installation, which has no `vecdsl`. Launch the adapter with the venv's interpreter
by its path:

```
.venv-vdbc/Scripts/python.exe vdbc-tck/run_tck.py --host python \
  --adapter ".venv-vdbc/Scripts/python.exe vdbc-tck/tools/python_adapter.py" --level core
```

Create the venv with `python -m venv .venv-vdbc` (the `py` launcher is not needed).

## "jar does not exist" in a self check

The self checks start child processes in other folders, so a relative `VECDSL_CLI_JAR` points nowhere there. The
adapter makes the variable absolute when it starts; setting it absolute yourself also works:

```
export VECDSL_CLI_JAR="$(pwd -W)/vecdsl-cli/target/vecdsl-cli.jar"
```

## T-INS-2: PermissionError [WinError 32]

Windows refuses to delete a folder or open a file that another process holds. The check runs a child process in a
fresh folder and lists the folder afterwards; the folder must not be a `TemporaryDirectory` (or a
`NamedTemporaryFile` handed to the child) whose cleanup races the toolchain process the child started. Now the adapter
creates the folder with `mkdtemp`, has the child stop its toolchain process before it exits, lists the folder after
the child has exited, and removes it last with retries; a folder that cannot be removed stays in the temp folder and
is logged. If the check still fails with WinError 32, the message names the file: send it with the adapter log
(`vdbc-tck/work/adapter-python.log` or the `--out` folder).

## T-TC-2: four toolchain starts instead of three

On Windows `TerminateProcess` returns before the process's pipes are closed. A request sent in between sees the end of
file, and the bridge restarts the toolchain in the middle of the check's next step, so the check's in-flight kill hit
the replacement (four starts). Each kill step waits until the process has exited and its output has
reached end of file before the next step, and the in-flight kill fires once and waits for the process. The lifecycle
log (`toolchain-lifecycle-python.log` in the evidence folder) lists every `toolchain.start` and `toolchain.exit` with
its process id; send it if the count is still wrong.

## Execute against a server: leftovers, credentials

- Start the servers with the generated docker-compose files:
  `docker compose -f org.ftn.vecDSL.tests/generated/qdrant/docker-compose.yml up -d` (and `.../pgvector/...`). The
  pgvector compose file refuses to start without `VECDSL_PGVECTOR_PASSWORD`; the Qdrant one uses
  `VECDSL_QDRANT_API_KEY`, or the placeholder `vecdsl-local-key` when it is not set. Export the same values in the shell
  that runs the TCK: the drivers and the adapter read them from the environment.
- The adapter drops what each case created (ADAPTER.md, "Server targets"); objects that were on the server before the
  run are left alone. A run interrupted in the middle of a case can leave that case's objects: the next run leaves
  them alone too (they are in its first inventory). `docker compose ... down -v` removes everything.
- `UserWarning: Api key is used with an insecure connection` comes from qdrant-client when a key travels over
  `http://`, as with the local compose server; it does not show the key.
- A case that fails with "the reset of the server between cases failed" could not list or drop the server's objects:
  check that the server is up and the credentials are exported.

## Milvus and Elasticsearch servers

- `docker compose -f org.ftn.vecDSL.tests/generated/milvus/docker-compose.yml up -d --wait` starts Milvus 3.0.4
  standalone with etcd and MinIO (port 19530); the first start takes about a minute and a half (the health check's
  `start_period` is 90 s). It has no authentication, so `VECDSL_MILVUS_TOKEN` stays unset (an unset variable means no
  token). Put the import file in place before the first start: the compose file's `import-files` service copies
  `./import` into the bucket `a-bucket/vecdsl/`, where `milvus_full`'s `serverImport` reads `vecdsl/books.jsonl`, but
  the generator writes only the compose file (`environment/import/` stays in the generator's folder), and Docker
  creates an empty `import` folder for a missing one. Without the file `milvus_full` stops at `serverImport` with "The
  specified key does not exist ... key=vecdsl/books.jsonl". To put it in place, also after a start without it:

  ```bash
  mkdir -p org.ftn.vecDSL.tests/generated/milvus/import
  cp org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus/environment/import/books.jsonl org.ftn.vecDSL.tests/generated/milvus/import/
  docker compose -f org.ftn.vecDSL.tests/generated/milvus/docker-compose.yml run --rm import-files
  ```
- `docker compose -f org.ftn.vecDSL.tests/generated/elasticsearch/docker-compose.yml up -d --wait` refuses to start
  without `VECDSL_ELASTICSEARCH_PASSWORD` (the password of user `elastic`); export the same value in the shell that
  runs the TCK. If the container exits at once under Docker Desktop with WSL2, raise `vm.max_map_count` as the compose
  file's comment says (`wsl -d docker-desktop sysctl -w vm.max_map_count=262144`).
- pymilvus logs every failed call it re-raises (`[ERROR][_log_rpc_error]: RPC error: ...`) on standard error, for
  example for the missing collection of T-ERR-1. These lines are pymilvus's; the case's verdict is in the report.
- The Elasticsearch reset never touches indices, templates, pipelines or roles whose name starts with "." or that are
  reserved: the server's own objects were there before the run.

## Chroma and Weaviate servers

- `docker compose -f org.ftn.vecDSL.tests/generated/chroma/docker-compose.yml up -d --wait` starts Chroma 1.5.9 on
  `127.0.0.1:8000` (HTTP only; the open-source server has no authentication, so `VECDSL_CHROMA_TOKEN` stays unset). Data
  is in the named volume `chroma-data`; the compose file mounts no file from the repository.
- `docker compose -f org.ftn.vecDSL.tests/generated/weaviate/docker-compose.yml up -d --wait` starts Weaviate 1.40.4
  with HTTP on 8080 and gRPC on 50051 (the v4 client needs both; a firewall that lets only 8080 through gives
  "WeaviateGRPCUnavailableError" at connect). Anonymous access, so `VECDSL_WEAVIATE_API_KEY` stays unset. Data and
  backups are in the named volume `weaviate_data`; no file from the repository is mounted. Set
  `VECDSL_WEAVIATE_GRPC_PORT` only when the gRPC port is mapped elsewhere.
- Ports 8000, 8080 and 50051 must be free: another Chroma, Weaviate or a development server on 8000 or 8080 makes
  `up` fail with "port is already allocated". `docker compose ... down -v` removes the data.
- A Chroma tenant cannot be listed or deleted through its API, so the reset leaves a tenant a case created; the kit's
  programs create none. A Weaviate backup cannot be deleted through its API, and `weaviate_full` creates the backup
  `nightly`: the sample runs once per server volume. The recorder then reports `NOT RECORDED weaviate_full@weaviate:
  ... backup "nightly" already exists`, and the second results case of the file is skipped with that reason
  (ADAPTER.md). `docker compose ... down -v`, then `up`, gives a volume without it.
- `AuthlibDeprecationWarning: The httpx module is deprecated` on standard error comes from a dependency of
  weaviate-client; harmless.
- `capabilities().versions().server` of Chroma 1.5.9 is `1.0.0`: `GET /api/v2/version` answers the HTTP API's version,
  not the release's.

Without Docker: `pip install chromadb==1.5.9` into a venv of its own (it conflicts with chromadb-client) and
`chroma run --path <folder> --port 8000` is the same server; for Weaviate, the release binary that weaviate-client's
`connect_to_embedded(version="1.40.4")` downloads can be started with the compose file's environment plus
`CLUSTER_ADVERTISE_ADDR=127.0.0.1` on a machine without a private IP address. Neither is the image: re-record
against the compose servers before committing results.

## OpenSearch and Redis servers

Heavy containers one at a time: stop one compose file before starting the next.

- `VECDSL_OPENSEARCH_PASSWORD` must be set before `docker compose -f org.ftn.vecDSL.tests/generated/opensearch/docker-compose.yml
  up -d --wait` (compose refuses to start without it). OpenSearch checks it on the first start of a volume: 8 to 100
  characters with an uppercase letter, a lowercase letter, a digit and a special character, rated strong and not
  similar to "admin"; a weak password stops the container (`docker logs` shows the reason). In Git Bash, single quotes
  keep a `$` or `!` of the password out of the shell. A changed password applies only to a fresh volume: `down -v`
  first.
- OpenSearch listens on `127.0.0.1:9201` (9201, so it never collides with Elasticsearch on 9200), HTTP without TLS,
  with the security plugin's demo configuration (user `admin`). The container needs about 2 GB: with WSL2, "max virtual
  memory areas vm.max_map_count [65530] is too low" in the log is fixed with `wsl -d docker-desktop sysctl -w
  vm.max_map_count=262144`.
- The compose file turns off the security audit log and the query insights indices, which `list collections` would
  show; a server started otherwise lists `security-auditlog-*` or `top_queries-*` indices in the first case and the
  results cases differ.
- `VECDSL_REDIS_PASSWORD` must be set before `docker compose -f org.ftn.vecDSL.tests/generated/redis/docker-compose.yml
  up -d --wait`: it is the default user's `requirepass`, and `REDISCLI_AUTH` for the health check. The compose server
  listens on `127.0.0.1:6379`; another Redis there makes `up` fail with "port is already allocated". `redis-cli -a ...
  MODULE LIST` shows `search` and `ReJSON`; without them every FT command answers "unknown command".
- The Query Engine indexes database 0 only, so a VDBC URL with `/1` (or any number but 0) is refused at `connect`.
- A Redis reset deletes only the keys a case created (SCAN before and after); keys that were in database 0 before the run
  stay and appear in the samples' scans and counts if their prefix matches. Start the TCK on an empty server (`DBSIZE`
  answers 0, `FT._LIST` an empty list).

Without Docker: Redis 8.10.3 from its GitHub source (`make BUILD_TLS=yes`), RediSearch v8.10.1 (`./build.sh`
with its submodules, the boost headers of the system) and RedisJSON v8.10.0 (`cargo build --release`), loaded with
`--loadmodule`. The same release and module refs as the image, not the image:
re-record against the compose server before committing results. OpenSearch needs Docker.

## MongoDB and Vespa servers

One heavy container at a time: `docker ps` empty before each `up`.

- MongoDB: `VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD` must be set before `docker compose -f
  org.ftn.vecDSL.tests/generated/mongodb/docker-compose.yml up -d` (compose refuses to start without them); they create
  the root user on the first start of a volume, so a changed password needs `down -v` first. The image
  `mongodb/mongodb-atlas-local:9.0.4` runs mongod and mongot as a single-node replica set on `127.0.0.1:27017`; the URL
  needs `?directConnection=true` (the replica set's member name is the container's host name, which the host cannot
  resolve). Healthy means mongod, mongot and the init scripts are ready: wait with `docker compose ... up -d --wait
  mongodb` (the only service) or `docker inspect --format '{{.State.Health.Status}}'`.
- Every write into a collection with search indexes waits until mongot shows it (D26), so writes take longer than on
  mongod alone (one probe per search index, 250 ms between polls). A VT000 with the vendor code `vecdsl.visibility`
  means mongot did not catch up within 60 s: check `docker logs` for mongot errors and Docker's memory (the compose file
  gives the container 3 GB).
- A MongoDB reset never drops a database that existed before the run; start the TCK on a fresh volume (`down -v`) so
  `list databases` shows only what the cases create.
- Vespa: the node needs about 6 GB (the compose file's `mem_limit`) and nothing else running; give Docker Desktop at
  least 8 GB. `docker compose -f org.ftn.vecDSL.tests/generated/vespa/docker-compose.yml up -d --wait vespa` waits for the
  config server's health; the query endpoint (`127.0.0.1:8090`) answers only after the first deployment, which takes a
  minute or more. The config server is `127.0.0.1:19071`.
- Vespa blocks feeding when the node's disk passes 75 percent (the feed block): writes then answer HTTP 507 ("Disk
  limit reached"), VE001. Docker Desktop's virtual disk counts, not the host's free space: `docker system df`, prune
  unused images, or give the disk more room.
- The TCK and the recorder need a Vespa node of their own: the driver refuses a node that runs an application which
  is not a vecDSL package (no content cluster `vecdsl`) unless `allowReplace` is true, and the kit refuses it always.
  After a run, `GET http://127.0.0.1:19071/application/v2/tenant/default/application/` answers `[]`.

Without Docker: no route (mongot has no stand-alone download).

## Oracle and Pinecone servers

- Oracle: `VECDSL_ORACLEDB_PASSWORD` (the password of user `VECDSL`) and `ORACLE_PWD` (SYS) must be set before
  `docker compose -f org.ftn.vecDSL.tests/generated/oracledb/docker-compose.yml up -d`; the first start of a volume
  creates the database (several minutes; the log says `DATABASE IS READY TO USE!`), then the setup script creates the
  user and writes `VECTOR_MEMORY_SIZE` and `INMEMORY_SIZE` to the SPFILE, which take effect only after one `docker
  compose ... restart`. Without the restart, `CREATE VECTOR INDEX ... ORGANIZATION INMEMORY NEIGHBOR GRAPH` (HNSW)
  fails with an ORA- error about the vector memory pool (VE000; generator MAPPING.md, R9). A volume keeps the first passwords: `down -v`
  before changing them.
- Oracle Free limits itself to two CPU cores and 2 GB of memory: give Docker Desktop at least 6 GB and run nothing else
  heavy. ORA-12514 (service unknown) right after a start means the PDB is not open yet: wait for the health check.
- ORA-01017 at `connect` is a wrong password or a volume created with another one; VN000 with DPY-6005 means the
  listener does not answer (container down or still starting).
- The kit resets only the `VECDSL` schema (USER_* views): objects of other schemas, the SYS objects and the database's
  own users stay. `DR$...` tables belong to Oracle Text indexes and `VECTOR$...` tables to vector indexes; dropping the
  index or its table removes them.
- Pinecone: the API key is read from `VECDSL_PINECONE_API_KEY` and is never printed; set it in the shell, not on the
  command line of a tool that logs its arguments. The Starter plan holds five indexes: the kit's cases create at most
  a few at a time and delete them after each case, but indexes of your own count against the five.
- A VT000 with the vendor code `vecdsl.visibility` on Pinecone means a write did not become visible to searches or
  filtered fetches within `VECDSL_PINECONE_WAIT_SECONDS` (60 s): Pinecone serverless was slow to apply it; run again or
  raise the limit. An index that does not become ready within `VECDSL_PINECONE_INDEX_TIMEOUT` (300 s) is the same code.
- HTTP 402 or 403 from Pinecone on a backup, restore, import or a sixth index usually means a plan limit (VE000 or
  VN000); the samples leave the paid-plan constructs out of the runnable programs.
- Pinecone Local is gone (end of life on 7 October 2026). The compose file's Prism mock needs
  `VECDSL_PINECONE_WAIT_SECONDS=0` and `VECDSL_PINECONE_INDEX_TIMEOUT=0` (it reports no log position and never reports
  an index as deleted) and proves request shapes only; it answers with the specification's examples, so a statement can
  fail after its request (the example document `doc-1` is not an integer key).

Without Docker: install Oracle Database Free; the Oracle driver ran on a fake connection and one real thin-mode
connect to a closed port. Pinecone ran against the tests' in-memory stub and Prism 5.14.2 from npm.

## Milvus without a server

`--url "vecdsl:milvus:lite:{tmp}/tck.db"` runs the Milvus cases in Milvus Lite (`milvus-lite`, the driver's `[lite]`
extra), a fresh file per case. It is not the server: the statements of `milvus_full` it refuses, and the demo values
that differ, are listed in `vdbc-python/drivers/milvus/README.md`. Re-record the Milvus results against the server
before committing (`tools/record_results.py --target milvus --url vecdsl:milvus:http://localhost:19530`).

## Qdrant without a server

`--url vecdsl:qdrant::memory:` runs the Qdrant cases in qdrant-client's local mode, a fresh in-memory instance per
connection. It is not the server: payload indexes are not used (a `UserWarning` says so), and shard keys,
optimizations and snapshots raise `NotImplementedError` (see `vdbc-python/drivers/qdrant/README.md`). The recorded
results of the Qdrant samples say which engine produced them (`recorded.engine`); re-record them against the server
before committing (`tools/record_results.py --target qdrant --url vecdsl:qdrant:http://localhost:6333`).
