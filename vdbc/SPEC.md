# VDBC 0.1: Vector Database Connectivity

This is the specification of the driver interface, for people who write a driver or need the exact rule. To use VDBC
in an application, start with the [examples](../examples/README.md) and [docs/install.md](../docs/install.md).

Status: VDBC 0.1, 19 November 2026, amended as recorded in "Changes" at the end. Normative. The design decisions behind
this text, with the options that were considered and the reasons, are recorded in DECISIONS.md (D1 to D21). The only
items left open are those marked "Deferred to 0.2" or "RFC for a later specification" in section 14.

VDBC is the driver API through which applications and LLM agents execute vecDSL programs against the vector databases
vecDSL targets. It plays the role JDBC plays for SQL [JDBC-PKG]: one API for the application, one service-provider
interface (the Driver SPI) for each vendor, a metadata object that states what a target can do, and a stable error
model. Where JDBC passes SQL text to a server that parses, resolves and executes it, VDBC parses, validates, resolves and
plans the program on the client, against the vecDSL metamodel and the coverage index of the target, and hands the
vendor driver a statement that is already known to be well formed and supported. Section 12 lists where the analogy
holds and where it breaks.

## 0. Conventions

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in BCP 14 [RFC2119].

Names in this document are host-neutral (`Connection.prepare`, `ResultSet.next`). Section 11 gives their rendering in
Python, TypeScript and Java. `api/` holds the interface sketches, one per host, which are direct renderings of this text.

References in square brackets are keys of REFERENCES.md. A vecDSL source is cited as `vecDSL:<path>` with its section.
"Dn" names a decision of DECISIONS.md.

## 1. Scope and non-goals

**In scope.** The objects an application uses to execute vecDSL 1.x text against one target (registry, driver,
connection, statements, results, capabilities, errors), the result model (rows with canonical similarity, counts,
schema changes, values), the provenance of every executed construct, the Driver SPI, the conformance levels, versioning
against the language and the IR, instrumentation hooks and the security rules. Hosts: Python, TypeScript and Java.

**Non-goals for 0.1.**

1. No new language. VDBC executes vecDSL as `vecDSL:spec/SEMANTICS.md` defines it and adds no construct, default or
   normalization rule. A behavior the language leaves target-defined [SEM, section 1, "Unspecified in 1.0"] stays
   target-defined under VDBC.
2. No federation. One connection has one target. A program is never split across vendors.
3. No connection pooling, retry policy or load balancing. These stay in the vendor client the connection wraps.
4. No credential storage. Credentials stay in the vendor client or in the environment (section 10).
5. No embedding computation beyond what a vecDSL construct maps to on the target. The application supplies vectors or
   the program names a model the target runs.
6. No wire protocol. A vendor driver talks to its vendor through the vendor's own SDK, the same SDK the generated code
   uses.
7. No Go binding in 0.1. A Go binding conforms to this text later, as the fourth host.
8. No builder object in VDBC. A builder is the typed host-language way to write a program: its result is an IR
   document, which `prepareIr` (section 6.4) prepares as it prepares the text of the same program. VDBC adds no API for
   builders, and a builder adds no construct, default or normalization rule. The builders are generated from the IR
   schema, outside this specification: BUILDERS.md (D25).
9. No second parser. Text is parsed, linked and validated by the vecDSL toolchain in every host (D2, section 3.2).

## 2. Terms

| term | meaning |
|---|---|
| program | A vecDSL text accepted by the grammar whose model the validator reports no error for [SEM, section 1]. A program is a named script with parameters and statements [GRAMMAR, rule Script]. |
| statement | One executable step of a program, an instance of a Method class [GRAMMAR, rule Method], optionally labeled [GRAMMAR, rule Labeled]. |
| target | The vendor a connection executes against, one of the fourteen vendor ids of the IR schema's `VendorId` [IRS], each of which has a coverage index [COV, `index/<vendor>.json`]. `duckdb` became a vendor id in specification 1.1; a specification 1.0 program for DuckDB writes no `targets` clause, and an IR 1.0 document names thirteen. |
| core | The host library that every vendor shares: the toolchain bridge, capability analysis, planning, binding, orchestration, result normalization, diagnostics. |
| toolchain | The vecDSL toolchain: the Xtext grammar, linker, validator, IR writer and the fourteen generators of the runtime bundle, run in-process in Java and through the `vecdsl` command (vecdsl-cli) in the other hosts [CLI, introduction]. |
| toolchain process | The long-running `vecdsl serve` process a Python or TypeScript core starts to reach the toolchain (D15, section 3.2). |
| vendor driver | The host library a vendor provides once per host through the Driver SPI (section 9). |
| coverage index | The per-vendor JSON file `index/<vendor>.json` derived from the vendor's COVERAGE.md, one entry per construct with status, pending flag, reason, calls per language and reference [COV]. |
| construct id | The id of a coverage row: `<Kind> <Class>` for a Method, Concept, AlterOperation or ExtensionItem class, `<Class>.<feature>` for a feature of a Method class [COV, `ConstructIds.java`]. |
| status | One of `native`, `concealed`, `unsupported`, `not-applicable`, as the COVERAGE.md headers define them [SEM, section 1]. A row whose generation is pending has status native or concealed and `pending` other than `none` [COV, `Pending.java`]. |
| IR | The JSON document of a program written by the vecDSL toolchain and validated by `vecdsl-ir-1.1.schema.json`, which admits IR 1.0 and 1.1 documents [IRS, SEM section 1]. |
| IR hash | The SHA-256 of the canonical JSON [SEM, N14] of the `program` member of the IR document. The IR body determines the program up to layout [SEM, section 1], so two texts that differ only in layout have one IR hash. |
| generated module | The code the toolchain's generator for a target and a host writes for a program, the files `vecdsl gen` writes [CLI, `gen`]. |
| canonical similarity | The score form of D3: every score is a similarity, higher is better, with the per-metric ranges of the grammar header [GRAMMAR, header; SEM, N2]. |
| provenance | For an executed statement, the list of constructs it used and, for each, the coverage row that says how the target realizes it. |

## 3. Architecture

```
application or agent
   |  VDBC API (host-neutral object model, sections 5 to 8)
core: toolchain bridge (parse, validate, IR, generate), capability analysis, plan, bind, orchestrate,
      normalize results, diagnostics
   |  Driver SPI (section 9)
vendor driver: session over the vendor client, execution of generated statements, error translation
   |  vendor SDK (the SDK the generated code pins)
vector database
```

The core MUST be identical in behavior for every vendor. A vendor driver MUST NOT parse vecDSL text, validate a program
or decide capability: it receives statement plans from the core. The IR is the only input of the vendor SPI: a
statement plan always carries the IR node of its statement, and the vendor driver never sees program text (D2).

### 3.1 Execution model: generate and load (D1)

The core turns a program into vendor calls by running the vecDSL generators, the same generators `vecdsl gen`, the
editor preview and the test project run, and loading the generated module.

1. **Generation.** At `prepare`, after the steps of section 6.4 that produce the IR, the core asks the toolchain for the
   generated module of the program for the connection's target and the host (Python, TypeScript or Java). The generated
   module is the code `vecdsl gen --target <t> --lang <host>` writes for the program [CLI, `gen`]. For Java the module
   is compiled in the toolchain and loaded as classes.
2. **Loading.** The core loads the module (Python `importlib`, TypeScript dynamic `import`, Java a class loader) and
   binds each statement of the program to the generated method of that statement. The plan of section 9.3 carries that
   method in `compiled`.
3. **Cache.** Generated modules are kept in a content-addressed cache. The key is the IR hash (section 2), the target,
   the host, the toolchain version and the toolchain's build identity (the `build` the toolchain process reports in its
   first response: the SHA-256 of the toolchain's jar, D24). A `prepare` whose key is in the cache loads the cached
   module and MUST NOT call the toolchain's generator. The cache lives in a directory the core options name (section
   6.1, item 6). A cached module MUST be used only when the five key parts match. A cached module whose runtime library
   fails the identity check of section 9.1 is dropped and generated once more; a second difference is the `VI000`
   finding of section 9.1 (D24).
4. **Ahead-of-time mode.** `vecdsl gen` writes, next to the generated module, a manifest that records the IR hash,
   the target, the host language and the toolchain version. When the core options name a directory of such modules
   and `prepare` finds a manifest whose key matches the program, the core loads that module and does not need the
   toolchain's generator for it. Text still needs the toolchain for parsing and validation (section 3.2) unless the
   program is given as IR (section 6.4, "Preparing IR"), in which case the whole preparation runs without the
   toolchain.
5. **Consequence.** The code a VDBC driver runs for a statement is the code `vecdsl gen` writes for it. The TCK checks
   the generated calls once per vendor and host, not once per host-side mapper. A generation-time refusal, which the
   generators emit as a call `rt.unsupported(vendor, feature)` in the statement's method [CODE], is visible to the core
   in the generated module before execution and becomes a `VC003` finding of that statement (section 6.4, step 6).

### 3.2 The toolchain in each host (D2, D15)

Parsing, linking, validation, the targets check, IR production and generation are the toolchain's in every host. No
host carries a second parser or validator.

1. **Java.** The toolchain runs in-process: the runtime bundle (grammar, validator, IR writer, generators, coverage
   index) is on the class path, the classes the Eclipse editor and vecdsl-cli run [CLI, introduction].
2. **Python and TypeScript.** The core starts one toolchain process per host process on the first `prepare` and
   reuses it: `vecdsl serve`, a command of vecdsl-cli that reads JSON-RPC requests over standard input and writes
   responses over standard output, one request per prepare (parse, validate, IR, generate for a target and a host).
   The core MUST start at most one such process per host process, MUST reuse it across connections, and MUST restart
   it on the next request when it has exited. The generators read their selection from system properties, so every
   generation in one JVM runs under one lock [STMTCODE, class comment]. Requests to the toolchain process are therefore
   served one at a time, and concurrent `prepare` calls in one host process are serialized. This is a limit of 0.1.
3. **Form of the toolchain.** The toolchain needs Java 21 or later [CLI, "Runtime"]. Whether a distribution bundles a
   JVM, relies on one installed on the machine, or ships the same classes as a native executable is a packaging matter
   outside this specification. The command that starts the toolchain process is a core option (section 6.1, item 6).

### 3.3 Modality per host (D16)

The three hosts realize VDBC in two modalities:

| host | modality | what runs where |
|---|---|---|
| Java | embedded library | the toolchain in-process (Xtext runtime, generators), the generated classes loaded in the same JVM |
| Python | external toolchain plus generated runtime adapters | the toolchain in the toolchain process, the generated Python module and the vendor's Python runtime library in the host process |
| TypeScript | external toolchain plus generated runtime adapters | the toolchain in the toolchain process, the generated TypeScript module and the vendor's TypeScript runtime library in the host process |

The API of sections 5 to 8 and the SPI of section 9 are the same in both modalities. The modality decides only where
the toolchain runs and how a generated module reaches the host process.

## 4. Conformance levels

VDBC defines three levels for a pair (vendor, host). They are tied to the tiers of the vecDSL project: Tier 1
conformant (generators, drivers, conformance in CI against a local instance), Tier 2 generated and verified at release
time, Tier 3 specified (coverage matrix and validation only).

| level | requirement | tier |
|---|---|---|
| VDBC Core | `prepare` (section 6.4) and `Capabilities` (section 7) work for the target from the core, the toolchain and the vendor's coverage index alone. `execute` runs the pre-flight check (section 6.4, "Execution", item 3) and then raises `VC005` (no executing driver). No vendor SDK is needed. The toolchain is needed for text (section 3.2) and for generation on a cache miss. | Tier 3 |
| VDBC Execute | A vendor driver exists for the host. Every construct whose row is native or concealed and not pending executes with the semantics of SEMANTICS.md, and the driver passes the TCK at release time against an instance of the vendor. | Tier 2 |
| VDBC Conformant | VDBC Execute, and the TCK runs in continuous integration against a local instance for every change to the core or the driver. | Tier 1 |

