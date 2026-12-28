# VDBC and vecDSL: versions, compatibility and the breaking-change check

The rules are decision D36 (DECISIONS.md) and SPEC.md, section 5, items 8 to 11. This file lists every public contract
with its version marker and its checks, says what to do when a change touches one, and holds the compatibility matrix
of the current tree, which `vdbc/api/check/api_check.py matrix --write` generates and CI keeps in step with the tree.

## 1. The contracts

A contract is anything another program depends on: code that calls it, implements it, sends it or reads it. "Marker" is
where its version is written; "run time" is what refuses an incompatible peer while running; "CI" is what refuses an
incompatible change before it is merged (`.github/workflows/api.yml`, contract ids of `api_check.py`).

| contract | source of truth | marker | run time | CI |
|---|---|---|---|---|
| VDBC API, Python | `vdbc/api/python/vecdsl/{__init__,vdbc,aio}.pyi` | `apilevel` (`vdbc-0.1`) | stubtest (the core against the stubs, `ci/drivers.sh`) | `api.python` |
| Driver SPI, Python | `vdbc/api/python/vecdsl/spi.pyi` | `apilevel` | the core refuses another `vdbc_version` or vecDSL range, or a driver that declares none (`VI000`, D40) | `spi.python` |
| VDBC API, TypeScript | `vdbc/api/typescript/vdbc.d.ts` | `VDBC_VERSION` (`"0.1"`) | `conformance.test.ts` (the core against the declarations) | `api.typescript` |
| Driver SPI, TypeScript | `vdbc.d.ts`, section "Driver SPI" | `VDBC_VERSION` | `VI000` on another `vdbcVersion` or vecDSL range | `spi.typescript` |
| VDBC API, Java | `vdbc/api/java/org/ftn/vecdsl/vdbc` | `Vdbc.VERSION` (`"0.1"`) | the core compiles against the sketch (`java-core.sh`) | `api.java` |
| Driver SPI, Java | `vdbc/api/java/org/ftn/vecdsl/vdbc/spi` | `Vdbc.VERSION` | `VI000` on another `vdbcVersion` or vecDSL range | `spi.java` |
| IR schema | `spec/ir/vecdsl-ir-<x.y>.schema.json` | `"vecdsl-ir"` of a document, the file's version | `VV002` (an IR outside the core's range) | `ir.schema` (a version file only widens, a new minor widens its predecessor) |
| toolchain protocol | `vecdsl-cli/PROTOCOL.md` | `protocol` of `initialize` (`"1"`) | the cores refuse another protocol (`VI000`, `vecdsl.toolchain.protocol`), language or IR outside their range, other coverage indexes (`vecdsl.toolchain.coverage`) | `protocol.serve`; `live`: the jar's answers against the document, the IR hash of the example program |
| module manifest | PROTOCOL.md, section 6 | `language`, `toolchain` in the manifest | the cores check `irHash` | part of `protocol.serve` and `live` |
| canonical JSON and IR hash | PROTOCOL.md, section 5 | none of its own (the protocol's) | module cache keys | `live` (the example's hash) |
| TCK adapter protocol | `vdbc-tck/ADAPTER.md` | `Protocol version`, `protocol` of `hello` (1) | the runner stops another protocol (exit status 2) | `protocol.tck-adapter`; `live`: run_tck.py's messages against the document |
| error codes and details | SPEC 8.2; details named in SPEC; `@vecdsl/toolchain` error codes | the VDBC version | the TCK's code checks | `errors` |
| coverage index format | `org.ftn.vecDSL/.../coverage/index/<vendor>.json` | none; the content by `sourceSha256` | `VI000` on another index (D20); T-CAP-1 | `coverage-index` (keys, types and status values) |
| environment variables | what the cores, drivers, launchers, vecdsl-mcp and the extension read | the VDBC version | none | `env` |
| CLI of vecdsl-cli | `vecdsl --help` (commands, flags, exit codes) | the vecdsl-cli version | none | `cli` (with a jar, in `api-live`) |
| MCP tools | `vecdsl-mcp/src/vecdsl_mcp/server.py` | vecdsl-mcp version | none | `mcp` |
| VS Code extension settings and commands | `vscode-vecdsl/package.json` | extension version, CHANGELOG.md | none | `editor` |
| recorder (JSON Lines) | SPEC 13, item 5 | `v` (1), `RECORDER_FORMAT` in each core | the TCK compares recordings as parsed JSON | `matrix` (the three cores agree); the event types in the API baselines |
| driver declarations | descriptors and package metadata | driver version, core range, VDBC, vecDSL, SDK range | `VI000`, `VN003`; pip and npm at installation | `matrix` (core ranges contain the core, SDK range equals the package pin, SPEC 5, item 3) |
| package coordinates and discovery | SPEC 6.1, items 1 and 2 | package versions | the host's discovery | `matrix` (names, `vecdsl.drivers` entry points, ServiceLoader files) |
| VDBC URL forms | SPEC 6.1, item 4; the drivers' `accepts` and READMEs | none | `VN000` on a URL no driver accepts | none: ten vendors' forms are defined only in driver READMEs |
| CLI JSON outputs | `vecdsl check --json`, `explain --json`, `coverage --json` | the vecdsl-cli version | T-CAP-1 compares `coverage --json` | none |
| editor and language server | the `vecdsl/generate` request | none | none | none |
| generated code | generator templates, the runtime libraries | the toolchain build (`build` of `initialize`) | the cores load a module only when its runtime library equals the driver's (D22, D24) | MAGMA's Category A, not an API: out of D36 |
| TCK recordings | `vdbc-tck/expected` | the kit version `vdbc-tck/0.1` | the runner owns both sides | internal to the TCK |