A level is a floor, not a ceiling, as ODBC's interface conformance levels are [ODBC-LEVELS]: an application that needs a
construct or a driver feature MUST ask `Capabilities` for it (section 7) rather than infer it from the level. A driver
reports its level through `Driver.conformance()`. A driver MAY report `VDBC Conformant` only if it passed the TCK in CI
for the versions it reports, in the spirit of JDBC's rule that a driver may report `jdbcCompliant()` true only if it
passes the JDBC compliance tests [JDBC-DRV].

Every one of the fourteen vendors with a coverage index is at least VDBC Core in every host from the first core release,
because VDBC Core needs no vendor code: the core, the toolchain and the fourteen index files give `prepare` and
`Capabilities` for every target.

## 5. Versioning

1. **VDBC version.** This document is VDBC 0.1. The interface sketches carry the same number. Until 1.0, a minor
   version MAY break the API, and every break is listed in a CHANGELOG entry.
2. **Language and IR.** The language and the IR are versioned together as vecDSL x.y, and tools, drivers, capability
   manifests and the TCK have versions of their own, each declaring the vecDSL range it implements [VERS, "What is
   versioned together"]. A VDBC core MUST declare its vecDSL range (for example `>=1.0,<2.0`) and MUST reject, with
   `VV002`, an IR document whose `"vecdsl-ir"` value is outside it [IRS, `document`]. The same range governs the
   toolchain (item 6): a core accepts every IR version in its range, not one exact version, because a minor release
   reads every IR of its line [VERS, "Patch, minor, major"]. The toolchain of specification 1.1 writes IR 1.1 and
   reads IR 1.0 and 1.1 (its first response lists both, `ir.writes` and `ir.reads`), so a core for `>=1.0,<2.0`
   accepts it and prepares IR 1.0 and IR 1.1 documents alike (D21).
3. **Vendor driver.** A vendor driver declares its own version, the VDBC version it implements, the vecDSL range, and
   the vendor SDK it requires with the supported version range. The supported range MUST equal the range the vendor's
   generated code pins for the same host (for example `duckdb>=2.0.0,<2.1` and `qdrant-client>=1.20.0,<1.21` for
   Python [GEN-DUCKDB, GEN-QDRANT, `requirements.txt`]). Opening a connection with an SDK outside the range raises
   `VN003`, as the generated runtimes do today with `check_sdk()` [RT-DUCKDB].
4. **Coverage index.** The index a core or driver uses is identified by its vendor, the COVERAGE.md path it was built
   from and the SHA-256 of that file, which every index records (`source`, `sourceSha256`) [COV, `index/<vendor>.json`].
   `Capabilities.coverage()` MUST report these three values. A reclassified row moves the manifest's version, never the
   language version [VERS, "What is versioned together"].
5. **Compatibility.** A program accepted by a core for vecDSL x.y MUST be accepted by every core for x.z with z > y,
   because a minor language version rejects no program the previous one accepted [VERS, "Patch, minor, major"].
6. **Toolchain.** A core declares the toolchain version it was built against. The toolchain version and the build
   identity are part of the cache key of section 3.1, so a toolchain release, and any rebuild of the toolchain,
   invalidates every cached module (D24). The toolchain process reports its
   version in its first response, and a core MUST refuse, with `VI000`, a toolchain whose vecDSL range does not
   contain the core's, or whose language version or every IR version it writes lies outside the core's range (D21).
   A toolchain writing an IR version inside the range is accepted whatever that version is. A toolchain whose coverage index files differ from the ones the core ships (a different
   `sourceSha256` for a vendor, section 7.1, item 4) is a toolchain of another version and is refused the same way,
   with `VI000` and detail `vecdsl.toolchain.coverage` (D20).
7. **Minimum host versions (D17, D18).** VDBC 0.1 requires Python 3.11, Java 21, and for TypeScript the TypeScript
   5.9 compiler with compilation target ES2022 on Node 22. These are the strictest requirements of the toolchain and of
   the fourteen generated runtimes: the toolchain needs Java 21 [CLI, "Runtime"], the generated Python code requires
   Python 3.11 for DuckDB and 3.9 or 3.10 for the other vendors, every generated TypeScript project pins TypeScript
   5.9.3, `@types/node` 22.20.5 and `target: ES2022`, and its `engines.node` is 18, 20 or 22 by vendor
   [GENPROPS, `python.min`, `typescript.version`, `types.node.version`, `node.min`; GEN-TSCONFIG]. A vendor driver
   MAY require more than the minimum only when its SDK does, and MUST say so in its descriptor.
8. **Contracts and their versions (D36).** Every public contract of VDBC and the toolchain has a version marker and a
   check, listed in COMPATIBILITY.md: the API and the SPI of each host (the VDBC version of item 1, written as
   `apilevel`, `VDBC_VERSION` and `Vdbc.VERSION`, which MUST equal this document's), the IR schema (item 2), the
   toolchain protocol (`protocol` of `initialize`) and the TCK adapter protocol (`protocol` of `hello`), the error codes
   and details of section 8.2, the environment variables the cores and drivers read, the CLI of vecdsl-cli, the tools of
   vecdsl-mcp and the settings of the VS Code extension. Each core, driver and tool has a semantic version of its own;
   the protocols and the file formats have integer versions. A change of a contract is breaking or additive by the
   rules of D36: removing, renaming or changing an element, adding a member that drivers, adapters or applications must
   implement or send, removing a literal, narrowing a schema, changing a code's category or transient flag, a default
   or a documented behavior is breaking; the rest is additive. A breaking change MUST be announced in the change that
   makes it, by a row of "Changes" or a decision and by an entry of `api/baseline/announced.json`; the continuous
   integration (`.github/workflows/api.yml`) refuses one that is not.
9. **Before 1.0 (D36).** Until the contracts are declared stable every artifact stays below 1.0. Before an artifact's
   first publication a breaking change needs its announcement and no version move. From the first publication on, a
   breaking change moves the minor version of a 0.y artifact and an additive change its patch version
   (`api/baseline/released.json` records the published version of each contract). At the freeze VDBC becomes 1.0 and
   every core and driver 1.0.0; from then on a breaking change moves the major version. Item 1 is read with this item:
   "a minor version MAY break the API" holds for published versions.
10. **Declared ranges (D36).** A vendor driver declares in its descriptor the VDBC version and the vecDSL range it
   implements, as values of its own and not taken from the core it runs with; in its package metadata a range of the
   core (a version range in Maven too, for example `[0.1.0,0.2.0)`); and the SDK range of item 3. The core refuses a
   driver of another VDBC version, or whose vecDSL range lies outside its own, with `VI000` when the driver is
   registered or selected; pip and npm refuse a core outside a driver's range at installation. The toolchain's package
   version is compared by no core: its protocol, language, IR versions and coverage indexes are (item 6).
11. **Deprecation (D36).** A deprecated element is marked in the sketch of every host with the version that deprecated
   it and in a row of "Changes". It keeps working unchanged for at least one minor version (before 1.0, until the next
   minor; from 1.0, until the next major and at least six months), and its removal is a breaking change announced as in
   item 8.

## 6. Object model

### 6.1 Registry

The registry plays the role of JDBC's `DriverManager` [JDBC-DM]. It holds the vendor drivers available to the process
and opens connections.

1. **Discovery (D11).** Drivers are found by the host's plugin mechanism: in Java through `java.util.ServiceLoader` on
   the SPI interface (JDBC has discovered drivers through the service-provider mechanism since JDBC 4.0, so applications
   no longer load a driver class by hand [JDBC-PKG, JDBC-DM]), in Python through the entry point group `vecdsl.drivers`
   [PY-EP], and in TypeScript by explicit registration (`registerDriver`) or by passing the driver to `connect`, because
   npm has no standard plugin discovery.
2. **Distribution (D11).** Each vendor driver is a distribution of its own that depends on the core and on the vendor
   SDK: `vecdsl-driver-<vendor>` on PyPI, `@vecdsl/driver-<vendor>` on npm, `io.github.evolvec.vecdsl:vecdsl-driver-<vendor>`
   on Maven Central. The core is `vecdsl` (PyPI), `@vecdsl/driver` (npm) and `io.github.evolvec.vecdsl:vecdsl-driver`
   (Maven Central). The Python extra `vecdsl[<vendor>]` is an alias that depends on `vecdsl-driver-<vendor>` [PY-EXTRAS].
   A vendor driver releases on its own cadence, so an SDK range change (a Category A change [VERS, "MAGMA categories"])
   needs no core release.
3. **Lookup.** `drivers()` lists the registered drivers. `driver(vendorId)` returns one or raises `VC005`.
4. **URLs.** A VDBC URL has the form `vecdsl:<vendor>:<vendor-part>`, for example `vecdsl:duckdb:./catalog.duckdb`,
   `vecdsl:duckdb::memory:` or `vecdsl:qdrant:http://localhost:6333`. The vendor part is defined by the vendor driver.
   The drivers of this repository define these vendor parts: DuckDB `:memory:` or a file path; LanceDB a folder or an
   object-store URI; Qdrant `http://<host>:<port>` or `https://...` (a server over REST), `:memory:` and
   `local:<folder>` (qdrant-client's local mode, which runs Qdrant's API in the host process, D23); pgvector
   `postgresql://<user>@<host>:<port>/<database>[?<libpq options>]`. The credential of a server target is named by an
   option (`apiKeyEnv`, default `VECDSL_QDRANT_API_KEY`; `passwordEnv`, default `VECDSL_PGVECTOR_PASSWORD`) and read
   through the connection's environment resolver; an unset variable means no credential, as in the generated programs.
   A URL MUST NOT carry a password, token or API key. A URL whose vendor part contains user information with a secret
   raises `VN002` (section 10).
5. **Connecting.** `connect(url, options)` selects the driver by the vendor segment of the URL (no driver probing as in
   JDBC's `connect` returning null for the wrong driver [JDBC-DRV] is needed, because the vendor is explicit) and opens a
   connection that owns its vendor client. `wrap(client, target, options)` opens a connection over a vendor client the
   application already built (section 6.3).
6. **Core options.** Besides the vendor options of section 6.3, `connect`, `wrap` and `prepare` accept core options,
   which apply to the whole host process on first use:

   | option | meaning | hosts |
   |---|---|---|
   | `toolchain.command` | the command that starts the toolchain process (`vecdsl serve`); by default the core resolves it in the order of D19: the bundled `vecdsl-toolchain` runtime, then `java` (21 or later) from `JAVA_HOME`, then from the PATH, with the jar of `toolchain.jar`; otherwise `VI000` | Python, TypeScript |
   | `toolchain.jar` | the vecdsl-cli jar the core runs with a found `java` when no bundled runtime is installed; the environment variable `VECDSL_CLI_JAR` gives the same value (D20) | Python, TypeScript |
   | `toolchain.startTimeoutMs` | how long to wait for the toolchain process's first response | Python, TypeScript |
   | `cache.dir` | the directory of the content-addressed module cache (section 3.1, item 3), by default a per-user cache directory of the host | all |
   | `aot.dir` | a directory of ahead-of-time generated modules with manifests (section 3.1, item 4), none by default | all |

   In Java the toolchain options are not present, because the toolchain runs in-process (section 3.3). Core options
   are fixed on first use, and a later call with different values raises `VI000`.
7. **Detached preparation.** `prepare(text, target)` on the registry runs the preparation pipeline of section 6.4
   without a connection and returns a `PreparedProgram` that can be inspected (diagnostics, IR, parameters,
   provenance, capability report) but not executed. It needs the core, the toolchain and the coverage index, so it is
   available at level VDBC Core for every vendor. This is the entry point of validation tools and agents (for example
   the planned `vecdsl_validate` and `vecdsl_capabilities` tools of the MCP server). `prepareIr(document, target)`
   is its counterpart for an IR document (section 6.4, "Preparing IR"), for tools that produce IR without a
   connection (the builders, BUILDERS.md); TypeScript exports it beside `prepare`, Java as a method of the core's
   registry (D29).

### 6.2 Driver

A `Driver` is the application-facing view of a vendor driver: `vendor()`, `version()`, `vdbcVersion()`,
`vecdslRange()`, `sdk()` (package name, installed version, supported range), `conformance()` (section 4),
`features()` (section 7.4), `accepts(url)`. The SPI behind it is section 9.

### 6.3 Connection

A connection binds one target, one vendor client and one coverage index.

1. **Opening from a URL.** The driver builds the vendor client from the URL and the options. Options MAY name
   environment variables that hold secrets (for example `apiKeyEnv: "VECDSL_QDRANT_API_KEY"`, the variable the generated
   Qdrant code reads [GEN-QDRANT]). Options MUST NOT carry secret values (section 10). The connection owns the client and
   closes it on `close()`.
2. **Opening over an existing client.** `wrap(client, target, options)` accepts the vendor's own client object (for
   example a `QdrantClient`, which the Qdrant runtime already uses as its client type [RT-QDRANT, `Client =
   QdrantClient`], or a DuckDB connection). The connection does not own the client: `close()` releases VDBC resources and
   leaves the client open. A client of the wrong type raises `VN004`.
3. **Session state.** A vendor driver MAY need session settings on the client. The DuckDB runtime, for example, loads
   the `vss` and `fts` extensions and sets `hnsw_enable_experimental_persistence` and `hnsw_prefilter` on the connection it
   creates [RT-DUCKDB, class `Client`]. When it wraps an application's client, a driver MUST list every session setting it
   changes in `features().sessionSettings` and MUST NOT change any other session state. The pgvector runtime runs every
   statement in its own `BEGIN ... COMMIT` on a connection in autocommit mode, so its driver switches a wrapped
   `psycopg.Connection` to autocommit and lists `autocommit` in `features().sessionSettings`; it refuses a connection
   inside a transaction (`VN000`). The runtime's `CREATE EXTENSION IF NOT EXISTS vector` is a change to the database,
   listed as `extension vector` because the runtime makes it on every connection it opens. The Qdrant driver changes
   nothing on a wrapped `QdrantClient`.
4. **Lifecycle.** States are open and closed. `isValid(timeout)` checks the client positively, as JDBC's
   `Connection.isValid` does [JDBC-CONN]. Every operation on a closed connection raises `VS000`. `close()` on a closed
   connection does nothing [JDBC-CONN].
5. **Target and capabilities.** `target()` returns the vendor id. `capabilities()` returns the object of section 7.
6. **Preparing and executing.** `prepare(text, options)` returns a `PreparedStatement` for the connection's target
   (section 6.4). `execute(text, parameters, options)` is `prepare`, bind, `execute` and `close` in one call.
7. **Name resolution (D3).** A query names its collection and fields by reference [GRAMMAR, rule Create, D6 in the
   header], and these references are resolved when the program is linked, not by the server. In 0.1 a prepared text MAY
   refer only to the declarations in the same text: there is no schema context on the connection and no introspection
   of the live database during preparation. A program that queries a collection carries the collection's
   `create ... if-not-exists` statement, and the application executes only the statements it needs (section 6.4,
   "Execution", item 2). A text that refers to a name it does not declare is rejected with `VV001`, as the editor rejects
   it [CONF, `linking_unknown_field/diagnostics.json`]. A schema or import clause that would let a text refer to
   declarations elsewhere is an RFC for a later specification (section 14).
8. **Transactions (D6).** A connection is always in autocommit mode: every statement is applied as the target applies
   it. `commit()` does nothing and `rollback()` raises `VC007`, as PEP 249 recommends for modules whose database has no
   transactions [PEP249, Connection methods]. `features().transactions` is `none` for every driver of 0.1. Grouping
   writes atomically is the job of the in-language `transaction` statement, whose status per target is a coverage row
   (`Method Transaction`: native on DuckDB, where any failure rolls back every step, and unsupported on Qdrant, which
   applies each write on its own [COV, `index/duckdb.json`, `index/qdrant.json`]).
9. **Unwrapping.** `unwrap()` returns the vendor client, as JDBC's `Wrapper` does [JDBC-CONN], so an application can
   reach vendor features outside vecDSL.
10. **Program-level connections (D12).** A program MAY contain `create connection ...` statements [GRAMMAR,
    Connection]. Such a statement is validated and its secret-bearing attributes are checked (section 10), and it is
    never executed: its result is `SKIPPED` with the reason "connection statements are not executed under VDBC", and its
    provenance names that reason. The connection's vendor client is the one the application built or the driver opened
    from the URL, never one built from program text. This matches the generated code, where the connection statement
    of the DuckDB and Qdrant samples is a method that returns `None` [GEN-DUCKDB, GEN-QDRANT, `connect_local`].
11. **Host versions (D18).** A connection reports the host runtime it runs on in `capabilities().versions().host`
    (the Python, Node or Java version). The minimum host versions of section 5, item 7 apply to the core as a whole: a
    core MUST refuse to load on a host below them rather than fail at a later call.
12. **Thread safety.** A connection and the prepared statements, results and result sets it produced MUST be used
    from one thread at a time (PEP 249 `threadsafety` 1: threads may share the module, not connections [PEP249,
    `threadsafety`]). The registry, the cache and the toolchain process are shared by every thread of the host process.
    `cancel()` is the one method that MAY be called from another thread (section 6.4, "Execution", item 6).
13. **Deadlines (D33).** Every operation that can wait on the vendor returns within a deadline the core owns, whatever
    the vendor SDK does: opening and wrapping (connection option `deadline.connectMs`, default 60000 ms), each statement
    (`deadline.statementMs`, 600000, or the statement's `setTimeout`, section 6.4, "Execution", item 6), `isValid` (its
    timeout, else `deadline.validMs`, 30000), `close` (`deadline.closeMs`, 30000) and `prepare` with its requests to the
    toolchain (`deadline.prepareMs`, 300000; a detached `prepare` has the default). The core never passes these options
    to the driver; a value that is not a positive number of milliseconds raises `VN000`. At the deadline the call is abandoned, not stopped (it may still complete at the
    vendor): opening and wrapping raise `VT001`, and a session the driver opens later is closed by the core; `isValid`
    returns false; `close()` returns; a prepare raises `VT000` with detail `vecdsl.deadline`. An abandoned call never
    blocks `close()`, which waits for it at most 2 s and then closes the client under it. While an abandoned call still
    runs, a new call on the connection waits for it within its own deadline and raises `VT000` when it is still running
    then: no second vendor call runs on the same client (item 12).

### 6.4 Statement and PreparedStatement

`Statement` executes text once. `PreparedStatement` is the result of `prepare` and is executed any number of times with
new bindings, as a JDBC `PreparedStatement` is [JDBC-PS]. Both share the result model of section 6.5. A
`PreparedStatement` holds one program, which MAY contain several statements.

**The preparation pipeline.** `prepare(text)` on a connection whose target is `t` MUST perform these steps in order and
MUST collect every diagnostic each step produces (section 8). Steps 1, 2, 3, 5 and the generation of step 6 run in the
toolchain (section 3.2).

1. **Parse** the text with the vecDSL 1.x grammar. Syntax errors are diagnostics with code `VP000`.
2. **Link and validate** the model with the language's validator, the same rules the Eclipse editor, `vecdsl check`
   and the language server apply [CLI, `check`; LSPSRV]. Unresolved references are `VV001` (the toolchain reports them
   with the Xtext code `org.eclipse.xtext.diagnostics.Diagnostic.Linking` [CONF, `linking_unknown_field/
   diagnostics.json`]). Validator errors are `VV000` with the validator's code as detail (for example `t.vf.ambiguous`
   [CONF, `t_vf_ambiguous/diagnostics.json`]).
3. **Check the targets list.** When the program writes `targets [...]` and `t` is not in it, the program is refused
   with `VC004`, as `vecdsl gen` refuses a program for a vendor outside its targets [CLI, `gen`]. A word of the list
   that is not a vendor id is the validator's error `wf.targets.unknown` of step 2 and excludes no target, so a program
   whose list names no vendor id gets that error alone [CONF, `wf_targets_unknown/diagnostics.json`].
4. **Analyze capability for `t`.** The core computes the same findings the editor computes for a script whose targets
   list is `[t]` [COVCHK, `CoverageCheck.findings`]: one finding per contained object whose class row is unsupported, and
   one per written clause whose feature row is unsupported while its class is supported. Each finding is a diagnostic
   with code `VC001`, detail `vecdsl.coverage.unsupported` and the coverage row. Constructs whose row is pending are
   diagnostics with code `VC002`. Constructs whose row is concealed enter the provenance (section 6.7) and, under the
   policy of "Rejection" below, MAY be a `VC006` diagnostic.
5. **Produce the IR** of the program [IRS]. The IR is available as `PreparedStatement.ir()`. The IR hash (section 2)
   is computed here.
6. **Generate and plan.** The core obtains the generated module for `t` and the host (from the cache, an ahead-of-time
   directory or the toolchain, section 3.1) and plans each statement: its construct id, result kind (section 6.5), the
   parameters it reads, its provenance, the IR node and the generated method of the statement. Refusals that depend on
   values rather than on the presence of a construct (for example fuzziness `AUTO` on Redis, which the Redis generator
   refuses while the row `KeywordSearch.fuzziness` is native [SEM, section 4, KeywordSearch; COV, `index/redis.json`])
   appear in the generated module as a call `rt.unsupported(vendor, feature)` in the statement's method [CODE]. The
   core MUST detect such a call in a statement's generated method and report it as a diagnostic with code `VC003` on
   that statement (D10). The TCK checks that every value refusal of the generators is detected this way (T-PREP-6).

**Rejection (D9).** `prepare` MUST raise a `PrepareError` carrying all diagnostics when any diagnostic of steps 1 to 3
is an error. Leaving aside `VC004`, which has no editor counterpart because the editor checks a program without a
target, the set of programs `prepare` rejects MUST equal the set the editor, `vecdsl check` and the language server mark
with an error, with identical error diagnostics (section 8.1, projection 1), for a program loaded in a resource set of
its own. This is the definition of the comparison: `vecdsl check` and `prepare` load each program alone, and the editor
and the language server are compared on the program alone; an editor workspace that indexes several files may resolve
references across them. `VC004` is the one intended difference.
`VC001`, `VC002` and `VC003` findings are warnings on the prepared statement: `prepare` succeeds, and execution refuses
before any vendor call when a statement it would run has such a finding (section 6.4, "Execution", item 3). Concealed
constructs are allowed by default. The prepare option `concealed: allow | warn | deny` (default `allow`) makes each
concealed construct a `VC006` warning (`warn`) or a `VC006` refusal finding that execution treats like `VC001` (`deny`).
Under `allow` a concealed construct appears in the provenance only.

**Generation failures (D20).** A program the toolchain accepts in steps 1 to 3 but cannot generate a module for in
step 6 (an internal error of a generator) is not rejected, because the rejection set must stay equal to the editor's.
`prepare` succeeds with a warning `VI000`, detail `vecdsl.toolchain.generation`, on the prepared statement; its
capability report is not runnable, and `execute` raises `VI000` after the pre-flight check. The failure is a defect
of the toolchain, reported for the toolchain to fix; it is not a property of the program.

**Statements of a prepared program.** `statements()` lists, in document order, each statement's index (0-based),
label (or null), construct id, result kind, the parameters it reads and its findings. A statement is selected by label
or by index.

**Parameters.** `parameters()` lists the program's parameters with name, declared type (`EParamType`: vector,
sparse_vector, multi_vector, text, int, float, bool, string_list, records, json [IRS]), whether a default exists, and the
default. These come from the IR's parameter list and the `$norm.slot` of each reference, which records kind, name, type
and `hasDefault` [IRS, `ParamRef`; SEM, N9]. The IR never holds a resolved value [SEM, N9], so binding happens only in
VDBC, at execution.

**Binding.**

1. Parameters are bound by name, the name written after `$` in the program. The Python rendering exposes this as DB-API
   paramstyle `named` [PEP249, paramstyle], with the vecDSL `$name` syntax.
2. `bind(name, value)` checks the value against the declared type (table below). A name the program does not declare
   raises `VB001`. A value of the wrong type raises `VB002`.
3. A vector bound to a parameter that a statement uses as a query vector of a field with a declared dimension MUST have
   that dimension, else `VB005`. The validator checks this for literals (T-List-Vec [SEM, section 4, QueryInput]), and VDBC
   checks it for bound values.
4. A parameter with a default MAY stay unbound. Executing a statement that reads an unbound parameter without a default
   raises `VB003`.
5. Bindings stay in force for repeated executions until rebound or cleared, as in JDBC [JDBC-PS, `clearParameters`].
6. An environment reference `env("V")` [SEM, N9] is resolved at execution through the connection's environment
   resolver, which defaults to the process environment. A missing variable raises `VB004`.
7. A bound value reaches the generated method as an argument. It is never spliced into program text or into generated
   code (section 10, item 3).

| `EParamType` | Python | TypeScript | Java |
|---|---|---|---|
| vector | `Sequence[float]` | `number[]` or `Float32Array` | `float[]` |
| sparse_vector | `SparseVector` (indices, values) or `Mapping[int, float]` | `SparseVector` | `SparseVector` |
| multi_vector | `Sequence[Sequence[float]]` | `number[][]` | `float[][]` |
| text | `str` | `string` | `String` |
| int | `int` | `number` or `bigint` | `long` |
| float | `float` | `number` | `double` |
| bool | `bool` | `boolean` | `boolean` |
| string_list | `Sequence[str]` | `string[]` | `List<String>` |
| records | `Sequence[Mapping[str, Any]]` | `Array<Record<string, unknown>>` | `List<Map<String, Object>>` |
| json | JSON value (`Any`) | JSON value (`unknown`), with BigInt for whole numbers | `Object` (a tree of `Map`, `List`, `String`, `Number`, `Boolean`, null) |