## 2. Policy (D36)

- Each artifact has its own semantic version; VDBC has x.y, the protocols and file formats integers, vecDSL and the IR
  follow spec/VERSIONING.md.
- Breaking: removed or renamed elements, changed signatures, a required member added to what drivers, adapters or
  applications implement or send, a removed literal, a narrowed schema, a changed code category or transient flag, a
  removed variable, flag or setting, a changed default or documented behavior. Additive: everything new that nobody has
  to implement or send.
- A breaking change is announced in the change that makes it: a SPEC Changes row or a decision, and an entry of
  `vdbc/api/baseline/announced.json`. CI refuses one that is not.
- 0.x until the contracts are declared stable: before an artifact's first publication a breaking change needs no
  version move; after it, 0.y moves to 0.(y+1). At the freeze VDBC becomes 1.0 and the cores and drivers 1.0.0.
- Deprecation: marked in every host's sketch with its version and in a SPEC Changes row, kept one minor version (from
  1.0: until the next major, at least six months), then removed as an announced breaking change.

## 3. Making a change to a contract

```
npm ci --prefix vdbc/api/check                                     # once: the TypeScript parser for vdbc.d.ts
python vdbc/api/check/api_check.py check --base-rev origin/main    # what changed, breaking or additive
python vdbc/api/check/api_check.py update                          # the baselines of the tree (commit them)
python vdbc/api/check/api_check.py announce --ref D40              # only for a decided breaking change
python vdbc/api/check/api_check.py matrix --write                  # the matrix below, after a version change
python -m unittest discover -s vdbc/api/check/tests                # the tool's own tests
```

`check` without `--base-rev` compares the tree with the committed baselines only. The CLI contract needs a jar
(`--jar` or `VECDSL_CLI_JAR`); `live` checks the serve protocol against the jar and run_tck.py against ADAPTER.md.
A first publication sets the contract's version in `vdbc/api/baseline/released.json` (RELEASING.md).

## 4. The matrix of the current tree

<!-- matrix:begin (generated by vdbc/api/check/api_check.py matrix --write; do not edit) -->

| component | version | implements | requires |
|---|---|---|---|
| VDBC (SPEC.md, vdbc/api) | 0.1 | | |
| vecDSL language and IR (spec/) | 1.1 | IR reads 1.0, 1.1 | |
| core, Python `vecdsl` | 0.2.0 | VDBC 0.1, vecDSL >=1.0,<2.0, serve protocol 1 | Python 3.11; a toolchain whose language and IR lie in >=1.0,<2.0 and whose coverage index SHA-256 equal the core's |
| core, TypeScript `@vecdsl/driver` | 0.1.0 | VDBC 0.1, vecDSL >=1.0,<2.0, serve protocol 1 | Node 22, TypeScript 5.9; `@vecdsl/toolchain` >=0.1.0 <0.2.0 (peer) |
| core, Java `io.github.evolvec.vecdsl:vecdsl-driver` | 0.1.0 | VDBC 0.1, vecDSL >=1.0,<2.0, serve protocol 1 | Java 21; vecdsl-cli jar (in-process) |
| toolchain `vecdsl-cli` (jar, `vecdsl-toolchain` wheels, `@vecdsl/toolchain`) | 0.1.0 | specification 1.1, writes IR 1.1, serve protocol 1 | Java 21 (bundled in the wheels and npm platform packages) |
| TCK kit `vdbc-tck` | 0.1 | VDBC 0.1, adapter protocol 1 | an adapter per host |
| `vecdsl-mcp` | 0.1.0 | MCP tools of baseline mcp.json | the Python core |
| VS Code extension `vscode-vecdsl` | 0.2.0 | settings and commands of baseline editor.json | a vecdsl-lsp jar (bundled or `vecdsl.lsp.jar`) |