**Execution (D5).**

1. `execute()` runs every statement of the program in document order and returns an `ExecutionResult` (section 6.5).
2. `execute(statement)` runs one statement, selected by label or index, and returns its `StatementResult`. Only the
   parameters that statement reads need values.
3. **Pre-flight check.** Before the first vendor call of an execution, the core MUST check every statement it will run:
   its bindings (VB codes), its refusal findings (`VC001`, `VC002`, `VC003`, and `VC006` under policy `deny`), and the
   driver features it needs (`VC007`). A parameter whose bound or default value is null (or a list holding null) and that
   an `eq`, `neq`, `in` or `not_in` comparison takes as its value is refused with the code and message of the validator's
   refusal of a comparison with null: `VV000`, detail `wf.cmp.nullLiteral`. When one check fails, the execution is refused as a whole with that error and no
   vendor call is made. The pre-flight check precedes the driver lookup (section 6.1, item 3): it uses only what
   `prepare` produced and the bound values, so it runs at every level, and at level Core `execute` raises `VC005` only
   for a program that passes it (section 4).
4. **Stop rule.** During execution the core runs the statements in order and stops at the first statement that fails.
   It raises an `ExecutionError` that carries the results of the statements that completed, and the index and label of
   the one that failed, with the failure as its cause. A program is not a transaction: completed statements stay
   applied (section 6.3, item 8).
5. **Continuing after failures.** The execute option `onError: stop | continue` (default `stop`) lets a program
   continue after a failed statement, in which case the `ExecutionResult` holds a result or an error per statement.
   `continue` is allowed only for a read-only program: one whose statements to run all have result kind `ROWS` or
   `VALUE` (section 6.5). `AwaitIndex`, whose result kind is `VALUE`, is read-only in this sense: it observes the state
   of an index, waiting for it where the target builds indexes asynchronously, and changes nothing. Requesting
   `continue` for a program with a write, a schema change, a batch or a transaction (a statement to run of kind
   `COUNT`, `DONE` or `BATCH`) raises `VC007` in the pre-flight check. In 0.1 a program that queries a collection or
   an index also carries the `create ... if-not-exists` statement that declares it (section 6.3, item 7, D3), and
   `create` has kind `DONE`; the read-only programs of 0.1 are therefore those whose statements name no declared object
   (for example `list collections`). Running a selection of a program's statements under `continue` is deferred to
   0.2 (section 14).
6. `setTimeout(ms)` bounds each statement. Exceeding it raises `VT000`, the counterpart of JDBC's `SQLTimeoutException`
   on `setQueryTimeout` [JDBC-STMT]. `cancel()` MAY be called from another thread and raises `VC007` when the driver
   cannot cancel, as JDBC's `cancel` throws `SQLFeatureNotSupportedException` [JDBC-STMT]. A statement stopped by
   `cancel()`, and a statement of the same execution that had not started, raises `VT002`; the vendor's interrupt
   error, when there is one, is its cause, the counterpart of SQLSTATE 57014, `query_canceled` [SQLSTATE-PG].
   The core enforces the deadline of every statement in every host and for every driver (D33): the timeout `setTimeout`
   set, else the connection's `deadline.statementMs` (section 6.3, item 13). When the driver also passes the timeout to
   the SDK (`features().timeout` is `vendor`, section 7.4) the core waits 2 s longer, so that the vendor's own timeout
   error, with its cause, reaches the caller; a vendor call that has not returned then is abandoned and the statement
   raises `VT000` with detail `vecdsl.deadline`. After `cancel()` the driver has 2 s to stop the vendor call; then the
   statement raises `VT002` and the call is abandoned. A write (result kind `COUNT`, `DONE` or `BATCH`) abandoned at its
   deadline may or may not be applied, and leaves the connection possibly dirty: before the connection's next statement
   the core checks it with the driver's `isValid` within `deadline.validMs` and raises `VN001` with detail
   `vecdsl.deadline.dirty` when the check fails (transactions are `none` in 0.1, so there is nothing to roll back).
7. `setMaxRows(n)` caps the rows a `scroll` statement returns (section 6.6, item 4).
8. `close()` releases the statement. A closed statement raises `VS000`.
9. **Visibility (D26).** A program is executed as a sequence. When a statement starts, the target shows it the
   effect of every statement of the same execution that completed before it: a write is seen by later reads,
   counts and writes, and a created, altered or rebuilt index, a compaction or merge, a copy, a restore, an alias
   swap and a truncation are complete for later statements. The generated runtime waits where the target applies
   an effect in the background (a refresh, an index build or scan, a merge, a deployment); the wait is bounded,
   and a wait that passes its limit fails the statement with `VT000`, detail `vecdsl.visibility`. Two exceptions,
   both written in the program: a statement marked `async` returns when the target has accepted the operation,
   and whether a later statement sees its effect is target-defined; a read that writes `consistency eventual` or
   `bounded`, or `as-of`, reads what that clause names. `concurrently` is not an exception. The rule concerns one
   execution on one connection: what another connection sees, and when, is what `wait` and `consistency` say
   [SEM, section 3, WriteOptions; section 4, ReadScope]. Progress values a `describe` reports are the server's.

**Preparing IR.** `prepareIr(document)` accepts an IR document instead of text and runs steps 3 to 6. Diagnostics then
carry IR paths and the spans of the document [IRS, `span`]. This lets tools that produce IR (a builder, an agent that
edits IR) skip the text. With a cached or ahead-of-time module, `prepareIr` runs without the toolchain (section 3.1,
item 4).

### 6.5 Execution results

An `ExecutionResult` is the sequence of `StatementResult`s of an execution, in statement order. It is iterated, or read
one result at a time with `nextResult()`, which plays the role of JDBC's `getMoreResults` [JDBC-STMT], ODBC's
`SQLMoreResults` [ODBC-MORE] and DB-API's `nextset` [PEP249, Cursor methods]. Unlike those, every result carries its
kind and the statement it came from, so the application never has to guess whether the next result is a row set or a
count. Under `onError: continue` a position of the sequence MAY hold an error instead of a result (`error()` on the
entry, `failed()` true).

A `StatementResult` has `statement` (index, label, construct id), `kind`, `provenance` (section 6.7), `elapsedMs`, and
exactly one payload:

| kind | payload | statements |
|---|---|---|
| `ROWS` | a `ResultSet` (section 6.6) | VectorSearch, KeywordSearch, HybridSearch, RecommendSearch, GetById, Scroll, Sample, GenerativeSearch |
| `COUNT` | `count` (the primary count) and `counts` (every named count the target reports, for example `insert_count`), and for an Insert into an `auto-id` collection `generatedKeys`, the keys of its records in their order | Insert, Upsert, Update, Delete, BulkImport |
| `VALUE` | a JSON value | Count (an integer), Describe (a document), DistanceMatrix (a matrix), ListObjects (a list), AwaitIndex (an index state) |
| `DONE` | `applied` (false when an `if-not-exists` or `if-exists` statement found nothing to do, null when the target does not report it) and `details` | Create, Alter, Drop, Load, Release, Flush, Compact, Snapshot, Restore, DropSnapshot, Clone, RebuildIndex, SwapAlias, RefreshExternal, Truncate, EmbeddingMigration |
| `BATCH` | a list of results, one per contained query or step | BatchQuery (one `ROWS` per query), Transaction (one result per step) |
| `SKIPPED` | the reason | a statement VDBC does not execute (section 6.3, item 10) |

`generatedKeys` (`generated_keys()` in Python) is empty for every other write. A bulk import into an `auto-id` collection reports its
count and no keys, because a file can hold more records than a result should.

The assignments of `ROWS`, `COUNT` and `VALUE` to searches, writes and counts match the values the generated DuckDB
code returns today: hit lists for the searches, `{"insert_count": 4}`, `{"update_count": 1}` and `{"delete_count": 1}`
for the writes, an integer for `count`, and `None` for the DDL statements [GEN-DUCKDB, `run-python.txt`]. The other
assignments are made by this specification and are checked against all fourteen runtimes when the TCK is seeded
(T-EXEC-1). A vendor driver MUST adapt its runtime's return value to the kind of the table.

The `VALUE` of an introspection statement (Describe, AwaitIndex, ListObjects) is a JSON value, and no string in it is
the text of an object. ListObjects is a sorted list of names. Where a vendor's SDKs answer Describe or AwaitIndex in
different shapes by host, the value is the canonical form of D32: the keys of section 9.3, equal in the three hosts,
and a member `vendor` with the SDK's own answer as JSON. Numbers in a result are rounded once, at the end, to six
fraction digits, half to even on the exact binary value, and an integral float is an integer (D32).

### 6.6 ResultSet

A `ResultSet` holds the rows of one `ROWS` result.

1. **Rows.** Each row is a `Hit`: `key` (the record key, a string or a number), `keyField` (the name of the primary key
   field), `score`, `nativeScore`, `fields` (the output fields, nested values as maps), `vectors` (by field name, present
   with `with-vectors` or when MMR needs them), `highlight` and `explanation` (as the target gives them). This is the hit
   of the shared result-shape module, with the key separated from the fields [SHAPES, section 1, "Result"].
2. **Score (D8).** `score` is always the canonical similarity (higher is better) unless the statement writes `score
   native`, in which case it is the target's own score [SEM, N2; GRAMMAR, header]. It is null for statements without a
   score (scroll, get, sample). `ResultSet.scoreInfo()` returns the statement's `$norm.score` entry (form,
   `higherIsBetter`, canonical range or null) and its metric in force [IRS; SEM, N2 and N6]. For the duckdb sample's
   search `similar`, these are form `similarity`, `higherIsBetter` true, range [-1, 1] and metric `cosine` [CONF,
   `duckdb_demo/ir.json`]. `nativeScore` is an optional driver feature: `features().nativeScore` is false by default
   and a driver declares true only when its runtime keeps the target's own score next to the converted one. In 0.1 it
   is wired for Tier 1 drivers only. The prepare option `nativeScore: true` requests it, and `Hit.nativeScore` is set
   exactly when it was requested and the driver declares the feature. Requesting it from a driver that declares false
   raises `VC007` at `prepare`. VDBC offers no other score form: in particular no normalization to [0, 1], because the
   language's bounds (`bounds min 0.2`) are the canonical bounds and a second scale would give the same number two
   meanings.
3. **Groups, total, aggregations.** With `group-by`, `groups()` returns the groups in the order of their best hit, each
   with its value and hits. With `with-total` or `aggregate`, `total()` and `aggregations()` return them. These are the
   second and third result shapes of the shared module [SHAPES, section 1, "Result"]. A driver MUST state in
   `features().windowedTotals` whether totals and aggregations are computed over the candidate window or over every
   match, because the shared module computes them over the window while pgvector counts every match [SHAPES, section 3].