Vendor drivers (version, the core range the package declares, the VDBC version and vecDSL range the descriptor declares, the SDK and the range the driver supports):

| vendor | host | driver | core range | VDBC | vecDSL | SDK |
|---|---|---|---|---|---|---|
| chroma | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | chromadb-client chromadb-client>=1.5.9,<1.6 |
| chroma | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | chromadb ~3.5.0 |
| chroma | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | com.google.code.gson:gson [2.13.2] |
| duckdb | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | duckdb duckdb>=2.0.0,<2.1 |
| duckdb | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @duckdb/node-api 2.0.0-r.1 |
| duckdb | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | org.duckdb:duckdb_jdbc [2.0.0.1] |
| elasticsearch | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | elasticsearch elasticsearch>=9.5.1,<9.6 |
| elasticsearch | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @elastic/elasticsearch ~9.5.1 |
| elasticsearch | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | co.elastic.clients:elasticsearch-java [9.5.6] |
| lancedb | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | lancedb lancedb>=0.41.0,<0.42 |
| lancedb | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @lancedb/lancedb ~0.41.0 |
| lancedb | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | org.lance:lance-core [14.0.2] |
| milvus | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | pymilvus pymilvus>=3.0.2,<3.1 |
| milvus | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @zilliz/milvus2-sdk-node ~3.0.6 |
| milvus | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | io.milvus:milvus-sdk-java [3.0.12] |
| mongodb | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | pymongo pymongo>=4.20.0,<4.21 |
| mongodb | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | mongodb ~7.9.0 |
| mongodb | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | org.mongodb:mongodb-driver-sync [5.14.0] |
| opensearch | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | opensearch-py opensearch-py>=3.2.0,<3.3 |
| opensearch | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @opensearch-project/opensearch ~3.10.0 |
| opensearch | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | org.opensearch.client:opensearch-java [3.10.0] |
| oracledb | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | oracledb oracledb>=26.1.0,<27 |
| oracledb | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | oracledb ~26.0.0 |
| oracledb | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | com.oracle.database.jdbc:ojdbc17 [23.26.4.0.0] |
| pgvector | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | psycopg psycopg[binary]>=3.3.8,<3.4 |
| pgvector | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | pg ~8.23.1 |
| pgvector | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | org.postgresql:postgresql [42.7.14] |
| pinecone | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | pinecone pinecone>=10.3.0,<11 |
| pinecone | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @pinecone-database/pinecone ~9.2.0 |
| pinecone | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | java.net.http the JDK's java.net.http (Java 21 or later); the generated pom.xml pins no vendor  |
| qdrant | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | qdrant-client qdrant-client>=1.20.0,<1.21 |
| qdrant | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @qdrant/js-client-rest ~1.20.0 |
| qdrant | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | io.qdrant:client [1.20.0] |
| redis | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | redis redis>=8.1.0,<8.2 |
| redis | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | redis ~6.3.1 |
| redis | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | redis.clients:jedis [8.0.2] |
| vespa | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | python-stdlib standard library only (urllib.request, zipfile, json); requirements.txt pins nothing |
| vespa | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | node built-in fetch of Node.js only; the generated package.json pins nothing |
| vespa | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | java.net.http the JDK's java.net.http (Java 21 or later); the generated pom.xml pins no vendor  |
| weaviate | python | 0.1.0 | >=0.2.0,<0.3 | 0.1 | >=1.0,<2.0 | weaviate-client weaviate-client>=4.24.1,<4.25 |
| weaviate | typescript | 0.1.0 | >=0.1.0 <0.2.0 | 0.1 | >=1.0,<2.0 | @weaviate/node ~3.15.3 |
| weaviate | java | 0.1.0 | [0.1.0,0.2.0) | 0.1 | >=1.0,<2.0 | io.weaviate:client6 [6.3.1] |

<!-- matrix:end -->

Notes. Since D40 every Java driver names the core as the Maven range `[0.1.0,0.2.0)`, and every Python driver's
descriptor declares its own `vdbc_version` and `vecdsl_range`; the toolkit's `Descriptor` lends none, and the core
refuses a driver that declares none. The Python core is 0.2.0 and the TypeScript and Java
cores 0.1.0: package versions are per artifact (D36, item 1), the three implement VDBC 0.1.