4. **Fetching (D7).** Rows are materialized per statement: the generated method returns the rows of the statement as a
   list, as the runtimes do today [RT-QDRANT, `vector_search`; GEN-DUCKDB, `run-python.txt`], and the `ResultSet` holds
   them. `next()` and `fetchMany(n)` read rows, and iteration in the host's idiom is supported (`for hit in rs`, `for
   await` in TypeScript, `Iterator` in Java). `fetchMany` with no argument uses `fetchSize`, as DB-API's `fetchmany`
   uses `arraysize` [PEP249]. `fetchSize` is a hint, as in JDBC [JDBC-STMT, `setFetchSize`]. `rowCount()` is the number
   of rows, known once the statement returned. `setMaxRows(n)` on the prepared statement caps the rows of a `scroll`,
   the one statement whose row count the program does not bound when it writes no `limit` [SHAPES, section 3, rule 1].
   `features().streaming` is false for every driver of 0.1. Lazy filling of a `ResultSet` for `scroll` is deferred to
   0.2 behind that feature (section 14).
5. **Metadata.** `columns()` lists the output fields with their declared types from the collection definition. Because a
   prepared program knows its output fields before execution, `PreparedStatement.columns(statement)` returns the same
   list without executing, as JDBC's `PreparedStatement.getMetaData` can [JDBC-PS].
6. **Order of rows (D27).** Rows come in the statement's result order [SEM, section 4]. The order among rows whose
   canonical scores are equal is target-defined, and when such rows straddle the statement's limit, which of them
   are returned is target-defined too. A program that needs a total order writes a `sort` that ends with the key.
7. **Stability of scores (D28).** A target may compute canonical scores from index state that it changes in the
   background and that no statement causes or can wait for: the merge of segments that drops deleted and replaced
   records from the statistics of a keyword score, or the per-segment parameters of quantized vectors. Two executions
   over the same records may then return different scores for such a statement, and the order that follows from them
   (a fusion's ranks included). This is not a visibility gap: every record a statement returns is the one section 6.4,
   "Execution", item 9, requires it to see. Where the statement's limit cuts its candidates, which of them it keeps may
   change with the scores too. A program that needs stable scores avoids such constructs on such targets; the driver's
   README names them.
8. **Variation the TCK admits (D34).** The TCK compares a host's results with the recorded ones for equality except
   where `vdbc-tck/volatility.json` says a part of a statement may legitimately differ: canonical scores are compared
   on a grid of six fraction digits (half to even, from the exact binary value), rows of equal score as in item 6,
   the statements item 7 names as multisets, random choices by kind and size, and the keys of a `describe` or `await
   index` value that the server assigns or moves (ids, timestamps, build and merge progress) not at all. The same file
   says what an observed value must still satisfy (an awaited index is finished) and which engine settings a test
   server must pin. A recording carries no exception of its own, and a statement a host returns that the recording
   does not hold is a difference.

### 6.7 Provenance

Every `StatementResult`, and every statement of a `PreparedStatement` before execution, carries its provenance: one
`ProvenanceEntry` per construct the statement uses.

1. **Which constructs.** A statement uses the class row of every object it contains that the index lists (statements,
   concepts, alter operations, extension items) and the feature row of every clause written on such an object, the rule
   of `vecdsl explain` [CLI, `explain`]. The index has feature rows for the features of statement classes [COV,
   `ConstructIds.java`], so provenance is per clause for statements and per class for the concepts inside them.
2. **Entry fields.** `construct` (the construct id), `irPath` (the JSON pointer of the object in the IR, the key of its
   span [IRS, `document.spans`]), `span`, `status`, `pending`, `reason`, `reference`, `calls` (the generated call for each
   host, as the index records it [COV, `CoverageEntry`]) and `coverage` (vendor, source path, SHA-256).
3. **Statuses.** Provenance uses the coverage statuses: `native`, `concealed`, `unsupported`, `not-applicable`. An entry of
   an executed statement is never `unsupported`, because such a statement is refused before execution (D9). This
   specification uses the term of the coverage index and of SEMANTICS.md: concealed, "the runtime composes documented
   calls with the exact vecDSL semantics" [SEM, section 1].
4. **Use.** Provenance answers, per result, which parts of the statement the vendor executed natively and which the
   runtime composed. It is how an application or an agent learns, for example, that score bounds on DuckDB are a
   condition outside the candidate CTE (row `VectorSearch.bounds`, concealed [COV, `index/duckdb.json`]).

## 7. Capabilities

`Connection.capabilities()` is the counterpart of JDBC's `DatabaseMetaData`, "comprehensive information about the
database as a whole" that a tool uses "to discover how to deal with the underlying DBMS" [JDBC-DMD], and of ODBC's
`SQLGetInfo` and `SQLGetFunctions` [ODBC-INFO, ODBC-FUNC]. The same object is available without a connection from the
registry, for a vendor id, at level VDBC Core.

### 7.1 Versions

`versions()` returns the VDBC version, the core version, the toolchain version, the vecDSL range, the IR version, the
host runtime version (section 6.3, item 11), the driver version, the vendor SDK (package, installed version, supported
range) and, when the driver can read it, the server version (`serverVersion()`, null for embedded targets that are the
SDK).

### 7.2 Constructs

1. `coverage()` returns the identity of the index (vendor, source, SHA-256), its row count and the count per status
   with pending rows counted apart, the summary `vecdsl coverage` prints [CLI, `coverage`].
2. `status(constructId)` returns the coverage row or null when the index has no such row.
3. `rows(filter)` returns rows by status or construct prefix.
4. **One source (D10).** The construct answers MUST come from the coverage index file and from nothing else. A core or
   driver MUST NOT carry its own table of constructs. Each host's core ships the fourteen `index/<vendor>.json` files
   byte for byte as the runtime bundle holds them, and answers from them. `coverage().sha256` is the `sourceSha256` the
   file records, and every provenance entry and every `VC` diagnostic carries it, so the identity of an answer is
   checkable by hash. The TCK compares `status()` for every row of every vendor with `vecdsl coverage --json` for the
   same index SHA-256 (T-CAP-1). Refusals that depend on values, which no row records, come from the generated plan as
   `VC003` findings (section 6.4, step 6), so `check(program)` (section 7.3) reports them too.

### 7.3 Programs

`check(text)` (or `check(prepared)`) answers "can this program run here, and how". It returns a `ProgramReport`:
`runnable` (true when no statement has an error or a refusal finding), the diagnostics, and per statement a
`StatementReport` with `runnable`, the construct id, and the constructs it uses split into native, concealed,
unsupported, pending and not-applicable, each with its coverage row. For a valid program its content equals what
`vecdsl explain --target <vendor> --json` reports for the program [CLI, `explain`], extended with the per-statement
verdict and the `VC003` findings of the plan.

### 7.4 Driver features

Driver features are properties of the vendor driver, not of the language, and are therefore not in the coverage index.
`features()` returns them, as `DatabaseMetaData.supportsTransactions` and its siblings do in JDBC [JDBC-DMD]:

| feature | values |
|---|---|
| `transactions` | `none` for every driver of 0.1 (D6); the value `connection` is reserved for a later version |
| `nativeScore` | whether hits can carry the native score next to the canonical one; false unless the driver declares it (D8) |
| `streaming` | whether a `ResultSet` can be filled lazily; false in 0.1 (D7) |
| `cancel` | whether `cancel()` works |
| `timeout` | whether `setTimeout` is enforced by the vendor client or only by the core |
| `async` | whether the host's asynchronous API is native or runs the synchronous one in an executor (D4, section 11) |
| `windowedTotals` | whether totals and aggregations are computed over the candidate window (section 6.6) |
| `sessionSettings` | the session settings the driver changes on a wrapped client (section 6.3) |

`cancel` is true only when the vendor can stop a running call: DuckDB (`interrupt`) and PostgreSQL (the cancel
request, `psycopg.Connection.cancel_safe`; the runtime then rolls the statement's transaction back, so a cancelled
import leaves nothing). Qdrant has no operation that stops a running request and the synchronous client cannot be
interrupted, so its driver reports `cancel` false and `timeout` "core"; qdrant-client's per-request HTTP timeout is a
connection option (`timeoutSeconds`), not a statement timeout. A request that does not get a connection within it is
a connect timeout (`VT001`); a statement the core stops at its deadline is `VT000` (section 8.2) (D23).
Since D33 `timeout` says only whether the driver also passes `setTimeout` to the vendor client (`vendor`) or not
(`core`): the core bounds every statement either way (section 6.4, "Execution", item 6).

## 8. Errors and diagnostics

### 8.1 Diagnostic

A `Diagnostic` is one finding of preparation or execution. Its fields:

| field | content |
|---|---|
| `severity` | `error`, `warning` or `information` |
| `code` | the VDBC code (section 8.2) |
| `detail` | the code of the component that found it, always set: the validator's code (`t.vf.ambiguous`, `wf.recall.one`), the Xtext linking or syntax code, `vecdsl.coverage.unsupported`, the generator's feature name for `VC003`, a vendor code, or the VDBC code itself when no component code exists |
| `source` | `parser`, `linker`, `validator`, `coverage`, `planner`, `binder`, `driver` or `vendor` |
| `message` | the component's message, verbatim |
| `statement` | index and label of the statement, when there is one |
| `construct` | the construct id, when the finding concerns one |
| `irPath` | the JSON pointer of the object in the IR, when the IR exists |
| `range` | `offset` and `length` in the text, and `line`, `column`, `endLine`, `endColumn`, 1-based as `vecdsl check` prints them [CLI, `check`]; offsets count UTF-16 code units, as the spans of the IR do, because the toolchain computes them on Java strings [IRS, `span`] |
| `coverage` | the coverage row (vendor, construct, status, pending, reason, reference, index SHA-256) for `VC` findings |
| `vendor` | for vendor errors: the vendor's code, message and exception type, preserved |

**Projections.** Two projections are normative because the TCK uses them:

1. The errors of a rejected program, projected to `severity`, `code` (taken from `detail`), `message`, `line` and
   `column` in the validator's order, MUST equal the diagnostics document `vecdsl check --json` prints for the program,
   which is the conformance document of the program [CLI, `check`; IRS, `diagnostics`; CONF].
2. A diagnostic converts to an LSP `Diagnostic` [LSP] with a zero-based range, `code` = `detail`, `source` = "vecdsl",
   and `data` holding the VDBC code, the construct and the coverage row.

### 8.2 Codes (D14)

Codes are five characters, a two-character class and a three-character subclass, in the spirit of SQLSTATE [JDBC-EX,
ODBC-STATE]. All VDBC classes begin with `V`, a class letter that the SQL standard leaves to implementations: classes
beginning with 0 to 4 or A to H are reserved by the standard, those beginning with 5 to 9 or I to Z are
implementation-defined [SQLSTATE-PG, SQLSTATE-DB2]. The `detail` field of the diagnostic is always set (section 8.1), so
the component's own code is never lost behind the VDBC code.

| code | category | meaning | retry may succeed |
|---|---|---|---|
| VP000 | parse | syntax error | no |
| VV000 | validation | validator error (detail: the validator's code) | no |
| VV001 | validation | unresolved reference (detail: the Xtext linking code) | no |
| VV002 | validation | IR version outside the core's vecDSL range | no |
| VC001 | capability | construct unsupported on the target (coverage row unsupported) | no |
| VC002 | capability | construct supported by the vendor, generation pending | no |
| VC003 | capability | value unsupported on the target (generator or runtime refusal) | no |
| VC004 | capability | the program's `targets` list excludes the target | no |
| VC005 | capability | no executing driver for the target (VDBC Core only) | no |
| VC006 | capability | concealed construct refused by the connection's policy | no |
| VC007 | capability | driver feature not supported (transactions, cancel, native score, `onError: continue` on a program that writes), the counterpart of SQLSTATE class 0A [JDBC-FNS] | no |
| VB001 | binding | unknown parameter | no |
| VB002 | binding | value of the wrong type | no |
| VB003 | binding | missing value and no default | no |
| VB004 | binding | environment variable not set | no |
| VB005 | binding | vector of the wrong dimension | no |
| VE000 | vendor | vendor error | no |
| VE001 | vendor | transient vendor error (unavailable, overloaded, rate limited) | yes |
| VE002 | vendor | conflict (existing id on insert, failed `if-version`) | no |
| VE003 | vendor | object not found (collection, index, alias) | no |
| VN000 | connection | cannot connect | yes |
| VN001 | connection | connection lost | yes |
| VN002 | connection | secret value in a URL or in options refused; as a warning, a secret literal in program text (section 10) | no |
| VN003 | connection | vendor SDK version outside the supported range | no |
| VN004 | connection | client object of the wrong type for the target | no |
| VT000 | timeout | statement timeout | yes |
| VT001 | timeout | connect timeout | yes |
| VT002 | timeout | statement cancelled (`cancel()`) | yes |
| VS000 | state | object closed | no |
| VS001 | state | result already consumed | no |
| VI000 | internal | internal error of the core, the driver or the toolchain (toolchain not found, not started, wrong version, exited during a request) | no |

The last column is the `transient` flag of the exception, the distinction JDBC draws between `SQLTransientException`,
where a retry "might be able to succeed", and `SQLNonTransientException`, where it "would fail unless the cause ... is
corrected" [JDBC-T, JDBC-NT].

### 8.3 Exceptions (D14)

Every exception VDBC raises has `code`, `category`, `message`, `transient`, `diagnostics` (one or more) and a cause
chain, the information JDBC's `SQLException` carries (description, SQLState, vendor code, chained exceptions, cause)
[JDBC-EX] and ODBC's diagnostic records carry (SQLSTATE, native error code, message) [ODBC-DIAG]. Classes by category:
`PrepareError` (VP, VV, and VC at preparation), `CapabilityError` (VC at execution), `BindingError` (VB),
`VendorError` (VE), `ConnectionError` (VN), `TimeoutError` (VT), `StateError` (VS), `InternalError` (VI), and
`ExecutionError`, which wraps the error of the failing statement of a multi-statement execution with the results that
completed (section 6.4). Exceptions are unchecked in Java: `VdbcException extends RuntimeException`, not
`SQLException`, because VDBC codes are not SQLSTATEs of a SQL database and the vecDSL runtimes already raise unchecked
errors (`UnsupportedFeature extends UnsupportedOperationException` [RT-DUCKDB-JAVA]). Section 11 gives the per-host
hierarchy, including the DB-API names the Python classes derive from.

**Vendor errors.** A vendor driver MUST NOT replace, alter or mask the vendor's error. It MUST preserve the vendor's
message and code in `Diagnostic.vendor` and keep the vendor exception as the cause, the rule ODBC sets for every
component that relays another component's diagnostics [ODBC-RULES]. It chooses only the VDBC code (VE000 to VE003, VN,
VT) and the `transient` flag.

## 9. Driver SPI

A vendor implements the SPI once per host. The core does everything else.

### 9.1 What the vendor driver implements

| SPI element | obligation |
|---|---|
| `descriptor()` | vendor id, driver version, VDBC version, vecDSL range, SDK package and supported range, conformance level (section 4), host versions above the minimum of section 5, item 7, if any |
| `features()` | the driver features of section 7.4 |
| `accepts(url)`, `open(url, options)` | build a vendor client from the URL and options, owning it; never from secret values (section 10) |
| `wrap(client, options)` | adopt an application's client without owning it; apply and report session settings (section 6.3) |
| `isValid(session, timeoutMs)` | a positive check of the client, what `Connection.isValid` answers (section 6.3, item 4) |
| `execute(session, plan, bindings, context)` | call the plan's generated method on the session's client with the bound arguments and return its raw result in the shapes of section 9.3; honor the context's timeout and cancellation |
| `translate(error)` | map a vendor exception to a VDBC code and `transient` flag, keeping the vendor's code and message (section 8.3) |
| `serverVersion(session)` | the server version or null |
| `close(session)` | release the session; close the client only when owned |

The driver ships, or depends on, the vendor's runtime library for its host, the library the generated code imports
today (for example `vecdsl_duckdb_runtime.py` and `vecdsl_qdrant_runtime.py` [RT-DUCKDB, RT-QDRANT]). The generated
module the core loads imports that library, so the driver's version of the library MUST be the one the toolchain
version of the core generates against. The core imports a generated program only when the runtime library the driver
installed has the bytes of the one the toolchain generated next to the program; otherwise `prepare` reports a `VI000`
warning (detail `vecdsl.core.runtime`) and `execute` refuses the program (D22).

A session the driver returns carries the vendor's own client, which `Connection.unwrap()` returns, and the client
object of the generated runtime library, which the generated methods take; for a wrapped client it also lists the
session settings the driver changed (section 7.4). Each host's SPI exposes the helpers a driver needs to build what
the SPI returns (SDK information, driver features, a VDBC error of a given code, the runtime refusal of SPEC 9.4,
rule 2) and the result kind of an IR node by the table of section 6.5 (`kind_of` in Python, `kindOf` in TypeScript and
Java's `Spi`, D40); in Python they are part of `vecdsl.spi` [`vdbc/api/python/vecdsl/spi.pyi`]. In TypeScript the driver gives
the core its runtime libraries through `VendorDriver.runtime()`: for each library the file name the generator gives
it, the text the driver installed and the module it loaded, and a resolver of the vendor SDK; the identity check above
compares that text with the generated copy, line ends aside [`vdbc/api/typescript/vdbc.d.ts`] (D29).

### 9.2 What the core does for every vendor

Registry and URL parsing; the toolchain bridge (the in-process toolchain in Java, the toolchain process in Python and
TypeScript) for parsing, linking, validation, the targets check, IR production and generation; the module cache and
the ahead-of-time directory; capability analysis against the vendor's coverage index; planning, including the
detection of value refusals in the generated module; parameter metadata, binding, type and dimension checks,
environment resolution; the pre-flight check and the orchestration of multi-statement programs; result normalization
into `ResultSet` (score metadata from the IR, the shapes of the shared module); provenance; diagnostics and the error
taxonomy; version checks; instrumentation events.

### 9.3 Statement plans and raw results

A `StatementPlan` carries the statement's index, label, construct id, result kind, the IR node of the statement, the
collection definitions it refers to (key field and type, vector fields with dimension and metric, the information the
generated code passes to the runtime, for example `collection={"name": "products", "key": "id", "key_type": "int", ...}`
[GEN-QDRANT, `similar`]), the parameters it reads, its provenance, and `compiled`, the generated method of the statement
loaded from the generated module (section 3.1). `compiled` is always present: a plan without it is an internal error
(`VI000`). In Python `compiled(runtime_client, bindings)` builds the generated program class over the session's runtime
client and calls the statement's method with the bound values, mapped from the vecDSL parameter names to the method's
argument names, which the core reads from the generated module's `run` function (D22).

A `RawResult` is one of: a list of candidate hits `{key, score, nativeScore?, fields, vectors?, highlight?, explanation?}`,
a list of groups `{group, hits}`, `{hits, total?, aggregations?}` (the three result shapes [SHAPES, section 1]); a map
of named counts, which may hold the list `generated_keys` beside them; a JSON value; nothing; or a list of raw results for `BATCH`. The core turns it into the
`StatementResult` of section 6.5. For a `BATCH` plan the driver adapts the hits of the items whose child (the `queries`
of a BatchQuery, the `methods` of a Transaction, in the plan's IR node) has kind `ROWS`; it learns that kind from the
SPI's `kind_of` (`kindOf`), never from a core's internal modules or a copy of the table of its own (D40).

The raw result of `await index` in the canonical form (D32) is an object with `index`, `field`, `type`, `metric`,
`params` (the declared parameters as a flat map of text), `state`, `total_rows`, `indexed_rows`, `pending_index_rows`
and `vendor`; that of `describe` has `collection` (`name`, `description`, `aliases`, `ttlSeconds`, `fields`,
`functions`), `count` with `stats`, `indexes` (the keys of `await index` per index) with `index progress`, and
`vendor`. The keys are read from the vendor's answer and are null where it does not carry them; `vendor` is that answer
converted to JSON, never the text of an SDK object.

### 9.4 Rules for vendor drivers

1. A driver MUST execute a plan with the semantics of SEMANTICS.md, including the canonical score conversion of N2,
   which the runtimes already perform (for example the Qdrant runtime negates Euclid and Manhattan distances [RT-QDRANT,
   `similarity`]).
2. A driver MUST NOT execute a plan the core refused, and MUST raise `VC003` with the runtime's message when its
   runtime refuses a value at run time that the plan did not detect. Today the generators turn an `Unsupported` raised
   while generating a statement into a call `rt.unsupported(vendor, feature)` in that statement's generated method, so
   the refusal surfaces when the statement runs [CODE]. The core detects these before execution (section 6.4, step 6).
   A refusal the runtime raises from a value it sees only at run time (for example a shape refusal of the shared
   module [SHAPES, section 2, "Refusals"]) reaches the driver, which translates it to `VC003`.
3. A driver MUST NOT add retries, caching or pooling of its own. These belong to the vendor client.
4. A driver MUST NOT log program text, parameter values or credentials. Instrumentation is the core's (section 13).
5. A driver MUST NOT depend on the toolchain. It receives generated code through the plan and never runs the generators
   itself.
6. A driver MUST NOT provide the visibility of section 6.4, "Execution", item 9, by code of its own: the waits
   are the generated runtime's, so a generated program and a VDBC execution behave alike. A driver whose target
   cannot hold the rule for a construct names that construct under "Visibility" in its README.

The parts of these rules, of section 3 (a driver does not parse, validate or decide capability) and of section 9.1 (the
driver's public surface is the SPI) that can be checked on the source are checked in CI by `tools/architecture/check.py`
(`.github/workflows/architecture.yml`), with the definitions of D38. Two constructs are not retries or waits in the sense
of rules 3 and 6 and are recorded in the check's register with their reason: the recovery of a session after a statement
was stopped (a bounded ROLLBACK, a cancel request), and the timer of a cancellation watch that honors the context's
deadline and cancel (section 6.4, "Execution", item 6).

## 10. Security

1. **Credentials stay out of program text (D12).** Secrets reach a target through the vendor client the application
   built, or through environment variables. The grammar already restricts secrets in a program to strings or
   environment references [SEM, section 5, Literals], and the generated code reads credentials from the environment (for
   example `VECDSL_QDRANT_API_KEY` [GEN-QDRANT]). The coverage index records API keys written in a script as unsupported
   on Qdrant [COV, `index/qdrant.json`, `Concept Connection`]. `prepare` MUST report a string literal in a
   secret-bearing attribute (`apiKey`, `password`, `token` of a Connection [IRS, `Connection`]) as a warning `VN002` on
   the prepared statement, and MUST accept an environment reference there without a finding. In no case is a credential
   read from program text, because program-level connection statements are not executed (section 6.3, item 10). The
   finding is a warning and not an error so that `prepare` rejects no program the editor accepts (D9). A validator
   warning for the same case, which would make the editor show it too, is an RFC for a later specification (section 14).
2. **No secrets in URLs or options.** Section 6.1 and 6.3.
3. **Bindings are values, never text.** A bound value MUST NOT be spliced into program text or into a native query.
   Bound values are arguments of the generated method, and the generated code passes them as vendor query parameters,
   as the runtimes do today (DuckDB SQL with `$n` placeholders [GEN-DUCKDB, `similar`], and Redis and Vespa pass every
   value as a query parameter [SEM, section 5]).
4. **Generated code.** The code the core loads is produced by the vecDSL generators from a validated program (section
   3.1). Every string literal of the program reaches that code only through the generators' quoting, and the TCK MUST
   include programs whose string literals contain the host language's quote and escape characters (T-SEC-3). A module
   loaded from the cache or an ahead-of-time directory MUST be used only when its manifest key matches (section 3.1,
   items 3 and 4), so a module written for another program is never loaded for this one.
5. **Instrumentation is opt-in** and never records parameter values, vectors, records or credentials (section 13).

## 11. Host renderings

| concept | Python (`vecdsl`) | TypeScript (`@vecdsl/driver`) | Java (`org.ftn.vecdsl.vdbc`) |
|---|---|---|---|
| minimum host (D18) | Python 3.11 | TypeScript 5.9, target ES2022, Node 22 | Java 21 |
| module globals | `apilevel = "vdbc-0.1"`, `threadsafety = 1`, `paramstyle = "named"` [PEP249] | `VDBC_VERSION` | `Vdbc.VERSION` |
| registry | `vecdsl.connect`, `vecdsl.wrap`, `vecdsl.prepare`, `vecdsl.drivers` | `connect`, `wrap`, `prepare`, `registerDriver` | `Vdbc.connect`, `Vdbc.wrap`, `Vdbc.prepare` |
| execution style (D4) | synchronous; `vecdsl.aio` is an asynchronous facade that runs the synchronous API in an executor, `features().async` is `executor` | asynchronous, `Promise`, `features().async` is `native` | synchronous, `features().async` is `none` |
| toolchain (D16) | external: `vecdsl serve` process, `ToolchainOptions` | external: `vecdsl serve` process, `ToolchainOptions` | in-process |
| connection | `Connection` (context manager) | `Connection` (`close()` returns a `Promise`) | `Connection extends AutoCloseable` |
| prepared program | `PreparedStatement` | `PreparedStatement` | `PreparedStatement extends AutoCloseable` |
| rows | `ResultSet` iterable of `Hit` | `ResultSet` async iterable of `Hit` | `ResultSet extends Iterable<Hit>, AutoCloseable` |
| errors | `vecdsl.Error` and subclasses, DB-API names as base classes | `VdbcError` and subclasses with `code` | `VdbcException extends RuntimeException` and nested subclasses with `getCode()` |
| driver discovery (D11) | entry points `vecdsl.drivers` | explicit registration | `ServiceLoader<VendorDriver>` |
| thread safety | `threadsafety = 1`: the module is shared, a connection is not [PEP249] | one connection per task at a time | one connection per thread at a time |

**Python exceptions (D14).** The classes derive from the DB-API names so that code written against DB-API catches
them [PEP249, Exceptions]: `PrepareError` and `BindingError` (VB001, VB003, VB004) from `ProgrammingError`;
`BindingDataError` (VB002, VB005) from `DataError`; `CapabilityError` from `NotSupportedError`; `VendorError` from
`DatabaseError` and `VendorConflictError` (VE002) from `IntegrityError`; `VdbcConnectionError` (VN) and
`VdbcTimeoutError` (VT) from `OperationalError`; `StateError` from `InterfaceError`; `DriverInternalError` (VI) from
`InternalError`; `ExecutionError` from `Error`. Only the prefixed names `VdbcConnectionError` and `VdbcTimeoutError`
are exported: the module defines no `ConnectionError` or `TimeoutError`, because those names are Python built-in
exceptions and a module attribute of the same name would shadow them for code that imports the module's names.

**Python asynchronous facade (D4).** `vecdsl.aio.connect` and `vecdsl.aio.wrap` return an `AsyncConnection` whose
methods are coroutines that run the synchronous connection in an executor (`asyncio.to_thread`). Results are the
synchronous objects of section 6.5, already materialized (D7). An MCP server built on asyncio uses this facade until
a native asynchronous driver exists. `features().async` reports `executor`.

## 12. Relation to JDBC, ODBC and DB-API

| VDBC | JDBC | ODBC | DB-API | holds or breaks |
|---|---|---|---|---|
| Registry, URL | `DriverManager`, `jdbc:` URL [JDBC-DM] | Driver Manager, DSN | module `connect()` | holds; the vendor segment selects the driver without probing |
| Connection over a vendor client | none | none | none | breaks: JDBC drivers speak the wire protocol, VDBC drivers sit on the vendor SDK |
| `prepare` | `prepareStatement` [JDBC-CONN] | `SQLPrepare` | `execute` prepares and runs [PEP249] | breaks: the client parses, links and validates against the metamodel, checks capability and generates the code before the server sees anything (D1, D2) |
| name resolution | by the server at execution | by the server | by the server | breaks: references resolve at link time in the program (D3) |
| `$name` binding | `?` positional [JDBC-CONN] | `?` | five paramstyles [PEP249] | holds, with named and typed parameters declared by the program |
| several results | `getMoreResults` [JDBC-STMT] | `SQLMoreResults` [ODBC-MORE] | `nextset` [PEP249] | holds, with a kind on every result |
| `ResultSet` | `ResultSet` | bound columns | cursor fetch | holds for rows; adds canonical score, groups, totals, provenance |
| Capabilities | `DatabaseMetaData` [JDBC-DMD] | `SQLGetInfo`, `SQLGetFunctions` [ODBC-INFO, ODBC-FUNC] | none | holds and extends: per construct, from a published index, with the reason and the reference |
| conformance levels | `jdbcCompliant()` [JDBC-DRV] | Core, Level 1, Level 2 [ODBC-LEVELS] | none | holds, tied to the vecDSL tiers |
| error codes | SQLState, subclasses by class [JDBC-EX] | SQLSTATE and diagnostic records [ODBC-DIAG] | exception classes [PEP249] | holds; codes in an implementation-defined class |
| transactions | `setAutoCommit`, `commit`, `rollback` [JDBC-CONN] | `SQLEndTran` | `commit`, `rollback` [PEP249] | breaks: most targets have no multi-statement transactions (D6) |
| modality per host | one modality: a library in the JVM | one modality: a shared library behind the driver manager | one modality: a module | breaks (D16): Java is an embedded library, Python and TypeScript are an external toolchain plus generated runtime adapters, under one API and one SPI |
| provenance per clause | none | none | none | new |

## 13. Instrumentation (D13)

Instrumentation exists for the developer study and is opt-in.

1. The core emits events to registered listeners: `prepare.start`, `prepare.end` (diagnostic codes, counts, duration,
   cache hit or miss, and `cache`: `hit`, `miss` or `aot`), `execute.start`, `statement.end` (statement label,
   construct id, kind, row or count size, duration, status, `outcome`: `ok`, `failed`, `skipped` or `refused`; the
   provenance summary, the count of native and of concealed constructs; and the `calls` the coverage rows name for
   the host, which are the documented calls, not observed traffic), `error` (code, category, transient, and for a
   vendor error the vendor's error type and code), `connection.open` (the driver's name and version),
   `connection.close`, `toolchain.start`, `toolchain.exit`. Vendor drivers emit nothing of their own.
2. No listener is registered by default. A listener is registered in code, or by an environment variable that names a
   local file for a JSON Lines recorder. Nothing is sent over a network by the core.
3. Events never contain parameter values, vectors, records, hit keys or fields, document bodies, credentials,
   environment values, URLs, host names (the vendor id only) or vendor error messages. Program text is included only when the
   listener is created with an explicit `includeProgramText` consent flag, which the study's recorder sets after the
   participant's consent. Without the flag, events carry the SHA-256 of the program text.
4. The listener API is part of the core. An adapter that maps events to OpenTelemetry database client spans, whose
   conventions treat parameter values as opt-in and recommend parameterized query text [OTEL-DB], is a separate,
   optional distribution (`vecdsl-otel` on PyPI, `@vecdsl/otel` on npm, `io.github.evolvec.vecdsl:vecdsl-otel` on Maven
   Central). The core MUST NOT depend on OpenTelemetry (T-INS-3).
5. **The recorder.** The core's JSON Lines recorder writes one JSON object per event and line, with `v` (1), a
   random `session` id per host process and a sequence number. It is registered in code, or by the environment
   variable `VECDSL_EVENTS` naming a local file; program text is included only by the recorder's constructor
   flag. Besides what item 3 excludes, events never contain hit keys or fields, URLs, host names, environment
   values or vendor error messages; a vendor error appears as its type and code. A recording is read as JSON, one
   value per line: the hosts write the same names and values, but not the same bytes (whitespace between tokens
   differs), so tools and the TCK compare parsed values, never lines as text (D29).

## 14. Deferred items

Everything else in this document is decided. The items below are the only open ones.

| item | status | where |
|---|---|---|
| Lazy filling of a `ResultSet` for `scroll`, behind `features().streaming` | Deferred to 0.2 (D7) | section 6.6, item 4 |
| A schema or import clause that lets a prepared text refer to declarations outside it | RFC for a later specification (D3), drafted during the Python block | section 6.3, item 7 |
| A validator warning for a string literal in a secret-bearing attribute of a Connection | RFC for a later specification (D12) | section 10, item 1 |
| `onError: continue` for a selection of a program's statements (`execute(statements=[...])`), so that a program with declarations can run its queries under `continue` | Deferred to 0.2 (D5, amended 21 November 2026) | section 6.4, "Execution", item 5 |

Closed: the SEMANTICS.md sentence of D26 entered SEMANTICS.md, section 1, "Sequence", on 26 November 2026. `duckdb`
as a vendor id, which section 2, "target", relied on, is part of specification 1.1 (21 November 2026); a program for DuckDB may write `targets [ duckdb ]`, and the core's range `>=1.0,<2.0` covers it (D21).

## Changes

Revisions of this document after its first version. VDBC's version stays 0.1.

| date | section | change |
|---|---|---|
| 19 November 2026 | 6.4, "Execution", item 5 | `AwaitIndex` is read-only for `onError: continue`: it observes index state and changes nothing. The read-only program is now defined by naming its kinds (`ROWS`, `VALUE`), the kinds that exclude it (`COUNT`, `DONE`, `BATCH`) and `AwaitIndex` explicitly. Recorded in DECISIONS.md, D5, and TRACEABILITY.md, T-EXEC-5. |
| 19 November 2026 | 6.4, "Rejection" | The equality of the error sets of `prepare` and the editor holds for a program loaded in a resource set of its own; an editor workspace that indexes several files may resolve references across them. Stated as the definition of the comparison, not as a claim about the editor. Recorded in DECISIONS.md, D9, and TRACEABILITY.md, G3-1. |
| 20 November 2026 | 3.2, item 6 (core options); 5, item 6; 6.4, "Generation failures" | Three decisions of the first core (D20): a coverage index that differs from the shipped one refuses the toolchain with `VI000` (detail `vecdsl.toolchain.coverage`); a generator failure at `prepare` is a `VI000` warning (detail `vecdsl.toolchain.generation`), not a rejection, so the rejection set stays the editor's, and `execute` raises `VI000`; the jar is the core option `toolchain.jar` (or `VECDSL_CLI_JAR`), and the default of `toolchain.command` is the resolution order of D19. |
| 20 November 2026 | 6.4, "Execution", item 3; section 4 | The pre-flight check precedes the driver lookup. At level Core, `execute` runs the pre-flight check and raises `VC005` only for a program that passes it, so a binding error or a refusal (`VB003`, `VC002`, `VC006`) is reported before `VC005`. The order was unstated; the TCK had assumed it. Recorded in DECISIONS.md, D5, and TRACEABILITY.md, T-LVL-2. |
| 21 November 2026 | 2, "target" and "IR"; 5, items 2 and 6; 14 | specification 1.1: the fourteen vendor ids are the IR schema's, `duckdb` included; the IR is described by the 1.1 schema, which admits IR 1.0 documents. A core accepts a toolchain whose IR versions lie in its range instead of one exact version, and prepares IR 1.0 and 1.1 documents alike (D21). The vendor id leaves the list of open items. Recorded in DECISIONS.md, D21, and TRACEABILITY.md, T-VER-1. |
| 21 November 2026 | 6.4, "Execution", item 5; 14 | Read-only programs and D3: in 0.1 a program that queries anything carries its `create ... if-not-exists`, whose kind is `DONE`, so only programs whose statements name no declared object are read-only. 0.1 keeps the rule as it is; a selection of statements under `continue` is a 0.2 item. Recorded in DECISIONS.md, D5, and TRACEABILITY.md, T-EXEC-5 (narrowed). |
| 21 November 2026 | 6.4, "Execution", item 6; 8.2 | A cancelled statement raises the new code `VT002` (timeout category, transient), with the vendor's interrupt error as its cause; it was the vendor's `VE000` before. Recorded in TRACEABILITY.md, T-EXEC-6. |
| 21 November 2026 | 9.1; 9.3 | What the first two drivers needed beyond the SPI: `isValid`, the session's runtime client and settings, the helpers of the SPI (`vecdsl.spi` in Python: `sdk_info`, `driver_features`, `driver_error`, `RuntimeRefusal`), the identity check of the runtime library, and how `compiled` is called. Recorded in DECISIONS.md, D22, and `api/python/vecdsl/spi.pyi`. |
| 21 November 2026 | none (TRACEABILITY.md) | T-RS-1 compares the samples and targets with a recorded `results.json`; a sample VDBC refuses in the pre-flight check is reported, not compared. |
| 21 November 2026 | 6.4, step 3 | A word of the targets list that is not a vendor id (`wf.targets.unknown`, step 2) excludes no target, so `prepare` reports the editor's error and no `VC004` for it; `vecdsl serve` computes `admitted` from the vendor ids of the list. The conformance corpus gains the rejected program `wf_targets_unknown`. Recorded in TRACEABILITY.md, G3-1. |
| 22 November 2026 | 6.1, item 4; 6.3, item 3; 7.4 | The Qdrant and pgvector drivers (accepted on 21 November 2026): the vendor parts of the four drivers' URLs (qdrant-client's local mode included), credentials named by an option and read through the resolver (unset means none), pgvector's autocommit on a wrapped connection, what a server can stop (`cancel`, `timeout`; a Qdrant request without a connection within `timeoutSeconds` is `VT001`). Recorded in DECISIONS.md, D23, and TRACEABILITY.md, T-SPI-1, T-RS-1 and T-EXEC-1 (random choices compared by kind and size). |
| 22 November 2026 | 3.1, item 3; 5, item 6 | The module cache key gains the toolchain's build identity (`build` of the toolchain's first response, the SHA-256 of its jar), so a rebuilt toolchain of the same version never serves a module of the previous build; a cached module whose runtime library differs from the driver's is generated once more before it becomes a `VI000` finding. Recorded in DECISIONS.md, D24. |
| 24 November 2026 | 6.4, "Execution", item 9; 9.4, rule 6; 14 | Visibility inside one execution: a statement sees the effect of every statement of the same execution that completed before it; the waits are the generated runtime's, never a driver's; `async` and a read with `consistency eventual` or `bounded`, or `as-of`, are the two written exceptions. An erratum for SEMANTICS.md is listed in section 14. Recorded in DECISIONS.md, D26, and TRACEABILITY.md, T-EXEC-7. |
| 25 November 2026 | 6.6, item 7 | Scores computed from index state a target changes in the background (segment merges of keyword statistics, quantized vectors) may differ between executions over the same records, and so may the order they give. The TCK compares a statement the recording marks `scoreVolatile` as a multiset of its records, and one also marked `volatileCut` (the limit's selection moves) by count, distinct keys and the fields of the recorded keys. Recorded in DECISIONS.md, D28, and TRACEABILITY.md, T-RS-1 and T-EXEC-1. |
| 24 November 2026 | 6.6, item 6 | The order among rows of equal canonical score, and which of them a limit keeps, is target-defined; a total order is written with a `sort` that ends with the key. The TCK compares such rows as a set, and a group the limit cuts by score and count. Recorded in DECISIONS.md, D27, and TRACEABILITY.md, T-RS-1 and T-EXEC-1. |
| 24 November 2026 | 13, items 1, 3 and 5 | The recorder of the developer study: JSON Lines with `v`, `session` and `seq` on every line, registered in code (Python `vecdsl.JsonLinesRecorder`) or by `VECDSL_EVENTS`; program text only by the constructor flag; new fields (statement label, outcome, provenance summary, the coverage rows' calls, cache, driver name and version, transient, vendor error type and code) and new exclusions (hit keys and fields, URLs, host names, environment values, vendor error messages). Recorded in DECISIONS.md, D13, and TRACEABILITY.md, T-INS-4 and T-INS-5. |
| 26 November 2026 | 6.1, item 7; 9.1; 13, item 5; 14 | The decisions of the TypeScript and Java cores that bind later drivers (D29): the detached `prepareIr` in TypeScript and Java; `VendorDriver.runtime()` in TypeScript; vdbc.d.ts gains `ToolchainOptions.jar`, the detached `prepareIr`, `VdbcError.parameter` and `VendorDriver.runtime()` with `RuntimeLibrary` and `RuntimeSupport`; a recording is compared as parsed JSON, not as bytes. The D26 erratum of SEMANTICS.md is done, so its row left section 14. |
| 4 December 2026 | 6.5; 9.3 | The value of an introspection statement is JSON without the text of an object; where a vendor's SDKs differ by host (Milvus), Describe and AwaitIndex return canonical keys plus the SDK's answer in `vendor`; result numbers are rounded once, at the end, to six digits half to even. Recorded in DECISIONS.md, D32. |
| 3 December 2026 | 6.3, item 13; 6.4, "Execution", item 6; 7.4 | Core-owned deadlines (D33): every operation that can wait on the vendor (connect, wrap, isValid, each statement, close, prepare) returns within a deadline of the core whatever the SDK does; the connection options `deadline.*`; an abandoned call never blocks `close()`; an abandoned write leaves the connection possibly dirty, re-validated before the next statement (`VN001`); `features().timeout` says only whether the driver also passes the timeout to the SDK. Recorded in DECISIONS.md, D33, and TRACEABILITY.md, T-EXEC-8 and T-CONN-6. |
| 3 December 2026 | 6.6, item 8 | The variation the TCK admits between a host's results and the recordings is one machine-readable model, `vdbc-tck/volatility.json` (score grid, random choices, volatile keys of introspection values, constraints on awaited indexes, named statements of D27 and D28, engine pins); recordings carry no exceptions of their own. Recorded in DECISIONS.md, D34, and TRACEABILITY.md, T-RS-1 and T-EXEC-1. |
| 3 December 2026 | 5, items 8 to 11 | Versions, compatibility and the breaking-change check: every public contract has a version marker and a check (COMPATIBILITY.md); breaking and additive changes are defined; a breaking change is announced in the change that makes it and CI refuses an unannounced one; the 0.x rule until the contracts are declared stable; the ranges a driver declares (its own VDBC version and vecDSL range, a core range in every host); deprecation for one minor version. Item 1 is read with item 9. Recorded in DECISIONS.md, D36. |
| 1 December 2026 | 3; 9.1; 9.4 | The parts of the driver rules that can be checked on the source are checked in CI (`tools/architecture/check.py`), with a register of permitted constructs and open items and a budget per driver. Session recovery after a stopped statement and the timer of a cancellation watch are named as neither retries nor visibility waits. Recorded in DECISIONS.md, D38. |
| 6 December 2026 | 5, item 10; 9.1; 9.3 | The SPI's child kind and the drivers' own versions (D40): each host's SPI gives the result kind of an IR node (`vecdsl.spi.kind_of`, `kindOf` of `@vecdsl/driver`, `Spi.kindOf` in Java), with which a driver finds the `ROWS` children of a `BATCH` plan; no driver imports `vecdsl._ir` or `@vecdsl/driver/internal` or keeps a copy of the table of 6.5 any more. Additive by D36. The Python drivers declare `vdbc_version` and `vecdsl_range` in their descriptors, the toolkit's `Descriptor` lends none and the core refuses a driver that declares none with `VI000`; the Java drivers name the core as the range `[0.1.0,0.2.0)`. Recorded in DECISIONS.md, D40. |
| 16 December 2026 | 6.4, "Execution", item 3 | The pre-flight check refuses a parameter whose value is null (bound, or its default) when an `eq`, `neq`, `in` or `not_in` comparison takes it as its value, with the code and message of the validator's refusal of a comparison with the literal null (`VV000`, detail `wf.cmp.nullLiteral`), so the three behaviors of the engines do not return through a parameter. A program that passed before and bound null this way is refused before any vendor call; vecDSL is not public yet. |
| 25 December 2026 | 6.5; 9.3 | The `COUNT` result of an insert into an `auto-id` collection holds the generated keys in the order of its records (`generatedKeys`); the raw result carries them as the list `generated_keys` beside the counts, and the Java SPI has `Spi.counts` for the drivers. Additive by D36. Recorded in DECISIONS.md, D41, and TRACEABILITY.md, T-SEM-1. |
| 26 December 2026 | 6.4; 6.6; 9.1 | Whole numbers beyond 2^53 - 1 in TypeScript, where a number does not hold each of them. A number that JavaScript has rounded already is refused in an `int` parameter and in the integer fields of a `records` parameter (`VB002`); a BigInt is accepted in `int`, `records` and `json` values, as a number where one holds it, and refused beyond that unless the driver declares that its SDK carries it (`DriverFeatures.wideIntegers`: `fields` for Milvus, `all` for Qdrant). A key, an integer field, a group, a minimum, a maximum or a term that the SDK may have rounded ends the read with `VE000`. Additive by D36. |
