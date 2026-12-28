# VDBC 0.1: decision record

You do not need this page to use vecDSL. It explains to contributors why the driver interface is the way it is.

The design decisions of VDBC 0.1, decided by the language designer on 19 November 2026. Each entry gives the question,
the options that were considered, the decision, the reason it was taken, its consequences for the specification
and the TCK. Evidence cites external sources by
their keys in REFERENCES.md and vecDSL sources by file and section. Counts quoted from the coverage indexes were taken
from `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/` on 19 November 2026 (456 rows per vendor).

## Summary

| id | question | decision |
|---|---|---|
| D1 | execution model | B: generate and load, content-addressed cache, ahead-of-time mode |
| D2 | core per host | A: the Xtext toolchain for text in every host, the IR the only input of the vendor SPI |
| D3 | name resolution | A: whole programs only in 0.1; schema or import clause as an RFC for 1.1 |
| D4 | sync and async per host | A: Python and Java synchronous, TypeScript asynchronous, Python async as an executor facade |
| D5 | multi-statement execution | B: pre-flight check, stop at the first failure with the completed results; `onError: continue` for read-only programs |
| D6 | transactions | A: autocommit only; atomic groups through the in-language `transaction` statement |
| D7 | streaming and paging | A: materialize per statement; `setMaxRows` for scrolls; lazy scroll deferred to 0.2 |
| D8 | score normalization | A, narrowed: canonical similarity always; `nativeScore` an optional driver feature, false by default, Tier 1 only; no [0, 1] scale |
| D9 | prepare policy and Gate 3 | B: `prepare` rejects exactly the editor's errors; VC001, VC002, VC003 are warnings and execution refuses; concealed allowed by policy; Gate 3 restated as G3-1 and G3-2 with VC004 the one intended difference |
| D10 | one source for Capabilities | A with C: ship the fourteen index files byte for byte with SHA-256; value refusals from the generated plan (VC003) |
| D11 | packaging and discovery | B: one distribution per vendor driver, `vecdsl[<vendor>]` extras as aliases; Maven groupId `io.github.evolvec.vecdsl` |
| D12 | connections and secrets in program text | B now: connection statements never executed (SKIPPED), secret literals a VN002 warning; C as an RFC for 1.1 |
| D13 | instrumentation | B: listener API in the core; the OpenTelemetry adapter a separate optional package |
| D14 | codes and exceptions | A: five-character codes in V classes, `detail` always set; Java unchecked; Python DB-API bases, only prefixed connection and timeout names exported |
| D15 | toolchain process in Python and TypeScript | a long-running `vecdsl serve` (JSON-RPC over stdio), one per host process, started on first `prepare`; generation serialized by the toolchain's lock (0.1 limit) |
| D16 | modality per host | Java an embedded library (in-process Xtext); Python and TypeScript an external toolchain plus generated runtime adapters |
| D17 | minimum host versions (question) | Python 3.11, Java 21, TypeScript and Node to be read from the generated projects; filled by D18 |
| D18 | minimum host versions (values) | Python 3.11, Java 21, TypeScript 5.9 with target ES2022, Node 22 |
| D19 | distribution of the toolchain | B: a `vecdsl-toolchain` package per platform (PyPI wheel, npm optional dependency) bundling vecdsl-cli.jar with a jlink runtime, its CDS archive and an AppCDS archive; an installed JDK as the fallback; the native image deferred to a named trigger |
| D20 | toolchain identity, generation failures, the jar | coverage mismatch is `VI000`; a generator failure at `prepare` is a `VI000` warning, not a rejection; the jar is the option `toolchain.jar` or `VECDSL_CLI_JAR` |
| D21 | the IR versions a core accepts (specification 1.1) | a range, not one version: a core for `>=1.0,<2.0` accepts a toolchain that writes any IR in that range and prepares IR 1.0 and 1.1 documents; the exact-version check at the toolchain's first response goes |
| D22 | the Python core at level Execute (the first drivers) | methods from the generated module's `run`, read with `ast`; the driver's installed runtime library, checked byte for byte; a driverless core connection for the TCK; the core enforces a timeout the vendor client cannot |
| D23 | server targets: the Qdrant and pgvector drivers and the TCK | URL forms (local mode included), an unset credential variable means none, honest `cancel` and `timeout`, pgvector's autocommit on wrap, the server reset, random choices compared by kind and size, a computed sparse field in T-SPI-1, server recordings committed |
| D24 | the module cache across toolchain builds | the toolchain's build identity (SHA-256 of its jar) joins the cache key; a cached module that fails the runtime identity check is generated once more |
| D25 | generated builders (the third entry point) | C: types generated from the IR schema, required members from the grammar, a thin ergonomic layer; a builder program is an IR document without `$norm` or spans, which the toolchain checks as text; the builder checks host types only |
| D26 | visibility inside one execution | B: sequential visibility, realized in the generated runtimes; `async` and a read with `consistency eventual` or `bounded`, or `as-of`, the written exceptions; `concurrently` is not one |
| D27 | rows with equal scores | B: order and selection at the limit target-defined (SPEC 6.6, item 6); the TCK compares runs of equal canonical score as multisets, the last by score and count when the recording marks `tieAtCut` |
| D28 | scores that move in the background | A: stated (SPEC 6.6, item 7); the TCK compares a statement the recording marks `scoreVolatile`, by hand with the differing runs as evidence, as a multiset of (key, fields), without scores or order; with `volatileCut` as well (the limit's selection moves) by count, distinct keys and the fields of the recorded keys |
| D29 | the TypeScript and Java cores: what binds later drivers | T1 to T17, T22 to T26 and J1 to J6, J8 to J14, J21 accepted as rules for every later core and driver; vdbc.d.ts amended; a recording is compared as parsed JSON; J7 left to the first Java driver |

## D1. Execution model

**Question.** How does the core turn a validated statement into calls on the vendor's SDK?

**Options.**

- **A. Interpret the IR in the host.** Each vendor driver contains a mapper per host that reads the IR node of a
  statement and calls the vendor runtime (or the SDK) directly. No JVM at run time.
- **B. Generate and load.** The core runs the vecDSL generators on the program for the connection's target and the host
  language, loads the generated module (Python `importlib`, TypeScript dynamic `import`, Java in-process, since the
  generators are Java), and calls the generated method of each statement with the bound parameters. Generated code is
  cached by the SHA-256 of the IR, the target, the host and the generator version.
- **C. Reuse the runtime libraries through host-side mappers.** As A, but the mappers produce only the arguments of the
  existing runtime functions (`rt.vector_search(client, collection=..., field=..., ...)`) and never call the SDK
  directly.

**Evidence.**

1. The mapping from a statement to vendor calls is the work of the Xtend generators, and for SQL targets it includes
   writing the SQL text: the DuckDB method `similar` of the demo sample is one generated SQL statement with a candidate
   CTE, score conversion, the filter and the score bound, and the runtime only runs it (`rt.query`) [GEN-DUCKDB,
   `similar`; RT-DUCKDB, `query`]. For SDK targets the generator resolves the collection's key, key type and consistency
   and passes them to the runtime [GEN-QDRANT, `similar`]. Options A and C therefore re-implement, in each host, logic
   that today exists once per vendor in Xtend. With fourteen vendors and three hosts that is up to 42 mappers.
2. Porting the generators to Python, TypeScript or Go is not planned: the JVM at build time, through the CLI, is the
   standard model. Options A and C are such ports in all but name.
3. The language server already generates the code of one statement for one target on request (`vecdsl/generate`
   [LSPSRV]). Its last recorded verification ran 9282 such requests for 589 statements over 14 targets and 3 languages in
   111 s on one warm JVM, about 12 ms per request, 9282 passed and none answered with an error [LSPSRV].
4. The generators read their selection from system properties, so generations in one JVM run under one lock
   [STMTCODE, class comment]. Concurrent `prepare` calls on a shared generator service are serialized unless that is
   changed.
5. The toolchain jar needs Java 21 or later [CLI, "Runtime"]. `pip install vecdsl` on a clean machine has to run the
   DuckDB tutorial, which a JVM requirement breaks unless the toolchain ships as a native binary or with a runtime. A
   GraalVM native image of vecdsl-cli is a candidate. Whether Xtext, Guice and EMF run under native image without
   extensive reflection configuration is not established.
6. The generated code calls `rt.unsupported(vendor, feature)` for a statement the generator could not map, so a
   generation-time refusal becomes a run-time error of that statement [CODE]. Under B the core sees these refusals in
   the generated program before execution, which D9 and D10 use.

**Decision.** B: generate and load, with a content-addressed cache keyed by the IR hash (SHA-256 of the canonical JSON
of the IR body), the target, the host and the toolchain version, and an ahead-of-time mode in which `vecdsl gen` writes
the module plus a manifest and `prepare` uses it without the toolchain when the hash matches.

**Reason.** The generators are the only place where the mapping from vecDSL to vendor calls exists, and keeping them
the only place is what makes "one IR drives all three hosts" true by construction rather than by test. A and C would
create a second mapping per host that the TCK alone keeps in agreement, which multiplies the maintenance surface MAGMA
addresses. The toolchain dependency this adds is accepted and handled by D2, D15 and D16.

**Consequences.** The code a VDBC driver runs for a statement is the code `vecdsl gen` writes for it, so the TCK checks
the generated calls once per vendor and host. `StatementPlan.compiled` is always present (SPEC 9.3). The cache key
includes the toolchain version, so a toolchain release invalidates every cached module (SPEC 5, item 6). `vecdsl gen`
gains a manifest next to the generated module (IR hash, target, host, toolchain version) for the ahead-of-time mode.
First-call latency on a cache miss is the generation time of the program in the toolchain. Value refusals the
generators emit as `rt.unsupported(...)` become `VC003` findings at `prepare` (SPEC 6.4, step 6).

## D2. Core per host

**Question.** Where are text parsing, linking, validation and capability analysis implemented in each host?

**Options.**

- **A. The Xtext toolchain for text, the IR for drivers.** Text goes through the toolchain (in-process in Java, through
  a long-running toolchain process in Python and TypeScript). Every VDBC core accepts IR and every vendor driver reads
  IR only.
- **B. An ANTLR port per host.** An ANTLR 4 grammar is derived from the Xtext grammar and generated for each host (ANTLR
  4 targets Java, Python 3, TypeScript and Go among its ten targets [ANTLR]). Linking, validation, the `written` test of
  N1 and the coverage check are re-implemented per host.
- **C. IR only.** VDBC accepts only IR documents. Text is converted by tools outside VDBC (`vecdsl ir`).

**Evidence.**

1. Xtext itself generates an ANTLR parser [XTEXT], so B parses with the same algorithm family but not with the same
   linker, scope provider or validator.
2. The validator's judgments are the well-formedness rules of 1.0 [SEM, header], with error codes such as `t.vf.ambiguous`,
   `t.bounds.range`, `t.input.dimension`, `wf.recall.one` [`vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/validation/
   VecDSLValidator.java`], and N1 depends on a node-model test (`ModelUtil.written`) that distinguishes a written
   attribute from an EMF default [SEM, N1]. A port must reproduce both.
3. Gate 3 requires that `prepare()` rejects exactly what the Eclipse editor and the language server reject. Under A the
   rejecting code is the same code. Under B it is equal only as far as the TCK's negative corpus reaches, which today
   holds 7 rejected programs [CONF, `MANIFEST.md`].

**Decision.** A: the Xtext toolchain parses, links and validates text in every host, and the IR is the only input of the
vendor SPI. A native-image
spike decides how the clean-machine check passes, with a bundled JRE in a `vecdsl-toolchain` wheel as the fallback.
The ANTLR port is revisited when the Go driver starts.

**Reason.** Gate 3 holds by construction only when the rejecting code is the same code, and a port would turn a
property of the design into a property of a test corpus of seven programs. The toolchain dependency is already paid by
D1, so A adds none. The Go host, which has no JVM option, is the place where a port earns its cost, and the TCK's
negative corpus can grow until then.

**Consequences.** No host carries a second parser or validator (SPEC 1, non-goal 9). Text preparation needs the
toolchain in every host (SPEC 3.2), which D15 shapes for Python and TypeScript. `prepareIr` with a cached or
ahead-of-time module is the one path that runs without the toolchain (SPEC 6.4, "Preparing IR"): one
validator, three hosts.

## D3. Name resolution and schema context

**Question.** A query refers to its collection and fields by name, and vecDSL resolves these references when the program
is linked [GRAMMAR, rule Create; SEM, section 3, D6]. What may a prepared text refer to?

**Options.**

- **A. Whole programs only.** The text must contain the declarations it refers to, usually the collection's
  `create ... if-not-exists` statement. The application executes only the statements it needs (`execute("similar")`).
- **B. A schema context on the connection.** The connection carries one or more schema programs (text or IR), and a
  prepared text is linked against them as well.
- **C. Introspection.** The driver describes the live collection (`describe`) and synthesizes declarations.

**Evidence.**

1. An unknown field is a linking error today (`linking_unknown_field`, "Couldn't resolve reference to Field 'author'")
   [CONF]. The grammar has no import construct: a script is a name, options, parameters and statements [GRAMMAR, rule
   Script].
2. Every one of the fourteen demo samples declares its collection (line 12 or 13) before its first search (lines 32 to
   37), for example the duckdb sample's `createProducts` before `similar` [CONF, `<vendor>_demo/program.vecDSL`].
3. `describe` is native on 13 vendors and concealed on Vespa (row `Method Describe`) [COV]. What a target stores differs
   from the declaration in documented ways: tenants, namespaces and partitions are hidden fields on Elasticsearch,
   OpenSearch, Redis, Vespa, MongoDB and LanceDB, and aliases are views on DuckDB and MongoDB [SEM, section 6, Partition,
   Tenant, Namespace, Alias]. A declaration synthesized from `describe` can therefore differ from the one that created the
   collection.
4. JDBC and DB-API leave name resolution to the server at execution [JDBC-CONN, JDBC-PS, PEP249].

**Decision.** A: whole programs only in 0.1. A schema or import clause is drafted as an RFC for a later specification
during the Python block, not conditional on the developer or LLM study.

**Reason.** A needs no language change and keeps the editor, the CLI and VDBC on the same input, so Gate 3 compares like
with like. B needs a cross-resource scope in the language implementation that the editor would have to offer too, and C
makes design-time validation depend on the live database. The cost of A, longer programs for agents, is real enough that
the RFC is written now rather than waiting for the study to measure it.

**Consequences.** SPEC 6.3, item 7: a prepared text refers only to its own declarations, an unknown name is `VV001`.
The examples prepare the whole demo sample and execute only `createProducts`, `seed` and `similar`. The RFC draft for
the clause is produced with this decision set and enters the 1.1 register. Introspection stays a tool
(`vecdsl describe --as-program`), never an implicit step of `prepare`.

## D4. Sync and async APIs per host

**Question.** Which execution styles does each host offer in 0.1?

**Options.**

- **A. Each host in its natural style.** Python and Java synchronous, TypeScript asynchronous. Python offers an
  asynchronous facade that runs the synchronous calls in an executor.
- **B. Both styles natively in Python from 0.1.** A second, async runtime per vendor for Python.
- **C. Async first everywhere.** Java with `CompletionStage`, Python with `asyncio` only.

**Evidence.**

1. The Python runtimes are synchronous [RT-DUCKDB, RT-QDRANT]. DuckDB's Python API is the DB-API, which is
   synchronous [DUCKDB-PY]. Qdrant offers `AsyncQdrantClient` with the same methods since client 1.6.1 [QDRANT-PY]. LanceDB
   offers `connect` and `connect_async` [LANCEDB-PY]. So B needs new async runtimes for some vendors and wrappers for
   others.
2. The DuckDB Node API has native Promises [DUCKDB-NODE]. The TypeScript runtimes export `async` functions, while the
   Java runtimes are synchronous and the Qdrant one waits on the SDK's futures [RT-DUCKDB-TS;
   `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/qdrant/typescript/vecdslQdrantRuntime.ts`,
   `qdrant/java/QdrantRuntime.java.template`].
3. LangChain's `VectorStore` runs its synchronous search in an executor for its async methods and calls this "a temporary
   workaround" that subclasses replace [LC-VS].
4. JDBC is a blocking API, and the reactive alternative on the JVM is a separate specification, R2DBC, built on Reactive
   Streams [R2DBC].

**Decision.** A: Python and Java synchronous, TypeScript asynchronous, Python asynchronous as an executor facade
(`vecdsl.aio`). `features().async` reports `native`, `executor` or `none`.

**Reason.** A ships three hosts with one runtime per vendor and host, as the generators produce today, and matches the
style of the reference APIs (JDBC and DB-API blocking, Node asynchronous). B doubles the Python runtime work of the
Python block for a benefit the MCP server does not need, since it can run the facade. The feature flag keeps a later
native asynchronous driver visible to applications.

**Consequences.** SPEC 11 defines `vecdsl.aio` (coroutines over `asyncio.to_thread`, materialized results) and the
`async` feature. The Python stubs gain `aio.pyi`. The TCK checks `features().async` against behavior (T-CAP-4).

## D5. Multi-statement execution and reporting

**Question.** How does `execute()` run a program of several statements, and what does it report on failure?

**Options.**

- **A. Run in order, stop at the first failure.** Results of the completed statements are available on the error.
- **B. As A, with a pre-flight check.** Before the first vendor call, check every statement to be run (bindings,
  refusal findings, driver features) and refuse the whole execution if one fails.
- **C. Continue after failures.** Run every statement and report a result or an error for each.

**Evidence.**

1. JDBC reports several results through `getMoreResults` and leaves it to the vendor whether a batch continues after a
   failed command [JDBC-STMT]. ODBC does not define whether later results stay reachable after an error in a batch
   [ODBC-MORE]. DB-API offers `nextset` [PEP249].
2. vecDSL DDL is not atomic across its steps (RFC-14) [SEM, section 3, Create], and most targets have no multi-statement
   transactions (D6), so a failure in the middle leaves earlier statements applied.
3. The generated module's `run()` executes every statement in document order and lets an exception propagate
   [GEN-DUCKDB, `run`].

**Decision.** B: a pre-flight check before the first vendor call, then stop at the first failure with an
`ExecutionError` that carries the completed results. `onError: continue` (option C) is allowed for read-only programs
only, those whose statements to run all have result kind `ROWS` or `VALUE`. `AwaitIndex` (kind `VALUE`) is read-only:
it observes index state and changes nothing.

**Reason.** B gives the strongest guarantee available without transactions: a statement known in advance to fail never
lets earlier statements run, and the pre-flight information exists because D9 and D10 produce it at `prepare`. C is
useful for scripts of independent reads and harmless there, while for a program with writes it makes the state after a
failure hard to interpret, so it is limited to read-only programs.

**Consequences.** SPEC 6.4, "Execution", items 3 to 5, and `ExecutionResult` entries that may hold an error under
`continue` (SPEC 6.5). The TCK checks that a refused program makes no vendor call (T-EXEC-2), that a failure in
statement k reports k and the results of 0 to k-1 (T-EXEC-3), and that `continue` is refused for a program with a
write (T-EXEC-5). Amended (SPEC.md, "Changes"): `AwaitIndex` counts as read-only for `continue`, because it observes
index state and changes nothing, even where the target makes it wait for an index build. SPEC 6.4, "Execution", item
5 names the kinds and this statement class explicitly, and T-EXEC-5 runs a read-only program with an `AwaitIndex`
under `continue`. Amended (SPEC.md, "Changes", 20 November 2026): the pre-flight check precedes the driver lookup,
because it reads only the `prepare` result and the bound values, which every level has, while the driver is what level
Core lacks; so at level Core `execute` raises `VC005` only for a program that passes the pre-flight check, and
T-BIND-3, T-PREP-4 and T-PREP-5 are Core checks as the TCK had assumed (SPEC 6.4, "Execution", item 3; section 4;
T-LVL-2). The alternative, `VC005` first, would have left the pre-flight check untestable without a driver.
Amended (SPEC.md, "Changes", 21 November 2026): a program that queries a collection or an index also carries the
`create ... if-not-exists` that declares it (D3), and `create` has kind `DONE`, so no such program is read-only; the
first drivers met this, and an `AwaitIndex` under `continue` cannot occur in 0.1. 0.1 keeps the rule
(option (c) of the three set out on 20 November): T-EXEC-5 runs a program of statements that name no declared object,
and running a selection of statements under `continue` (`execute(statements=[...])`) is a 0.2 item (SPEC 14). The
other options were to count the declaring statements out under `continue` (a silent `SKIPPED` the program did not ask
for) and to add the selection now (an API change in three hosts before a second core exists).

## D6. Transactions across vendors

**Question.** Does a connection offer API-level transactions (`begin`, `commit`, `rollback`)?

**Options.**

- **A. Autocommit only.** `commit()` does nothing, `rollback()` raises `VC007`. Atomic groups are written with the
  in-language `transaction` statement where the target supports it.
- **B. Connection transactions where the target has them.** `features().transactions = connection` on the targets
  whose row `Method Transaction` is native. `VC007` elsewhere.
- **C. Emulated transactions.** Compensating writes on targets without transactions.

**Evidence.**

1. `Method Transaction` is native on DuckDB, MongoDB, Oracle, pgvector and Redis and unsupported on the other nine
   vendors [COV]. On Redis it commits with WATCH, MULTI and EXEC without rollback [SEM, section 3, Transaction]. Qdrant
   applies each write on its own [COV, `index/qdrant.json`, `Method Transaction`].
2. DuckDB runs one database transaction per generated method [MAP-DUCKDB, note 8], so a connection-level transaction
   would need a different runtime structure.
3. PEP 249 asks modules without transactions to make `commit` a no-op and to omit `rollback` or raise
   `NotSupportedError` [PEP249]. JDBC has `TRANSACTION_NONE` for connections without transactions [JDBC-CONN].

**Decision.** A: autocommit only. `commit()` is a no-op, `rollback()` raises `VC007`, and atomic groups go through the
in-language `transaction` statement.

**Reason.** A states what the corpus offers: five of fourteen targets have transactions, with semantics that differ
(Redis has no rollback), and the language already records that per target in a coverage row the TCK covers. A second,
API-level mechanism for five vendors would duplicate that with weaker guarantees, and C is not a transaction in any of
the senses the sources use.

**Consequences.** SPEC 6.3, item 8, and `features().transactions` is `none` for every driver of 0.1, with
`connection` reserved. T-CONN-5 checks the no-op and the refusal.

## D7. Result streaming and paging

**Question.** Are rows materialized per statement, streamed, or paged through the language's cursor?

**Options.**

- **A. Materialize per statement.** The runtime returns a list, the `ResultSet` holds it, `fetchSize` is a hint.
- **B. Stream scrolls lazily.** The runtimes yield pages for `scroll`, and the `ResultSet` fills as it is read.
- **C. Page through the language.** VDBC re-executes a statement with `cursor` set to the key of the last row, the
  paging semantics of 1.0.1 (RFC-9) [SEM, section 4, Paging].

**Evidence.**

1. The runtimes return lists [RT-QDRANT, `vector_search`; GEN-DUCKDB, `run-python.txt`]. Searches are bounded by `top`,
   and the shared result-shape module retrieves a window of at most `10 * (limit + offset)` candidates when it shapes
   [SHAPES, section 3]. Only `scroll` without a limit is unbounded.
2. JDBC treats the fetch size as a hint [JDBC-STMT, `setFetchSize`]. DB-API's `fetchmany` uses `arraysize` [PEP249].
3. A cursor with `group-by` or `mmr` is target-defined [SEM, section 4, Paging].

**Decision.** A: materialize per statement in 0.1, with `setMaxRows` for scrolls. Lazy filling for `scroll` is deferred
to 0.2 behind `features().streaming`.

**Reason.** A is what every runtime does today and is enough for every search, because `top` bounds them. The one
unbounded case, a scroll without a limit, gets a cap on the prepared statement. B needs a change in each vendor's
runtime for scroll and is worth doing once, in 0.2, behind a feature flag rather than in the first release.

**Consequences.** SPEC 6.6, item 4, and SPEC 14 (deferred item). `rowCount()` is known once a statement returned. The
TCK checks `features().streaming` false in 0.1 (T-CAP-4).

## D8. Score normalization and the native score

**Question.** Is the canonical similarity of D3 the only score form, and is anything else offered?

**Options.**

- **A. Canonical by default, native on request.** Hits carry the canonical similarity, and the native score next to it
  when the application asks and the driver can.
- **B. A, plus an opt-in bounded relevance in [0, 1].** A per-metric mapping such as LangChain's.
- **C. Bounded relevance by default.**

**Evidence.**

1. D3 is a language decision: every score is a similarity, higher is better, with metric-specific ranges, and
   `score native` is the explicit escape [GRAMMAR, header; SEM, N2].
2. LangChain maps distances to [0, 1] with per-metric functions (`1 - distance` for cosine, `1 - distance / sqrt(2)` for
   Euclidean on normalized embeddings) and warns when a score falls outside [0, 1] [LC-VS]. LlamaIndex returns a list of
   `similarities` without a declared range [LI-VS].
3. The native forms differ by vendor (Elasticsearch has forms such as `(1+c)/2` and `1/(1+d^2)`, and OpenSearch, Redis,
   MongoDB, Vespa, LanceDB and DuckDB have their own) and the runtimes convert them back to D3 [SEM, section 4, ScoreSpec]. A
   runtime that fuses hybrid legs itself has no native fused score (Elasticsearch fuses in the runtime because the rrf
   retriever needs an enterprise license [SEM, section 4, HybridSearch]).
4. The generated code returns one score per hit, canonical unless `score native` is written [GEN-DUCKDB,
   `run-python.txt`].

**Decision.** A, narrowed: the canonical similarity always. `nativeScore` is an optional driver feature, false by
default, wired for Tier 1 drivers only in 0.1. No normalization to [0, 1].

**Reason.** VDBC stays inside the language's semantics: a second scale would give `bounds min 0.2` and a relevance of
0.2 two meanings. Keeping the native value next to the converted one is a runtime change per vendor, so it is a
declared feature rather than an obligation, and it is done where the TCK runs in CI. Frameworks built on VDBC can
apply their own mapping to the canonical score.

**Consequences.** SPEC 6.6, item 2, and SPEC 7.4. The prepare option `nativeScore` raises `VC007` on a driver that
declares false. The TCK checks that `features().nativeScore` is false unless declared and that `Hit.nativeScore` is set
exactly when requested and declared (T-RS-4).

## D9. Prepare policy for unsupported, pending and concealed constructs, and the reading of Gate 3

**Question.** Gate 3 reads "prepare() rejects exactly what the Eclipse editor and the LSP reject". What does `prepare`
do with constructs the target does not support, does not generate yet, or conceals?

**Options.**

- **A. Strict.** `prepare` raises for any unsupported or pending construct in any statement.
- **B. Editor-equal.** `prepare` raises only for errors (syntax, linking, validation, and a targets list that excludes
  the target). Unsupported, pending and value refusals are warnings on the prepared statement. Execution refuses before
  any vendor call when a statement it would run has such a finding. Concealed constructs are allowed and recorded in
  the provenance, with a policy option to warn or deny.
- **C. Per statement.** As B, but statements with findings are dropped from the program and the rest is prepared.

**Evidence.**

1. The editor, `vecdsl check` and the language server report unsupported constructs as warnings with code
   `vecdsl.coverage.unsupported`, and only for the vendors of the script's `targets` list [COVCHK; CLI, `check`;
   LSPSRV]. They report errors only for syntax, linking and validation.
2. A row whose generation is pending is shown by `vecdsl explain` as "supported by <vendor>, not generated yet" [CLI,
   `explain`]. Pending rows per vendor: Vespa 69, Redis 60, Milvus 58, Weaviate 49, LanceDB 23, Oracle 20, Qdrant 14,
   OpenSearch 13, pgvector 12, Elasticsearch 11, MongoDB 8, DuckDB 1, Chroma 0, Pinecone 0 [COV].
3. Concealed means "the runtime composes documented calls with the exact vecDSL semantics" [SEM, section 1]. Concealed
   rows per vendor range from 78 (Weaviate) to 148 (Vespa). Some concealed rows add calls: Milvus checks existence before
   an insert [SEM, section 3, Insert]. Whether another client can interleave between the check and the write is not
   recorded in the row.
4. Value refusals: the generators contain 3,384 `Unsupported.of(` call sites, against 69 (Milvus) to 224 (Chroma)
   unsupported rows per vendor, and they turn a refusal into a run-time `rt.unsupported(...)` in the statement's method
   [CODE]. Some refusals depend on values, not presence (fuzziness `AUTO` on Redis while the row is native [SEM, section
   4, KeywordSearch], and the shared module's refusals such as a cursor with group-by [SHAPES, section 2]). How many of the
   call sites are value-dependent has not been measured.

**Decision.** B: `prepare` rejects exactly the editor's errors, for a program loaded in a resource set of its own.
`VC001`, `VC002` and `VC003` are warnings, and execution refuses before any vendor call. Concealed constructs are allowed by default, with the policy `concealed: allow | warn |
deny`. Gate 3 is restated as the TCK checks G3-1 and G3-2, and `VC004` (the program's `targets` list excludes the
connection's target) is named as the one intended difference between `prepare` and the editor.

**Reason.** The editor accepts a program with unsupported constructs and warns, so a `prepare` that rejected them would
reject more than the editor and Gate 3 would have to be reworded. B keeps the gate literal and checkable: the error
sets are equal, and the presence-level warning sets are equal for `targets [t]`. `VC004` has no editor counterpart
because the editor checks a program without a connection, so it is named rather than hidden.

**Consequences.** SPEC 6.4, "Rejection", and the TCK checks G3-1 (errors equal, `VC004` excepted), G3-2 (`VC001`
warnings equal the editor's for `targets [t]`), T-PREP-4 (pending) and T-PREP-5 (policy). Amended (SPEC.md,
"Changes"): the sentence "prepare rejects exactly what the editor rejects" holds for a program loaded in a resource set
of its own; an editor workspace that indexes several files may resolve references across them. This is the definition
of the comparison, not a claim about the editor: `vecdsl check` and `prepare` load each program alone, and G3-1 is
defined against `vecdsl check`. `VC002` and `VC003` are
VDBC-only warnings the editor does not show, and are reported apart in the TCK.

## D10. One source for Capabilities

**Question.** How do `Capabilities` answers stay identical to the editor's, in three hosts?

**Options.**

- **A. Ship the index file.** Each host's core ships the fourteen `index/<vendor>.json` files byte for byte, reports their
  SHA-256, and answers from them. CI compares the shipped files with the toolchain's.
- **B. Ask the toolchain.** `Capabilities` calls `vecdsl coverage --json` and `vecdsl explain --json` [CLI].
- **C. Move value refusals into the plan.** Whatever the source of row answers, value-dependent refusals come from the
  plan (D1 B gives them, because the generated code contains them), or an RFC adds a `conditions` field to the index.

**Evidence.**

1. Every index records its source COVERAGE.md and the file's SHA-256 [COV]. The editor reads the index as class resources
   of the runtime bundle, and the CLI uses the same index [CLI, introduction].
2. The Capability Matrix site is already checked against `vecdsl coverage` for every count (`check_agreement.py`).
3. The presence-level rows do not capture value refusals (D9, evidence 4).

**Decision.** A with C: each core ships the fourteen index files byte for byte and reports their SHA-256 in every
answer, provenance entry and `VC` diagnostic. Value refusals come from the generated plan as `VC003` findings.

**Reason.** Shipping the files makes `Capabilities` work offline and at level VDBC Core, and makes the identity of
every answer checkable by hash against `vecdsl coverage`. Asking the toolchain would add a round trip to every
metadata call for no gain in fidelity. The plan is the only place where value refusals exist, so C closes the gap that
rows cannot.

**Consequences.** SPEC 7.2, item 4, and SPEC 6.4, step 6: the core detects `rt.unsupported(...)` calls in a
statement's generated method. T-CAP-1 compares `status()` for all 456 rows of every vendor with `vecdsl coverage
--json`. T-PREP-6 checks that every value refusal of the generators is detected at `prepare`. CI compares the shipped
index files with the runtime bundle's by hash.

## D11. Packaging, vendor extras and discovery

**Question.** How are the core and the vendor drivers distributed and found?

**Options.**

- **A. One package per host with extras.** `pip install vecdsl[duckdb]` brings the DuckDB driver code inside `vecdsl`
  and the DuckDB SDK as an extra dependency.
- **B. One distribution per vendor driver, extras as aliases.** `vecdsl-driver-duckdb` (PyPI), `@vecdsl/driver-duckdb`
  (npm), `vecdsl-driver-duckdb` (Maven), each depending on the core and on the vendor SDK. `vecdsl[duckdb]` is an extra of
  the core that depends on `vecdsl-driver-duckdb`.
- **C. One package with every driver and every SDK.**

**Evidence.**

1. The planned packages are `vecdsl` (PyPI), `@vecdsl/driver` (npm), `org.ftn.vecdsl:vecdsl-driver`
   (Maven Central) and the vendor drivers `vecdsl-driver-<vendor>`, with extras per vendor.
   B satisfies both.
2. An extra is "an optional part of a distribution" whose dependencies are installed only when requested [PY-EXTRAS].
   Entry points let an installed distribution advertise components that other code discovers [PY-EP]. JDBC discovers
   drivers through the service-provider mechanism [JDBC-PKG].
3. The generated code pins one SDK range per vendor and host (for example `duckdb>=2.0.0,<2.1`) [GEN-DUCKDB]. Separate
   distributions let a vendor driver release when its SDK moves, without a core release, which matches the MAGMA
   Category A rule that template and runtime changes never move the language version [VERS, "MAGMA categories"].
4. Maven Central requires the publisher to prove control of the domain that the groupId reverses [CENTRAL-NS]. The
   groupId `org.ftn.vecdsl` reverses `ftn.org`. The `io.github.<account>` namespace is verified through the hosting
   account.

**Decision.** B: one distribution per vendor driver, `vecdsl[<vendor>]` extras as aliases, discovery by entry points
(Python), `ServiceLoader` (Java) and explicit registration (TypeScript). The Maven groupId of every
Java package is `io.github.evolvec.vecdsl`, the artifactId `vecdsl-driver` unchanged.

**Reason.** B gives each vendor driver its own version and release cadence, which the conformance levels need: a vendor
can move from Tier 2 to Tier 1 without a core release. A couples every SDK bump to a core release, and C installs
fourteen SDKs for one target and contradicts the zero-install DuckDB and LanceDB tutorials. The `io.github` namespace
is the one the project can verify through its GitHub organization.

**Consequences.** SPEC 6.1, items 1 and 2, and the package names in SPEC 11 and 13. The Java package of the API stays
`org.ftn.vecdsl.vdbc`, because the decision changes the Maven coordinates and not the package. The Java sketches cite
`io.github.evolvec.vecdsl:vecdsl-driver` in their headers. T-REG-3 checks discovery per host.

The Python project and license metadata of every distribution: D19, "Consequences", amended 24 November 2026.

## D12. Program-level connections and secrets in program text

**Question.** What does VDBC do with `create connection ...` statements and with string literals in secret-bearing
attributes?

**Options.**

- **A. Execute connection statements.** A program may open its own connection, overriding the VDBC connection.
- **B. Never execute them, warn on secret literals.** Connection statements are validated and reported as `SKIPPED`. A
  string literal in `apiKey`, `password` or `token` is a `VN002` warning. Credentials always come from the vendor client
  or the environment.
- **C. A language rule.** An RFC adds a validator warning for secret literals, so every tool reports them.

**Evidence.**

1. The IR models `apiKey`, `password` and `token` of a Connection as literals, so a program may write a secret as a
   string [IRS, `Connection`]. Secrets are written as strings or environment references only [SEM, section 5, Literals].
2. The generated code does not execute the program's connection statement: `connect_local` returns `None`, and the
   client is built from environment variables (`VECDSL_DUCKDB_PATH`, `VECDSL_QDRANT_API_KEY`) [GEN-DUCKDB, GEN-QDRANT]. On
   Qdrant, API keys written in the script are unsupported [COV, `index/qdrant.json`, `Concept Connection`].
3. A new validator rule that rejects programs the previous version accepted is a major change, while a rule that rejects
   nothing is allowed in a minor version [VERS, "Patch, minor, major"]. A warning rejects nothing.

**Decision.** B now: connection statements are never executed (`SKIPPED`), and a secret literal is a `VN002` warning.
C as an RFC for a later specification: a validator warning, a minor version change.

**Reason.** One connection has one target, and a program that could open its own connection would break that rule and
let program text carry credentials. B matches what the generated code does and adds no error, so Gate 3 is intact. The
validator warning belongs in the language so that the editor shows it too, and as a warning it fits a minor release.

**Consequences.** SPEC 6.3, item 10, and SPEC 10, item 1. T-SEC-1 checks the warning and the absence of a finding for
an environment reference. The RFC draft for the validator warning is produced with this decision set.

## D13. Instrumentation

**Question.** How does VDBC support the developer study without affecting other users?

**Options.**

- **A. A listener API only.** The core emits events, the study supplies a recorder.
- **B. A listener API plus an OpenTelemetry adapter.**
- **C. OpenTelemetry only.**

**Evidence.**

1. OpenTelemetry's database client span conventions are stable and define attributes such as `db.system.name` and
   `db.query.text`, with parameterized query text recommended and parameter values opt-in [OTEL-DB].
2. The study needs task timing and error capture from day one, and its records must exclude
   data the participants did not consent to.
3. JDBC and DB-API define no instrumentation hooks [JDBC-PKG, PEP249].

**Decision.** B: the listener API is in the core, and the OpenTelemetry adapter is a separate, optional distribution
(`vecdsl-otel` on PyPI, `@vecdsl/otel` on npm, `io.github.evolvec.vecdsl:vecdsl-otel` on Maven Central), never a core
dependency.

**Reason.** The study needs a recorder it controls, with the consent rules of SPEC 13, and that is the listener API.
Operators who already run OpenTelemetry get standard spans through the adapter, while users who do not never carry the
dependency. C would force the dependency on every user of the core.

**Consequences.** SPEC 13, with the two new events `toolchain.start` and `toolchain.exit`. T-INS-1 and T-INS-2 as
before, and T-INS-3: the core distribution has no OpenTelemetry dependency.

Amended 24 November 2026 (built): the recorder's format and fields are SPEC 13,
item 5, checked by T-INS-4 and T-INS-5.

## D14. Code format and exception style

**Question.** What do VDBC error codes look like, and how are exceptions shaped per host?

**Options.**

- **A. SQLSTATE-shaped codes in V classes.** Five characters (`VC001`), a class per category, in the implementation-defined
  class range. Java exceptions unchecked. Python exceptions derive from the DB-API classes.
- **B. Symbolic codes.** Dotted strings (`vdbc.capability.unsupported`), like the validator's codes (`t.vf.ambiguous`).
- **C. No VDBC codes.** Only the detail codes of the components (validator, linker, coverage, vendor).

**Evidence.**

1. JDBC carries an SQLState that follows X/Open or SQL:2003 conventions and maps common classes to exception subclasses
   [JDBC-EX, JDBC-PKG]. ODBC returns SQLSTATEs of a two-character class and a three-character subclass [ODBC-STATE].
   Classes beginning with 5 to 9 or I to Z are implementation-defined [SQLSTATE-PG, SQLSTATE-DB2].
2. The toolchain's codes are dotted strings (`t.vf.ambiguous`, `wf.recall.one`, `vecdsl.coverage.unsupported`) [CONF;
   COVCHK].
3. JDBC's `SQLException` derives from `java.lang.Exception` and is therefore a checked exception [JDBC-FNS, class
   hierarchy]. The vecDSL runtimes raise unchecked errors: Python `UnsupportedFeature` is a `NotImplementedError`
   [RT-DUCKDB], and the Java runtime's `UnsupportedFeature` extends `UnsupportedOperationException` [RT-DUCKDB-JAVA].
4. `ConnectionError` and `TimeoutError` are Python built-in exception classes [PY-EXC].

**Decision.** A: five-character codes in V classes, `detail` always set. Java `VdbcException extends RuntimeException`.
Python exceptions derive from the DB-API names, and only the prefixed names `VdbcConnectionError` and
`VdbcTimeoutError` are exported, with no `ConnectionError` or `TimeoutError` aliases.

**Reason.** A short, class-structured code maps onto JDBC and ODBC habits and onto the `transient` distinction, and the
always-set `detail` keeps the component's own code in every diagnostic. VDBC codes are not SQLSTATEs of a SQL
database, so the Java exception is not an `SQLException`, and unchecked matches the runtimes. Exporting a module
attribute named `ConnectionError` would shadow the Python built-in for code that imports the module's names.

**Consequences.** SPEC 8.2, 8.3 and 11. The Python stubs lose the two aliases. T-ERR-2 checks that every raised code is
in the table with its `transient` flag.

## D15. The toolchain process in Python and TypeScript

**Question.** How does a Python or TypeScript core reach the toolchain for parsing, validation, IR and generation (D1,
D2)?

**Options.**

- **A. One `vecdsl` command per prepare.** The core runs `vecdsl check`, `vecdsl ir` and `vecdsl gen` as subprocesses
  for every prepare.
- **B. A long-running toolchain process.** The core starts `vecdsl serve`, a JSON-RPC server over standard input and
  output, once per host process and sends one request per prepare.
- **C. A toolchain service on the network.** A shared server that several host processes call.

**Evidence.**

1. The language server already serves generation requests from one warm JVM at about 12 ms per request (D1, evidence
   3), while option A starts a JVM and builds the toolchain's injector anew for every prepare (the cost of one
   invocation was not measured for this decision).
2. The language server speaks JSON-RPC over standard input and output with `Content-Length` headers [LSPSRV, "Command
   line"], so the transport exists in the toolchain already.
3. The generators run under one lock per JVM [STMTCODE, class comment].
4. A network service would add a deployment and a trust boundary that the security rules of SPEC 10 do not cover.

**Decision.** B: a long-running `vecdsl serve` (JSON-RPC over stdio) in vecdsl-cli, one process per host process,
started on the first `prepare`. The generation lock of the toolchain serializes requests, which is documented as a
limit of 0.1.

**Reason.** One warm process per host process gives the latency of the language server's preview without a JVM start
per prepare, and stdio keeps the toolchain inside the host process's trust boundary. The lock is already in the
toolchain and is cheaper to document than to remove in 0.1.

**Consequences.** SPEC 3.2, item 2, the core options `toolchain.command` and `toolchain.startTimeoutMs` (SPEC 6.1,
item 6), the `toolchain.start` and `toolchain.exit` events (SPEC 13), and `VI000` for a toolchain that is missing,
fails to start, has the wrong version or exits during a request. The TCK checks that `prepare` starts one toolchain
process, reuses it across connections, and survives its restart (T-TC-1 to T-TC-3). vecdsl-cli gains the `serve`
command and the manifest of D1.

## D16. Modality per host

**Question.** How is the realization of VDBC in each host described, and how is it packaged?

**Options.**

- **A. One modality everywhere.** Every host embeds the toolchain (impossible outside the JVM without a port, D2).
- **B. Two modalities.** Java is an embedded library (in-process Xtext), and Python and TypeScript are an external
  toolchain plus generated runtime adapters.
- **C. External toolchain everywhere.** Java also talks to a toolchain process.

**Evidence.**

1. The Java generated code and the toolchain share one JVM and one class path, and the Xtext runtime is the Java core
   itself.
2. Python and TypeScript cannot load the Xtext runtime (D2) and reach it through the toolchain process (D15).
3. The generated runtime libraries per host and vendor (`vecdsl_duckdb_runtime.py`, `vecdslDuckdbRuntime.ts`,
   `DuckdbRuntime.java`) are the adapters the generated module calls [RT-DUCKDB, RT-DUCKDB-TS, RT-DUCKDB-JAVA].

**Decision.** B: Java is an embedded library, Python and TypeScript are an external toolchain plus generated runtime
adapters, under one API and one SPI.

**Reason.** This is the architecture D1, D2 and D15 produce, named so that the packaging can
follow it. C would make Java pay a process boundary it does not need, and A is not available.

**Consequences.** SPEC 3.3, the host renderings row "toolchain" (SPEC 11) and the new row of SPEC 12 where the
analogy to JDBC breaks. 

## D17. Minimum host versions (the question)

**Question.** Which host versions does VDBC 0.1 require?

**Options.** The minimum of what the toolchain and the generated runtimes need, or a higher floor chosen for the API
itself (for example Python 3.12 for newer typing features).

**Evidence.** Collected for D18: the toolchain needs Java 21 [CLI, "Runtime"]. The generators pin, per vendor,
`python.min` (3.11 for DuckDB, 3.10 for twelve vendors, 3.9 for one), `java.release` (17 for twelve vendors, 21 for
two), `typescript.version` 5.9.3 and `types.node.version` 22.20.5 for all fourteen, `node.min` 18, 20 or 22
[GENPROPS]. The generated TypeScript projects use `target: ES2022` [GEN-TSCONFIG] and `engines.node` `>=<node.min>`
[GEN-PKG].

**Decision.** Python 3.11 and Java 21 were decided here, and the TypeScript and Node values were left to be read from
the generated projects. D18 fills them. D17 is kept as the record of the question and its evidence.

**Consequences.** See D18.

## D18. Minimum host versions (the values)

**Decision.** Python 3.11, Java 21, TypeScript 5.9 with compilation target ES2022, Node 22.

**Reason.** Each value is the strictest requirement among the toolchain and the fourteen generated runtimes, so a host
that runs VDBC can run every generated module: Java 21 is the toolchain's floor and above every generator's
`java.release`, Python 3.11 is DuckDB's floor, TypeScript 5.9 and ES2022 are what every generated project pins, and
Node 22 is the strictest `node.min` and the major version `@types/node` 22.20.5 describes. Choosing a higher floor for
the API alone would exclude hosts for no gain.

**Consequences.** SPEC 5, item 7, SPEC 6.3, item 11 (the core refuses to load below the minimum, `versions().host`
reports the host), and the first row of SPEC 11. `mypy --strict` runs with `--python-version 3.11`, `tsc` with target
ES2022, `javac` with release 21 (T-API-1). The TCK checks that the core refuses to load below the minimum (T-HOST-1).

## D19. Distribution of the toolchain (the clean-machine check)

**Question.** How does a Python or TypeScript host that has no JDK obtain the toolchain process of D15, so that
`pip install vecdsl[duckdb]` on a clean machine runs the DuckDB tutorial (the clean-machine check, D2, evidence 5)?

**Options.**

- **A. Require an installed JDK 21.** Document the requirement; the core finds `java` through `JAVA_HOME` or the PATH.
- **B. A bundled runtime.** A `vecdsl-toolchain` distribution per platform that carries `vecdsl-cli.jar` with a jlink
  runtime image of the modules the jar needs, the image's CDS archive and an AppCDS archive of vecdsl-cli; the core
  starts the bundled `java`.
- **C. A native executable.** A GraalVM native image of vecdsl-cli per platform, no JVM at run time.
- **D. Download a runtime at first use.** The core fetches a JRE on the first `prepare`.

**Evidence.** From the native-image spike of 19 to 20 November 2026 [SPIKE]: one JVM per command, three repetitions,
median per program over the 28 samples, 2 vCPU.

1. A cold `check` or `gen` costs about 1.7 s on the jar and the installed JDK 21 (`version`, which loads no Xtext,
   87 ms), and 34 ms per program once the toolchain is warm (28 checks in one JVM: 2.6 s). The cost is the JVM start
   and the Xtext, EMF and Guice initialization, paid once per host process under D15.
2. A jlink image of the six modules the jar needs (`jdeps --print-module-deps`: java.base, java.desktop,
   java.management, java.naming, java.sql, jdk.unsupported) is 57.5 MB (36.3 MB compressed) and starts slower than the
   full JDK without a CDS archive (`version` 149 ms); with its CDS archive (84.5 MB, 43.5 MB compressed) it is at the
   jar's speed (`check` 1622 ms against 1687); an AppCDS archive of vecdsl-cli trained on `check` of the 28 samples
   (21.5 MB more) cuts a cold `check` by 27 % (1228 ms) and a cold `gen` likewise (1313 ms against 1748).
3. The native image was not built: GraalVM could not be downloaded where the spike ran. Its build needs GraalVM with
   native-image per platform (MSVC build tools on Windows), about 8 GB of memory, reflection and resource configuration
   from the tracing agent over a sweep of every command, and Guice's run-time bytecode generation off; the acceptance
   (every output byte-identical to the jar's over the sweep) is written but unrun. Its gain under D15 is bounded by one
   start of 1.2 to 1.7 s per host process.
4. A wheel per platform (win_amd64, manylinux x86_64 and aarch64, macOS arm64 and x86_64) of about 44 MB compressed plus
   the 17.6 MB jar and the AppCDS archive stays under PyPI's default file limit; npm distributes per-platform binaries as
   optional dependencies selected by `os` and `cpu` (the pattern of esbuild and swc).
5. D18 fixes Java 21 as the toolchain's floor; a bundled runtime pins the exact JVM, so the CDS and AppCDS archives,
   which are valid only for the JVM that produced them, always match.

**Decision.** B: a `vecdsl-toolchain` distribution per platform. On PyPI, a wheel tagged for the platform that carries
`vecdsl-cli.jar`, the jlink runtime image with its CDS archive, and an AppCDS archive produced at build time by running
the 28 samples through `check` and `gen` with `-XX:ArchiveClassesAtExit`; the build fails when the archive does not
load with `-Xshare:on`. The `vecdsl` core depends on it and sets the default of the core option `toolchain.command`
(SPEC 6.1, item 6) to the bundled `java` with `-XX:SharedArchiveFile=<archive> -jar vecdsl-cli.jar serve`. On npm,
`@vecdsl/toolchain-<os>-<cpu>` packages with the same content as optional dependencies of `@vecdsl/driver`. Java needs
none of this (the toolchain is in-process, D16). The fallback, when no package exists for the platform (an sdist
install, an unsupported platform), is A: the core looks for a Java 21 or later through `JAVA_HOME`, then the PATH, and
otherwise raises `VI000` with a message that names the `vecdsl-toolchain` package. C is deferred, not rejected: the
spike's build scripts and workflow stay ready, and a native image is built and measured when a one-shot path becomes a
deliverable (a CLI call per request, an MCP server or serverless function started per request) or when the first
`prepare` of a host process is shown to matter to users; its acceptance is the byte-identical sweep against the jar. D
is rejected.

**Reason.** B passes the clean-machine check now, with measured numbers, at the jar's speed or 27 % better on the one
cold start a host process pays, and it needs no part of the toolchain to run outside a JVM, which keeps vecdsl-cli,
vecdsl-lsp and the Eclipse editor on one build. C promises less than its cost: under D15 it saves at most one start of
about 1.5 s per host process, it is unmeasured on Xtext, EMF and Guice, and it adds a second build of the same classes
whose outputs must be proven identical. A fails the clean-machine check by definition, and D downloads at run time from
a trust boundary the security rules of SPEC 10 do not cover and does not work offline.

**Consequences.** SPEC 3.2, item 3, is unchanged: the form of the toolchain stays outside the specification, and the
toolchain command stays the core option that this decision gives a default to. The Python core (D15) gains the
resolution order bundled runtime, `JAVA_HOME`, PATH, `VI000`; `versions()` reports the toolchain's version from
`initialize` (PROTOCOL.md), not from the package. The clean-machine check stays a release check, run on a machine
without a JDK, not a TCK check (the TCK runs where the toolchain is). T-TC-1 to T-TC-3 are
unchanged. The wheel's platform set is a release matter; the first release ships win_amd64, manylinux_2_28 x86_64 and
macOS arm64, the platforms the project builds on, and the others follow.

Amended 24 November 2026: the Python project of the bundled runtime is `vdbc-python/toolchain/`
(distribution `vecdsl-toolchain`, package `vecdsl_toolchain`, `serve_command()`), platform wheels only. License
metadata of every distribution is an SPDX expression (PEP 639). The core declares its dependency on
`vecdsl-toolchain`, with markers for the first-release platforms, in the commit of the first release, not before.

## D20. Toolchain identity, generation failures and the jar (the first core)

Taken on 20 November 2026 after the Python core at level Core, which met three cases the specification did
not settle.

**Question.** (a) Which code refuses a toolchain whose coverage index files differ from the core's? (b) What does
`prepare` do with a program the toolchain accepts but one of its generators cannot generate? (c) How does a core name
the vecdsl-cli jar it runs with a found `java`?

**Options.**

- (a) A new `VV003`, or `VI000` with a detail.
- (b) Reject at `prepare` (`PrepareError`), or accept with a warning finding and refuse at `execute`.
- (c) A `jar` field of the host API's `ToolchainOptions`, or a core option key with an environment variable.

**Decision.** (a) `VI000`, detail `vecdsl.toolchain.coverage`. (b) `prepare` succeeds with a `VI000` warning, detail
`vecdsl.toolchain.generation`; the report is not runnable and `execute` raises `VI000` after the pre-flight check.
(c) The core option `toolchain.jar`, or the environment variable `VECDSL_CLI_JAR`; no field in the API.

**Reason.** (a) The `VV` class describes the program (validator, linking, IR version); a coverage index that differs
says that the installed toolchain and core do not belong together, which SPEC 5, item 6, already calls a toolchain of
the wrong version (`VI000`). A `VV` code would send an installation fault down the application's program-error path.
(b) Rejection equality (SPEC 6.4, D9) says `prepare` rejects exactly what `vecdsl check` rejects, and the programs in
question are valid: five conformance programs make the Weaviate generator fail ("no Python form for Sparse[...]").
Rejecting them broke G3-2, T-PROV and T-CAP-2 in the first run. A warning shows the fault at preparation, nothing
fails silently, and the finding disappears when the generator is fixed, with no API change. (c) The jar is a
deployment detail of this release; D19's bundled runtime makes it unnecessary. A field would be part of the API of
three hosts for good, and stubtest rejects it against `vdbc.pyi` today.

**Consequences.** SPEC 3.2, item 6 (the `toolchain.jar` row; the default of `toolchain.command` is D19's order, not a
`vecdsl` launcher on the PATH), SPEC 5, item 6, and SPEC 6.4, "Generation failures". The detached `vecdsl.prepare`
names the jar through the environment only. T-PREP-2, T-PROV, T-CAP-2 and G3-2 keep the five programs as accepted.
The Weaviate `Sparse[...]` failure is a generator defect, pinned in CI by `GEN_ALL_KNOWN_FAILURES`
(ci/expected.env); fixing it turns `ci/samples.sh` red until the pairs are removed there.

## D21. The IR versions a core accepts (specification 1.1)

Taken on 21 November 2026 with the release of specification 1.1 (`duckdb` as a vendor id).

**Question.** specification 1.1 moves the IR to 1.1 with the language (spec/VERSIONING.md). The Python core
accepts IR documents in its range `>=1.0,<2.0` at `prepareIr` (`VV002` otherwise, T-VER-1), but at the toolchain's
first response it requires the toolchain to write exactly IR 1.0, so it refuses the 1.1 toolchain with `VI000`. Which
check is right?

**Options.**

- **A. Keep the exact version.** The core names the one IR version it reads and is released again for each minor
  vecDSL release.
- **B. The range.** The core accepts a toolchain whose language version lies in its range and that writes an IR version
  in its range; `prepareIr` keeps the range check of section 5, item 2.

**Decision.** B. The exact-version check at the toolchain's first response goes. A core for `>=1.0,<2.0` accepts the
toolchain of specification 1.1 (language 1.1, `ir.writes` `["1.1"]`, `ir.reads` `["1.0", "1.1"]`), prepares IR 1.0 and
IR 1.1 documents, and refuses with `VI000` a toolchain whose language or every written IR version lies outside the
range.

**Reason.** VERSIONING.md defines a minor release as additive: every program of the previous version keeps its meaning
and every previous IR still validates and reads. A core that reads IR 1.0 can therefore read IR 1.1 documents of
programs that do not name `duckdb`, and a 1.1 document that names it is still a well-formed document for a core that
treats vendor ids as data (the core takes its targets from the coverage index, which already had fourteen). Option A
would make every minor language release break every installed core, contradicting section 5, item 5, and the cache key
(section 3.1) already separates modules of different toolchain versions. The toolchain reads IR 1.0 documents too
(`IrReader`, `IrWriter.READS`), so `prepareIr` of a 1.0 document works end to end.

**Consequences.** SPEC 5, items 2 and 6. The Python core: the check at `initialize` takes the range; `versions().ir`
keeps reporting the IR version the core was written for. T-VER-1 keeps its cases; an in-range case with an IR 1.1
document is proposed for the TCK. The TypeScript and Java cores follow the same rule.

## D22. The Python core at level Execute (the first drivers)

Taken on 20 November 2026 with the DuckDB and LanceDB drivers, confirmed on 21 November 2026.

**Question.** (a) How does the core find each statement's generated method? (b) Which runtime library does a loaded
program import? (c) How does the TCK reach level Core when a driver is installed? (d) Who enforces a timeout the vendor
client cannot?

**Options.**

- (a) A naming rule in the core (statement label to method name), or the generated module's own `run` function.
- (b) The runtime library generated next to the program, or the driver's installed copy.
- (c) Uninstall the drivers for a Core run, or a driverless connection the TCK can ask for.
- (d) Every driver, or the core when the driver declares it cannot.

**Decision.** (a) From the generated module's own `run` function, read with `ast` and never executed: its result
dictionary lists one call per statement in document order, its `names` dictionary maps parameters to argument names,
`program = <Class>(client)` names the class. (b) The driver's installed copy; the core compares it byte for byte with
the generated copy before importing the program, and a difference is a `VI000` warning at `prepare` (detail
`vecdsl.core.runtime`). (c) A private `vdbc._core_connection(target)`: the TCK's `"core"` connection is driverless
whether a driver is installed or not. (d) The core: with `features().timeout` "core", it stops waiting at the deadline,
raises `VT000`, and lets the call end in the background before the connection runs anything else.

**Reason.** (a) The generated code is the only mapping (D1); a second naming rule in the core would duplicate the
generator's. (b) One copy per process (a module name is global), and SPEC 9.1 requires the driver's library to be the
toolchain's. (c) The TCK must keep testing level Core on machines that have drivers. (d) The synchronous LanceDB API has
no interrupt.

**Consequences.** SPEC 9.1 (the runtime identity check, `isValid`, the session's runtime client and settings, the SPI
helpers) and 9.3 (`compiled`); `vdbc/api/python/vecdsl/spi.pyi`. The generated runtime library is shipped by each driver
byte for byte (`vdbc-python/drivers/tools/sync_runtime.py`), so a generator change to a runtime library is a driver
release. The TypeScript and Java cores follow (a), (b) and (d) in their own module systems.

## D23. Server targets: the Qdrant and pgvector drivers and the TCK

Proposed on 21 November 2026 with the Qdrant and pgvector drivers, accepted as written on
21 November 2026.

**Question.** The first two drivers of server databases raise questions the embedded DuckDB and LanceDB drivers did not:
how a URL names a server and the in-process stand-ins, where a credential comes from, which `features()` a
driver may claim when its vendor cannot stop a request, what a driver changes on a wrapped connection, how the TCK keeps
cases independent on a shared server, and how results that the vendor chooses at random are recorded.

**Options.** For each question the drivers' first form (below) or the alternatives S named: a `VN000` at connect for an
unset credential variable; one server per TCK case; seeding the random choice.

**Decision.**

1. **URL forms.** SPEC 6.1, item 4: DuckDB `:memory:` or a file path; LanceDB a folder or an object-store URI;
   Qdrant `http://<host>:<port>` or `https://...`, `:memory:` and `local:<folder>` (qdrant-client's local mode);
   pgvector `postgresql://<user>@<host>:<port>/<database>[?<libpq options>]`.
2. **Credentials.** A server's credential is named by an option (`apiKeyEnv`, `passwordEnv`) and read through the
   connection's environment resolver; an unset variable means no credential, as in the generated programs.
3. **Honest features.** Qdrant: `cancel` false, `timeout` "core" (qdrant-client's per-request HTTP timeout is the
   connection option `timeoutSeconds`; a request without a connection within it is `VT001`, a request that timed out on
   its connection `VT000`, 22 November 2026). pgvector: `cancel` true and `timeout` "vendor" through PostgreSQL's cancel
   request; the runtime rolls a cancelled statement's transaction back. A cancelled statement is `VT002` on both drivers
   that can cancel (SPEC 6.4, "Execution", item 6).
4. **pgvector wrap.** A wrapped `psycopg.Connection` is switched to autocommit; one inside a transaction is
   refused (`VN000`); `features().sessionSettings` lists `autocommit` and `extension vector` (SPEC 6.3, item 3).
5. **The server reset.** The adapter takes an inventory of the server before each Execute case and drops what is
   new after it (Qdrant: collections and aliases; PostgreSQL: databases, and in each the tables, views, text search
   configurations and schemas); objects present before the case are not touched. Recorded results of a server target
   connect to `{connection}`, so one file runs against any server of the target, and record the engine that produced
   them (`recorded.engine`).
6. **Random choices.** A statement that chooses records at random (`sample` without `method first`,
   `distance-matrix`) is recorded and compared by kind and size only, on the server targets and on LanceDB, whose
   runtime samples at random (22 November 2026, when `lancedb_full` began to run through VDBC); the DuckDB recordings
   keep their rows.
7. **T-SPI-1 on Qdrant.** A sparse field Qdrant computes from a text index (BM25, `titleSparse` of `qdrant_demo`)
   is a vector field of the plan that the runtime's stored vectors lack; the check accepts that and nothing else.
8. **T-EXEC-5 on Qdrant.** The read-only program of a target that refuses `list databases` (Qdrant, `VC003`) lists
   aliases instead (`tck_readonly_aliases`).
9. **Core tests without a driver.** The core's tests that need a vendor without a driver use one for which none is
   planned (Vespa since 22 November 2026, when the Milvus driver arrived; Milvus before), or the driverless
   `_core_connection`.
10. **Recordings.** Recordings from the stand-ins (qdrant-client's local mode, an embedded PostgreSQL)
    are a reference only; the committed files are those recorded against the servers of the generated docker-compose
    files (`recorded.engine` `server`).

**Local mode is not the server.** qdrant-client's local mode is an engine of its own. The Qdrant driver accepts it
(`:memory:`, `local:<folder>`) and does not hide where it differs: payload indexes are accepted and not used (the
payload schema stays empty, and qdrant-client warns), and shard keys, optimizations and snapshots raise
`NotImplementedError` (`VE000`). The demo programs give the server's results there; `qdrant_full` does not run.

**Reason.** The URL and credential rules keep secrets out of URLs and options (SPEC 10) and behave as the generated
programs do. A driver that claimed `cancel` without a vendor operation behind it would make T-EXEC-6 and T-CAP-4 pass
on a promise the vendor cannot keep. One server per case is too slow and needs Docker, which not every machine has; PostgreSQL's
`setseed` would need a statement the generator does not write, and Qdrant's random sample has no seed.

**Consequences.** SPEC 6.1, item 4; 6.3, item 3; 7.4 (what a server can stop). TRACEABILITY.md: T-SPI-1, T-RS-1 and
T-EXEC-1. `vdbc-tck/expected/README.md` (server recordings, `{connection}`, `recorded.engine`, rule 7),
`tools/record_results.py` and `tcklib/compare.py` (rule 7), the adapter's server reset (`tcklib/servers.py`). The
generator observations G-5 to G-8 are recorded in the Qdrant and pgvector generators' notes and coverage
rows.

## D24. The module cache across toolchain builds

Taken on 21 November 2026 with the Windows verification, done on 22 November 2026.

**Question.** The cache key of SPEC 3.1, item 3 (IR hash, target, host, toolchain version) does not change when a
toolchain is rebuilt without a version change, so a module cached by the previous build, whose runtime library copy is
the old one, is loaded and refused by the runtime identity check (`VI000`, detail `vecdsl.core.runtime`). This happened
on 21 November after the DuckDB runtime changed (G-1) and the version stayed 0.1.0. What should the key be, and what
should a stale module cause?

**Options.** (A) Clear the cache by hand after each rebuild. (B) The build's identity in the key: the SHA-256 of the
toolchain's jar computed by the core, or a build id the toolchain reports. (C) On a runtime mismatch of a module that came
from the cache, drop it and generate it once more.

**Decision.** B and C. The toolchain reports its build identity in `initialize` (`build`: `sha256:` and the SHA-256 of
the jar it runs from; over its class folders when it runs from folders), and the core keys its cache folder on the five
parts. The manifest keeps four parts, so `vecdsl gen` writes the same bytes from every build of a version and an
ahead-of-time directory is still matched on the four. A cached module that fails the runtime identity check is dropped
and generated once more; a second difference is the `VI000` finding, as before.

**Reason.** A key that misses a rebuild serves code the toolchain no longer generates. B makes such a module a miss at
no cost to a stable toolchain; C also covers a cache filled before the driver's runtime was synchronized, and keeps the
identity check as the final guard. A is error-prone, and on Windows with the Microsoft Store Python the cache is in a
redirected folder that `rm` in Git Bash does not reach.

**Consequences.** SPEC 3.1, item 3; 5, item 6; `vecdsl-cli/PROTOCOL.md` (`initialize.build`); the Python core's
`_cache.Key` and the regeneration in `_attach_plans`; the core README (where the cache is and how to clear it through
Python). The TypeScript and Java cores follow the same rule.

## D25. Generated builders: one IR, three entry points

Proposed on 24 November 2026, with the design vdbc/BUILDERS.md
and the Python builder `vecdsl-builder` 0.1.0.

**Question.** SPEC 1, non-goal 8, left builders to "a later, separate layer". A builder is the typed host-language way
to write a program, the third entry point after the text and the embedded string. What is its relation to the IR and
to the toolchain, what does it generate from, which members must a caller give, what does it check itself, and what
does it output?

**Options.** (A) A hand-written fluent API per host over the grammar's keywords. (B) Classes generated from the
Ecore model (EMF's own generator). (C) Types generated from the IR JSON Schema, with required-ness from the grammar,
and a thin hand-written ergonomic layer that only builds generated nodes. For required-ness: (C1) none, every member
optional, as the schema's nullable members suggest; (C2) every member the grammar assigns on every derivation of the
class; (C3) a hand-kept list. For the output: (O1) the IR document with `$norm` and synthetic spans, (O2) the IR
document without `$norm` and with empty `spans` and `literals`, (O3) vecDSL text.

**Decision.** C with C2 and O2. A builder is generated from the IR 1.1 schema (260 of 260 `$defs`) and from the
grammar's assignments; its program is an IR document without `$norm`, spans or literal texts, which the toolchain
normalizes, validates and hashes exactly as the text of the same program (BUILDERS.md, sections 2, 4 and 6). The
builder checks host types, enumeration literals, union membership, required members and the reference pattern, and
nothing the validator, the linker or the coverage check decides (section 5). Names follow one generated map per host
(section 3, builders/NAMING.md). The builder's minor version follows the IR's minor version (section 11).

**Reason.** The IR is the one representation every tool already accepts and the one VDBC prepares (SPEC 6.4), so a
builder that writes IR adds an entry point without adding semantics; generating from the schema keeps the three hosts
equal and makes an IR minor release a regeneration. A is a second grammar to maintain in three languages; B follows
EMF's object model (containment, proxies, EList) and carries no IR shape, no N1 defaults and no host idioms. C1 lets a
type checker accept `Drop()` without a target, which the text could never express; C3 would drift from the grammar.
O1 would make the builder compute normalization, a second implementation of N2 to N11 that could disagree with the
toolchain; O3 would make every builder a printer, and a printing error would be a semantic difference.

**Consequences.** SPEC 1, non-goal 8 points here. New `builders/` (generator, Python package, TCK, examples, spikes)
and vdbc/BUILDERS.md. The builder TCK compares every sample's builder program with its text (round trip, IR hash,
prepare, generated modules in three hosts, one execution). Three changes follow from it: in the core, offset
attribution, a detached `prepare_ir` and VV001 for an unresolved IR reference; in the CLI, `vecdsl ir --hash` and
`vecdsl text` for IR documents; in the toolchain, an IR reader that leaves an unresolved reference to linking. The CI
job `builders` runs the builder TCK.

## D26. Visibility inside one execution

Decided on 24 November 2026, after three server findings of that day.

**Question.** Milvus (a text-match read 200 ms after a write), OpenSearch (a finished force merge invisible until
the next refresh) and Redis (FT.CREATE and FT.ALTER indexing existing keys in a background scan) each let a
statement run before the effect of an earlier one was observable. What may a statement assume about the
statements before it?

**Options.** (A) Nothing beyond the target's own behavior; a program orders itself with `wait` and `await-index`.
(B) Sequential visibility inside one execution, realized in the generated runtimes. (C) The same, realized in the
drivers.

**Decision.** B, with the two written exceptions of SPEC 6.4, "Execution", item 9 (`async`; a read with
`consistency eventual` or `bounded`, or `as-of`). `concurrently` is not an exception.

**Reason.** A program is a sequence, and a uniform language whose `insert; search` depends on the vendor's
refresh interval is not uniform. A makes every recorded result timing-dependent, which is how the three findings
appeared. C would make `vecdsl gen` output and VDBC differ, against D1. B adds no construct and no default:
`wait` and `consistency` keep their meaning for other connections and for durability.

**Consequences.** SPEC 6.4 item 9, 9.4 rule 6, 14. Generators: the Milvus text-match wait, the OpenSearch and
Elasticsearch refresh after a synchronous force merge, the Redis await after FT.CREATE and FT.ALTER, the
MongoDB probes after every write. TRACEABILITY.md: T-EXEC-7.

## D27. Rows with equal scores

Decided on 24 November 2026.

**Question.** `opensearch_full` returned keys 5 and 7 with equal BM25 scores in either order. Is the order of
equal-score rows part of a result?

**Options.** (A) Yes: every runtime sorts ties by key. (B) No: target-defined, stated in the specification and
followed by the TCK. (C) No, in the TCK only.

**Decision.** B (SPEC 6.6, item 6). The TCK compares runs of equal canonical score as multisets, and the last run
by score and count when the recording marks `tieAtCut`.

**Reason.** A changes fourteen runtimes and cannot fix a tie at the limit without over-fetching, which changes the
calls the coverage rows document. C leaves the application without the statement.

**Consequences.** SPEC 6.6 item 6; `tcklib/compare.py` and its tests; `expected/README.md` (rule 9, `tieAtCut`);
TRACEABILITY.md T-RS-1 and T-EXEC-1.

## D28. Scores that move in the background

Decided on 25 November 2026.

**Question.** The first TCK runs against MongoDB 9.0.4 with mongot 1.70.1 (three runs of 332 cases) failed one or two
cases per run, always in `mongodb_full` and always in one of three statements: `hotWords` (a keyword search after an
update of a matching record: 0.315067 against the recorded 0.397940, same key), `coarseNearest` (a vector search over an
8-bit scalar-quantized index: 0.753030 against 0.786394; the exact cosine is 0.7549) and `hybridRrf` (rrf over a vector
and a keyword leg: keys 5 and 2 in either order). Every write was visible (D26 held: the same records came back); what
moved is index state mongot changes in the background: Lucene keeps a replaced record's old copy in the BM25 statistics
until a segment merge, and scalar quantization takes its parameters per segment. mongot offers neither a merge nor a
wait for one. The three recordings of the same day agreed, so the recorder's repeat did not see it.

**Options.** (A) State it, and let the TCK compare a statement the recording marks `scoreVolatile` as a multiset of
(key, fields), without scores or order. (B) A score tolerance for marked statements. (C) Record and accept the failures.

**Decision.** A (SPEC 6.6, item 7). The marker is set by hand, with the differing runs kept as evidence, as
`tieAtCut` was before the recorder could set it. A new recording keeps the marks of the same statements, and
`--repeat` compares a marked statement's recordings as the TCK does.

**Addendum, same day.** The next run (the fourth TCK run) returned `hybridRrf` (`top 3` over a fusion) as
keys [1, 2, 4] for the recorded [1, 5, 2]: with the ranks of a leg moving, which candidates the limit keeps moves too.
A second hand mark, `volatileCut`, admits that: the rows are compared by count, distinct keys and the fields of every
key the recording also holds. It is set only with evidence of a changed selection (`hybridRrf` so far); a statement
whose limit is not reached (`hotWords`, `top 5`, two rows) keeps the strict multiset.

**Reason.** B needs a tolerance per construct and per target and still fails where a rank changes, as in a fusion;
C makes every MongoDB run red. A keeps what the statement promises (which records) and drops what the target does not
promise between executions (exact scores).

**Consequences.** SPEC 6.6 item 7; `tcklib/compare.py` (`compare_volatile_rows`) and its tests; `expected/README.md`
(the statement keys `tieAtCut` and `scoreVolatile`); TRACEABILITY.md T-RS-1 and T-EXEC-1; MongoDB's MAPPING.md
(server finding) and driver README; the three statements of `expected/mongodb_full/mongodb/results.json` (`volatileCut` on `hybridRrf`).

## D29. The TypeScript and Java cores: what binds later drivers

Decided on 26 November 2026. The entry keeps one line per decision of the TypeScript core (T) and the Java core (J)
that a later core or driver must follow.

**Question.** Which decisions of the two cores are rules for the drivers of every host, and which are choices of one
core (tools, CI, copies)? Two further points need a decision: the amendments of vdbc.d.ts, and the bytes of the
recorder, which differ between Python and Java.

**Decision.** Accepted as binding (TypeScript):

- T1: `@vecdsl/driver` is the public API; `@vecdsl/driver/internal` serves the adapter, tools and tests and is not API.
- T2: the core has no npm runtime dependency, Node built-ins only.
- T3: the core's types are vdbc.d.ts's; a conformance test checks them in both directions where they can be equal.
- T4: the bundled toolchain of D19 for npm is `@vecdsl/toolchain-<platform>-<arch>` exporting `serveCommand()`.
- T5: `ToolchainOptions.jar` (and `VECDSL_CLI_JAR`), as in Python.
- T6: one module cache format and key for every host; the host is a key part.
- T7: an idle toolchain process does not keep the host process alive.
- T8: generated TypeScript is loaded by stripping its types (`module.stripTypeScriptTypes`) and evaluating it in memory; no compiler at run time, nothing written to disk.
- T9: a TypeScript driver gives the core `runtime()`: its runtime libraries (file, installed text, loaded module) and a resolver of the vendor SDK; the core checks the text against the generated copy (D22).
- T10: a driver package is `@vecdsl/driver-<vendor>`, exports `driver`, has `@vecdsl/driver` as a peer dependency and the vendor SDK in the generated pin range.
- T11: the argument order of a statement comes from the generated `run()`, read as text.
- T12: one `BindingError` for VB001 to VB005; `VdbcError.parameter`; an unknown statement selector is a host error (`RangeError`), not a VDBC code.
- T13: messages are the Python core's, with the host's words.
- T14: events and the recorder use the Python core's snake_case field names.
- T15: the whole prepare runs under one process-wide FIFO lock.
- T16: the core timeout is a race, the abandoned call is awaited before the next call on the connection; cancellation is an `AbortController` per execution, its signal in the `ExecutionContext`.
- T17: Node below 22 is refused by name; a Node 22 below 22.13 loads the core and refuses a generated module (`VI000`, `vecdsl.core.import`).
- T22: the shipped index carries `SHA256SUMS` in sha256sum format, checked by the tests and the sync tool.
- T23: program files are read with CRLF turned into LF, so positions equal the Python adapter's.
- T24: `prepareIr` is exported beside `prepare` (detached).
- T25: `versions().host` is `process.versions.node`; `versions().ir` is the IR the toolchain writes.
- T26: `int` accepts `bigint`; `vector` accepts `number[]`, `Float32Array`, `Float64Array`; `sparse_vector` is `{ indices, values }`; `json` refuses functions, `Map`, `Set`, `undefined` and non-finite numbers.

Accepted as binding (Java):

- J1: the core depends on `vdbc/api/java` unchanged and replaces only `spi/Spi.java`; the public signatures are proven equal.
- J2: the build is javac-only so that it needs no dependency resolution; the pom is kept for consumers.
- J3: the implementation is `org.ftn.vecdsl.vdbc.core`, found through the `Registry` ServiceLoader entry.
- J4: the in-process toolchain entry point is `org.ftn.vecDSL.cli.Server.handle(String)`, the entry point of `vecdsl serve`; vecdsl-cli keeps it stable as an API.
- J5: one toolchain per JVM, created lazily; requests under one fair lock, prepares under D15's pipeline lock.
- J6: the generated Java module is obtained at every prepare and cached with the shared key (host `java`); it is compiled in memory and loaded per module only with a driver; executing needs a JDK (a JRE gives `VI000`, `vecdsl.core.compile`).
- J8: the argument mapping comes from the generated `run` method's text, and bound values pass through the runtime's own converter.
- J9: the API's exception classes, with core subclasses where an API constructor lacks a field; reports name the API class.
- J10: the recorder writes the Python names in the Python order (`v`, `session`, `seq`, then the event).
- J11: `prepareIr` and the driverless core connection are methods of `CoreRegistry`; the `Registry` interface stays unchanged.
- J12: `unwrap` without a client or for the wrong type is `VN004`.
- J13: the host guard names Java 21; the TCK simulates an older JVM with `vecdsl.host.feature`.
- J14: an unknown statement label or index is `NoSuchElementException` or `IndexOutOfBoundsException`, not a VDBC code.
- J21: the default module cache directory is the Python core's per-user one.

Left to the first Java driver: **J7** (the runtime client as a `Function` from the generated runtime class to its
client), which depends on the runtime identity check and the runtime client per module for Java.

**Amendment.** vdbc.d.ts gains `ToolchainOptions.jar`, the detached `prepareIr`, `VdbcError.parameter` and
`VendorDriver.runtime()` with `RuntimeLibrary` and `RuntimeSupport`, so the contract states what the core already does
and what a TypeScript driver must provide. The conformance test of `@vecdsl/driver` checks
the new names.

**Recorder bytes.** The recorder's bytes are not part of the contract: a recording is compared as parsed JSON, one
value per line (SPEC 13, item 5). Python writes `", "` and `": "` between tokens, the TypeScript and Java cores write
none; the names, their order and the values are the same.

**Reason.** The accepted decisions are the ones a second driver in the same host would otherwise decide again, or decide
differently: package names, the SPI, loading, errors, events, locks, timeouts, host minimums. J7 belongs to the first
Java driver because it shapes that driver's code and the D22 check for Java together. For the recorder, equal bytes
would mean changing two cores to imitate one host's default formatting, for no reader of the file: the TypeScript and
Java adapters already judge T-INS-4 on parsed lines, and the study's tools read JSON.

**Consequences.** SPEC 6.1 item 7, 9.1, 13 item 5, Changes; vdbc.d.ts; `vdbc-typescript/core/test/conformance.test.ts`.

## D31. The values of introspection statements across hosts

Decided on 30 November 2026.

**Question.** Two statements of the IR return the server's own description of an object as their VALUE: `describe`
(IR `Describe`, with `stats` and `index progress`: the samples' `info`) and `await index` (IR `AwaitIndex`, which
returns the index it waited for). Every other statement's value is built by the generated runtime from the program
(counts, distance matrices, lists of names) and has one shape in every host. These two return what the vendor's SDK
returns, and the SDKs of one vendor do not agree on the shape of the same answer. On Milvus 3.0.4 (29 November, three
TypeScript runs identical) pymilvus flattens an index description into one dict with the declared parameters among its
keys, the Node SDK returns the gRPC message (parameters as a key/value list, the HNSW parameters as a JSON string,
server ids, `min_index_version` and `max_index_version`), and the Java core writes the Java SDK's response objects as
their toString (`DescribeIndexResp{indexDescriptions=[IndexDesc{...}]}`), while the Java runtime's `await index`
returns only the name and the state it waited for. The information is the same; `milvus_full` failed T-EXEC-1 and
T-RS-1 in TypeScript on exactly these three statements (316/2/5), and would in Java.

**Options.** (A) The TCK compares an introspection statement by its kind and by the keys the program names (an index's
name, field, type, metric and declared parameters; a collection's name, description, fields with their types,
dimensions and lengths, functions, aliases and time to live; the row count of `stats`), normalized by a small mapping
per vendor and documented here; the rest of the value is not compared. (B) Each generated runtime normalizes the value
to one shape per vendor. (C) Each driver normalizes it.

**Decision.** A, for the targets that have a mapping (Milvus: `tcklib/introspection.py`); a target without one, and a
value its mapping does not recognize, is compared as before (rule 8, `stable_describe`). In a view, every key the
recording's view holds must be equal in the observation's view, except a key the observing host does not report at
all, which is listed apart; the identifying keys (an index's and a collection's name) are always required. Names and
types compare as text, case and underscores aside (`FLOAT_VECTOR` is `FloatVector`), parameters as text (16 is "16").
A mapping is added for a vendor when a host shows a difference of shape there, with the observed files as evidence,
as D28's marks are.

**Reason.** The value of a describe is what the vendor says about its object, and its shape is the SDK's contract with
its users: a program that reads `describe` reads its own SDK's shape in its own host, which is what the user of that
host expects. B would put a second, invented schema of each vendor's describe into three generated runtimes, keep it
in step with three SDKs per release, and hand the user a shape no vendor documents; it also changes generated code
that is otherwise byte for byte the generator's, for a test's sake. C would make a driver rewrite a runtime's return
value, which D22 and D29 forbid (the driver holds no mapping from vecDSL to the vendor), and it would have to be done
in every driver of every host. A keeps the comparison where the difference is a test's concern: what the TCK can
promise across hosts is that the same program created the same objects, and that is exactly the keys the program
names. The mapping is small (one function per construct and vendor, in one file), and a value it cannot read falls
back to the strict comparison, so nothing the TCK proved before is lost.

**Consequences.** `tcklib/introspection.py` and its tests; `tcklib/compare.py` (`compare_results`);
`expected/README.md`; `ci/expected.env` (TCKLIB_TESTS). No recording changes. Once accepted, a sentence each in SPEC 6.6
and in TRACEABILITY.md's T-RS-1 and T-EXEC-1 (the CHECKS.md digest follows). The Java runtime's `await index` reporting
only name and state, and Java's toString values for SDK objects, are generator items.

## D32. The result contract of introspection statements, and the rounding of result values

Decided on 4 December 2026.

**Question.** The core normalizes search results into the three shapes of section 9.3, but the statements that
describe the database (IR `Describe` with `stats` and `index progress`, `AwaitIndex`, `ListObjects`) returned what each
generated runtime chose to return. An inventory of the fourteen vendors in the three hosts (the committed Python
recordings and 24 observed TCK files) found: every
`ListObjects` value is a list of names; for 13 vendors the runtimes build `Describe` and `AwaitIndex` themselves from
REST or SQL answers, in one shape in all three hosts; Milvus alone passes the SDK's answer through, so one statement
has three shapes (pymilvus a flattened dict, the Node SDK the gRPC message, the Java runtime SDK objects that the Java
core writes as their `toString`, "DescribeCollectionResp{...}", a string no application can read). D31 had made the
TCK compare such values by a per-vendor mapping; that leaves applications with the three shapes, and the Java one
unusable. Numeric result values also need one rule: the Milvus runtimes did not round at all, in any host (not only
TypeScript).

**Decision.**
1. The value of an introspection statement is a JSON value: objects, arrays, strings, numbers, booleans and null.
   No string in it is the text of an object (a `toString` such as `Name{...}` or `Name@hash`). This holds for every
   vendor in every host.
2. `ListObjects` is a sorted list of names, as today in all 42 runtimes.
3. Where the SDKs of a vendor answer `describe` or `await index` in different shapes by host, the runtime returns the
   canonical form: an object whose keys are those below, read from the SDK's answer (never echoed from the program;
   null where the answer does not carry a key), equal in the three hosts, plus a member `vendor` that holds the SDK's
   answer converted to JSON (its shape is the SDK's and may differ by host).
   - `await index`: `index`, `field`, `type` (upper case), `metric` (upper case, null for a scalar index), `params`
     (the declared parameters as a flat map of text), `state` (the vendor's state in lower case), `total_rows`,
     `indexed_rows`, `pending_index_rows` (integers).
   - `describe`: `collection` (`name`, `description`, `aliases` sorted, `ttlSeconds`, `fields` sorted by name, each
     `name`, `type`, `element`, `primary`, `nullable`, `dim`, `maxLength` (text and arrays only), `maxCapacity` (arrays
     only), `analyzer`, `match`; `functions` sorted by name, each `name`, `type`, `input`, `output`), `count` (with
     `stats`), `indexes` (with `index progress`: the `await index` keys of each index, sorted by `index`), `vendor`.
   The names are those of D31's views, so what D31 compared in the TCK is now what the runtimes promise; the row counts
   keep the names of rule 8's volatile keys. Milvus is the vendor this applies to today, in all three hosts.
4. A vendor whose three runtimes build one shape (the other 13) keeps its value; it moves to the canonical form when a
   host shows a difference of shape, with the observed files as evidence (the trigger D31 used for its mappings). Its
   `await index` may stay the bare state (`"ready"`, `"green"`, `"READY"`), which section 6.5 calls an index state.
5. The TCK compares a value in the canonical form by its canonical keys, with rule 8's volatile keys masked, and does
   not compare `vendor`; it fails an introspection value that holds the text of an object, whatever the recording.
   `vdbc-tck/tools/check_introspection_values.py` checks the same on observed files.
6. Result values are rounded once, at the end, to six fraction digits, half to even on the exact binary value, and an
   integral float is written as an integer: Python `round(x, 6)`; TypeScript `roundHalfEven` (`toFixed(6)`, and on an
   exact tie seen in `toFixed(100)` the even neighbour); Java `new BigDecimal(x).setScale(6, RoundingMode.HALF_EVEN)`.
   The rounding applies to what a statement returns (scores, fields, vectors, distance matrices), never to what the
   runtime reads for its own use (rows it writes back, vectors it recommends from, keys it compares).

**Alternatives considered.** D31 alone (the TCK maps each vendor's shapes): kept for values in the old shapes, but it
cannot help an application, which still receives three shapes and, in Java, a string. Canonical keys without the
vendor member: loses what the SDK reports beyond the contract (ids, channels, versions), which users of that vendor
read. The canonical form for all fourteen vendors now: changes thirteen recordings and about eighty runtime functions
where no host differs today, a cost without a defect behind it. Normalization in the drivers: forbidden by D22 and D29
(the driver holds no mapping from vecDSL to the vendor). Rounding in the core: the core would round values the
application receives through the generated program standalone differently from the same program under VDBC.

**Consequences.** The Milvus runtime templates of the three hosts (`generator/milvus/python`, `typescript`, `java`) and
the three Milvus drivers' shipped copies (sync_runtime of each host: no other driver changes); the signatures of the
runtime functions are unchanged, so generated programs are unchanged. The Python recording `milvus_full` is re-derived,
not recorded again: `vdbc-tck/tools/rederive_d32.py` applies the shipped runtime's own `index_view` and `describe_view`
to the recorded SDK answer (statements 15, 16, 37; idempotent; no other recording changes: the new rounding leaves all
66 recorded Milvus payloads equal). SPEC 6.5 and 9.3. A runtime change changes the bytes the core's identity check
compares (SPEC 9.1): a program generated by an older toolchain jar is refused by the new Milvus drivers (D36). Open:
the Java core writes an unknown object as its `toString` (vdbc-java core `Json.write`, last branch) instead of
failing; runtimes that round field values when they build a row and then aggregate over them in the shared
result-shape module (a rounding before arithmetic).

## D37. How changes reach main: a review gate, pull requests, and what main promises

Decided on 1 December 2026.

**Question.** Who may change `main`, what is checked before a change is merged, and what may a user, a reviewer or a new
contributor rely on?

**Options.** (A) A written convention that nothing checks. (B) Full team-style protection: pull requests with a required
approving review, code-owner reviews, signed commits. (C) A review gate for contract changes and a protected branch
fitted to one maintainer: every change through a pull request whose required checks are all CI jobs, linear history, no
force push.

**Decision.** C, written down in `docs/internals/process.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/internals/releasing.md`,
`.github/CODEOWNERS` and `.github/pull_request_template.md`:

1. *The review gate.* A pull request that changes a gated path (the SPI and SPEC, the specification and IR schema, the
   grammar, validation and generators, the TCK's comparison and expected results, the toolchain protocol,
   `ci/expected.env`, `.github/` and the governance documents) carries six ticked boxes and a `Reviewed-by:` line; the
   `review-gate` check fails until it does.
2. *Pull requests only.* Every change reaches `main` through a pull request, merged by rebase. Required checks: every
   workflow job that runs on pull requests (`required_checks.py`), strict (up to date with `main`). A pushed commit is
   never amended, reset or rebased; a red `main` is fixed by the next pull request or reverted.
3. *Branch protection.* Pull request required with 0 approvals, enforced for administrators, linear history, no force
   push, no deletion, conversations resolved, rebase merges only (`.github/governance/protect_main.sh --apply`, payload
   validated against GitHub's OpenAPI schema). Where the plan of a private repository has no branch protection, the
   pre-push hook refuses rewrites of `main`, merge commits and direct pushes, and the `main-guard` job reports a forced
   push, a merge commit or a commit that did not come from a merged pull request.
4. *Code owners.* `.github/CODEOWNERS` names the maintainer for every path and lists the gated areas;
   `require_code_owner_reviews` and a required approval are switched on when a second maintainer is added.
5. *Releases.* Annotated tags `v<x.y.z>` signed with the maintainer's SSH key, never moved; artifacts with `SHA256SUMS`,
   PyPI and npm through trusted publishing with provenance; versions per D36.

**Reason.** A is a convention that is lost when nobody checks it. B cannot work with one maintainer: GitHub does not let
an author approve their own pull request, so a required approval blocks every merge or is bypassed by the administrator,
which teaches that the rule is optional; signed commits add key handling without changing what reaches `main`, since
every commit arrives through a pull request merged by GitHub. C puts each class of defect where it can be caught first,
and requiring every CI job keeps "main is green" a single, checkable statement; a job is excluded only by a gated change
with its reason.

**Consequences.** `docs/internals/process.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/internals/releasing.md`, `.github/CODEOWNERS`,
`.github/pull_request_template.md`, `.github/workflows/governance.yml` and `.github/governance/` (the repository checks,
the required-checks builder, `protect_main.sh`, the pre-push hook and its installer, their tests). After a pull request
that adds a CI job, `protect_main.sh --apply` is run again.

## D39. Vespa deployments and MongoDB URLs: what a user hits on a real server

Decided on 4 December 2026.

**Question.** Runs of the Vespa and MongoDB drivers against real servers on Windows met four defects that a
user meets too. (1) Vespa: a warm execute of the 14-statement sample took 74 s, as long as the first (Python,
TypeScript; Java's timing probe passed 900 s for 20 executes). (2) Vespa: after a removed application, the same document
type deployed again with title changed from a full-text field to a plain string was accepted, and a later filter failed
with HTTP 500 "attribute not found: title". (3) MongoDB: a URL without `directConnection=true` against the generated
compose file's server (a single-node replica set whose member name is the container's host name, `mongodb`) made
pymongo follow that name: 60 s per call, 55 failed TCK cases, 3363 s instead of about 400 s. (4) A Java Vespa unit test
reached whatever listened on port 19071 of the machine. How should the generated runtimes deploy, and which URL is the
default?

**Options.** For (1): (A) compare the package a statement deploys with the active application and deploy only when they
differ; (B) remember in the client what was deployed (lost between processes, wrong when another program deploys);
(C) rewrite drop-then-create pairs in the generator (changes statement results and needs whole-program analysis). For
the drop of the last collection, which removes the whole application (DELETE), so that the next create starts every
service again: (D) keep removing it; (E) deploy a package whose content cluster keeps one internal empty document type
(the content cluster needs at least one). For (2): (F) read the `configChangeActions` of the deploy answer and fail the
statement when a change leaves documents unusable; (G) prepare, inspect and activate in three requests and refuse
before activation (a restart the user then performs would meet the same refusal again: the active model never changes,
so the statement could never succeed); (H) perform the restart (open-source Vespa has no deploy-API request for it).
For (3): (I) the documented and default URLs carry `directConnection=true`; (J) the drivers add the option when a URL
names one host and no replica set; (K) change the compose file's host name.

**Decision.** In the Python, TypeScript and Java runtime templates of Vespa (the deploy path only):
1. A, for every statement that deploys (create, add field, drop field, drop): the package is not deployed when the
   active application has the same schemas and every file of the package has the same text there (the validation
   overrides aside: they change no model, and their date moves daily). The statement still waits until the application
   has converged and its types serve (D26).
2. E: a drop that leaves no collection deploys the active services.xml with the internal type `vecdsl_parked` as the
   only document type, and its schema, with the schema-removal override; listings, `require_collection` and the
   create checks leave the type out; the create that follows removes it (the runtime adds the override). When the
   active services.xml has no documents element or the deployment is refused, the application is removed as before.
   A deploy with no files and no drop (the TCK's reset) still removes the application.
3. F: a restart action whose message adds or removes an attribute aspect, and any refeed action, fail the statement
   after the activation with the messages Vespa sent and what to do (VE000, the message names D39). Other restart
   actions (fast-search, HNSW parameters) only make filters slower until a restart, and reindex actions run on their
   own: the statement succeeds, as before.
   A change that Vespa refuses at prepare (HTTP 400 "Invalid application", a validation rule without an override, as
   Vespa 8.781.11 answers an index-to-attribute change of an existing field) deploys nothing: the statement fails with
   Vespa's message, that nothing was deployed, and that the change is made by dropping the collection and creating it
   again (VE000, the message names D39).
4. A query answered with "attribute not found" gets the explanation and the remedy in its message (the content node
   kept a type of a removed application; Vespa reports no change then, because there is no previous application to
   compare with).
5. I: every documented and default local MongoDB URL is `mongodb://127.0.0.1:27017/?directConnection=true` (the
   generated compose file says so in its header; READMEs, CI comments and test documentation follow), checked by
   `check_mongodb_urls.py`. The unit tests of the Vespa drivers use a host name that never resolves (`vespa.invalid`,
   RFC 6761) instead of ports 19071 and 9 of the machine.

**Reason.** A is the only option that is right across processes and programs, and it costs a few reads of the config
server's content API. E keeps the node running between a drop and a create, so a warm execute of the sample no longer
removes and starts the application; it also makes Vespa remove the dropped document databases, so a type created again
under the same name starts clean, which removes the user-side path to (2). F reports what Vespa itself says, at the
statement that caused it; G would refuse forever, H is not possible. The query-time message covers the case Vespa
cannot report. I is MongoDB's own advice for a single-node replica set reached from outside its network; J is a driver
behaviour change (driver owners, open item), K would make the member name depend on the host's name resolution.

**Consequences.** The three Vespa runtime templates and the drivers' copies (sync_runtime for the three hosts, a jar
rebuild); the Vespa drivers' unit tests (fakes that count deployments, validate schema removal, answer
configChangeActions and model the kept type of a removed application); the MongoDB compose template's header; the Java
drivers' README, `ci/java-drivers-mongodb-vespa.sh` and the Java MongoDB tests' documentation. Deployments per warm
execute, counted on the fake config server in all three hosts: the sample without its drop 0 (before 0), with an alter
that adds a field 0 (before 1), the sample itself 2 deployments and 0 removals (before 1 deployment and 1 removal).
`tcklib/servers.py`'s reset still removes the application, so a TCK case can still meet (2) after a reset (T-SEC-3 has
its own collection for this reason).

## D33. Core-owned deadlines

Decided on 3 December 2026.

**Question.** Can a vendor SDK hang an application through VDBC? The evidence before this decision: a Java Milvus insert
cancelled after 215 ms had not returned after 210 s; a TypeScript Weaviate T-EXEC-6 case waited for
hours after the machine slept with a request in flight; Elasticsearch keeps working after every client cancel; the
Node Milvus SDK ignores a 30 ms deadline. SPEC 6.4, item 6 promised `VT000` at `setTimeout`, but the three cores
enforced it only when a timeout was set and the driver reported `features().timeout` "core" (Python `vdbc.py`
`_call_driver`, TypeScript `core.ts` `callDriver`, Java `ConnectionImpl.callDriver`); every other path waited without
a bound: a statement with no `setTimeout` or of a driver that reports "vendor", `connect` and `wrap`, `isValid`,
`close`, the server version of `capabilities().versions()`, and `prepare`'s requests to the toolchain. Worse, a
statement abandoned at its timeout made the next call, `isValid` and `close()` wait for it with no bound
(`_wait_idle`, `waitIdle`: `join()` without a timeout), so the one bounded call turned the next one into an unbounded
one. Measured on a PostgreSQL server behind a TCP proxy that stops answering: a `list collections` statement had not
returned after 90 s (Python core before this decision), and returned `VT000` after 3000 ms with it, in all three hosts.

**Options.** (A) Keep the SDK responsible: require every driver to pass the timeout to its SDK and to report honestly.
Rejected: the evidence is that SDKs do not keep their word (Node Milvus, Elasticsearch, a socket that never answers),
and a driver cannot bound what its SDK does. (B) The core owns a deadline for every blocking entry point, independent of
the SDK, and abandons the call at expiry. (C) B plus killing the vendor call: possible only for a child process; the
SDKs run in the host process, so a thread cannot be killed safely in Java or Python, and a promise cannot be cancelled
in Node unless the SDK honours an AbortSignal.

**Decision.** B.

1. Every API entry point that can wait on the vendor has a deadline the core owns: `connect` and `wrap`
   (`deadline.connectMs`, default 60000), each statement (`deadline.statementMs`, 600000, or the statement's
   `setTimeout`), `isValid` (its timeout argument, else `deadline.validMs`, 30000), `close` (`deadline.closeMs`, 30000),
   `capabilities().versions()`'s server version (30000), and `prepare` with its toolchain requests
   (`deadline.prepareMs`, 300000; a detached `prepare` has the default). The five values are connection options; the
   core never passes them to the driver; a value that is not a positive number raises `VN000` at connect. A per-call
   override exists where the API already has a parameter (`setTimeout`, the timeout of `isValid`); a per-call prepare
   option would change the API sketches of vdbc/api (T-API-2 compares the Python stubs) and is left to a later
   version. Results are materialized in 0.1 (D7), so iterating a `ResultSet` never waits.
2. On expiry the caller gets its error at once and the call is abandoned: `VT000` with detail `vecdsl.deadline` for a
   statement and for a prepare, `VT001` for `connect` and `wrap`, false for `isValid` (as JDBC's `isValid`), `null` for
   the server version, and `close()` returns normally.
3. `features().timeout` keeps a narrower meaning: whether the driver also passes `setTimeout` to the SDK. When it is
   "vendor", the core waits 2 s longer (`VENDOR_GRACE`) so that the vendor's own timeout error, with its cause, reaches
   the caller when the SDK keeps its word. `features().cancel` stays the SDK's honest answer and is separate from the
   deadline: after `cancel()` the driver has 2 s (`CANCEL_GRACE`) to stop the call, then the core raises `VT002` and
   abandons it.
4. An abandoned call never blocks `close()`: close waits for it at most 2 s (`CLOSE_GRACE`), then closes the client
   under it (which is what makes most SDKs give the call up), and abandons a driver close that does not return within
   `deadline.closeMs`. While an abandoned call still runs, a new call on the connection waits for it within its own
   deadline and raises `VT000` ("did not start before its deadline") when it is still running then: no second vendor
   call runs on a client that is still busy (SPEC 6.3, item 12). A connection therefore holds at most one abandoned
   statement or probe and one abandoned close.
5. A write (`COUNT`, `DONE`, `BATCH`) abandoned at its deadline may or may not be applied, and the message says so. The
   connection is then possibly dirty: before its next statement the core checks it with the driver's `isValid` within
   `deadline.validMs` and raises `VN001` with detail `vecdsl.deadline.dirty` when the check fails. Transactions are
   `none` in 0.1 (D6), so there is nothing to roll back; with `transactions` "connection" (reserved) the rule becomes a
   rollback.
6. A session the driver opens after `connect` gave up is closed by the core when it arrives.
7. A prepare unanswered at its deadline stops the toolchain process in Python and TypeScript (the next prepare starts a
   new one, a cold start of the JVM); in Java the toolchain is in-process and cannot be stopped, so the request finishes
   in the background and the next prepare waits for it within its own deadline. The prepare lock is waited for within
   the deadline too.

How each host reclaims an abandoned call, and what it costs:

| host | mechanism | what is left behind | reclaimed when |
|---|---|---|---|
| Python | the vendor call runs on a daemon thread; the caller waits on an event with the deadline | one thread (stack reserved, tens of KB resident) and the SDK's socket; Python cannot interrupt a thread blocked in a read | the SDK returns, or `close()` closes the owned client under it; a daemon thread never blocks interpreter exit |
| TypeScript | `Promise.race` of the SDK's promise and a timer; the driver's `AbortSignal` (the execution's cancel signal joined with a per-statement one by `AbortSignal.any`) is aborted at the deadline | a pending promise, its closures and the socket; no thread; a socket the SDK keeps referenced keeps the Node process alive | the SDK settles it, or honours the signal, or `close()` closes the owned client |
| Java | a daemon platform thread per blocking call, interrupted at the deadline (blocking gRPC stubs, OkHttp and the JDK HttpClient give up on an interrupt; a plain `java.net` socket read does not) | one thread (stack reserved, tens of KB resident) and the socket | the SDK returns or honours the interrupt, or `close()` closes the owned client |

Platform threads, not virtual threads, in Java: an SDK that blocks inside a `synchronized` block pins the carrier of a
virtual thread in Java 21, and an abandoned pinned virtual thread would take a carrier of the shared scheduler with it.
The in-process toolchain's worker is never interrupted, because an interrupt closes the NIO channels it may be reading.
The cost of running every vendor call on a worker (a thread start in Python and Java, about 50 to 100 microseconds) is
small next to a vendor round trip; drivers already ran on a worker whenever a timeout was set.

**Reason.** The core is the only component that every call passes through in every host, and the only one whose
behaviour the TCK can hold to a number independent of the vendor. A deadline that depends on the SDK is not a bound:
the evidence above is four SDKs that do not keep it. Abandoning is honest about what can be done in a host process, and
the dirty-connection rule keeps the one thing abandoning risks (a write whose outcome is unknown) visible to the
application instead of silent.

**Consequences.** SPEC 6.3, item 13; 6.4, "Execution", item 6 (a paragraph); 7.4 (a sentence on `timeout`); the Changes
table. The three cores (`_deadline.py`, `deadline.ts`, `Deadline.java` and their callers) and their unit tests with a
fake driver that never returns (Python `tests/test_deadline.py` 18, TypeScript `test/deadline.test.ts` 16, Java
`DeadlineTests` 15, run by `check.sh` step 7). TCK: T-EXEC-8 (`slow@`, `stall@`) and T-CONN-6 (`blackhole@`,
`bounded@`) in `tcklib/deadlines.py`, judged by the adapters (`tools/deadline_checks.py`, `execute_deadlines.mjs`,
`Deadlines.java`) with the TCP proxy `tools/stall_proxy.py`; TRACEABILITY.md and CHECKS.md. `ci/expected.env`: the TCK
lines of every driver gain 2 checks and 4 cases, and `TS_CORE_TESTS` 16 tests. The driver SPI does not change:
`ExecutionContext.timeoutMs` still carries `setTimeout` only, and a driver that passes it to its SDK keeps doing so.

## D34. One model of legitimate variation for the results oracle

Decided on 3 December 2026.

**Question.** T-RS-1 and T-EXEC-1 compare every host's results with the Python recordings. Where a value may
legitimately differ between runs, hosts or engines, the oracle relaxed equality through eleven mechanisms in four
places: marks in the recordings (`random` beside `size`, `tieAtCut`, `scoreVolatile`, `volatileCut`, and the text
"<volatile>" for 44 keys of 13 files), per-vendor tables in code (`VOLATILE_KEYS`, the Elasticsearch and OpenSearch
statistics element, the Redis count beside `indexing`, sorted Milvus aliases), a hard-coded score grid, and a CI pin
(Qdrant's segment default). Is the oracle sound, complete, and is its variation written down in one place?
Measured on an archive (1226 results cases of 13 vendors, TypeScript and Java, three runs each) and with a
mutation test (29,895 perturbations of 209 passing observations): it was complete (0 false failures; the 6 failing
cases are a TypeScript rounding defect) but not sound. 889 mutants passed: an observed statement the recording
does not hold (209 of 209), the items of a BATCH (never compared), an awaited Milvus index that failed or is still
pending, an awaited Redis index at 50 percent, and any exception a recording grants itself (621 of 627, since a mark in
the file decided the comparison and nothing checked it).

**Options.** (A) One machine-readable model, `vdbc-tck/volatility.json`, read by the runner and the recorder: per
target and construct, which keys are left out, which statements compare by size, which named statements compare as a
multiset or with a cut tie, the score grid, the constraints an observed value must still meet, and the engine settings
CI and local runs must pin; recordings hold values only and are refused when they carry an exception. (B) Keep the marks
in the recordings and document them in one README section. (C) Normalize in the hosts' adapters.

**Decision.** A. The file has seven sections (`scores`, `random`, `describe`, `constraints`, `statements`, `pins`,
`servers`) with a schema (`volatility.schema.json`) and a validator (`tcklib/volatility.py`); every entry has `why` and
`evidence`. Random choices are selected by the statement's IR node and the target, never by the recording. A volatile
key is left out on both sides instead of being replaced by "<volatile>". What an awaited index must be (finished,
nothing pending, 100 percent) is a constraint checked on the observed value, whatever D31's view or the projection
leaves out. The runner also compares an observed statement the recording does not hold (a difference), the items of a
BATCH (with the same rules), `keyField` and the label, and a multiset of rows (D27's equal scores, D28) compares numbers by value (52 equals 52.0) as the ordered comparison does, where it compared their JSON text. Scores stay on a grid of six fraction digits, half to even, from
the exact binary value, compared as equal text: six is the last digit float32 carries exactly for scores in [-1, 1]
(relative resolution 6.0e-8), so a seventh would compare float32 noise between hosts that widen the same float32
differently; a true difference below 5e-7 passes and is accepted. `tools/migrate_volatility.py` moved the 34 marks and
44 volatile keys of the committed recordings into the model (it proves each one covered before writing, and changes
nothing else); `record_results.py --repeat` now adds `tieAtCut` rules to the model with its run files as evidence.
D27's equal-score rule needs no entry (it holds for every target). D31's views are applied first on the targets they
map and are not part of the model.

**Reason.** A mark in a recording is an exception without a reviewer: anyone who re-records or edits a file can relax
its comparison, and the evidence for it lives elsewhere or nowhere. One file makes every relaxation visible in one
review, ties it to evidence, and lets the tests check it against the recordings (a stale rule, a recorded size without
a random rule, a recording with a mark all fail). B leaves the soundness gap: the mutation test shows the marks decide
the verdict. C would put the TCK's tolerance into three adapters and hide it from the recordings' reader. Leaving keys
out instead of writing "<volatile>" also removes a false failure the old projection could produce (a volatile key one
side has and the other does not).

**Consequences.** `vdbc-tck/volatility.json`, `volatility.schema.json`, `tcklib/volatility.py`, `tcklib/compare.py`
(`compare_results`), `tools/record_results.py` (rules 5, 7 and 8, `--repeat`), `tools/migrate_volatility.py`, 13
recordings (marks only), `expected/README.md` ("Volatility (D34)"), the tcklib tests (+20), `ci/expected.env`
(TCKLIB_TESTS), SPEC 6.6 item 8, TRACEABILITY.md T-RS-1 and T-EXEC-1 (and the CHECKS.md digest). Verdicts on the
archive: 1226 of 1226 unchanged, and every case of TCK Execute with the Python host on DuckDB, LanceDB, qdrant-client's
local mode and Milvus Lite the same before and after; mutation score 99.92 percent, the 23 survivors being D28's three MongoDB statements
(by design) and D31's view (one server-assigned channel name; two keys a host may leave unreported). Open:
the generator's Qdrant compose file does not pin the segment default (`pins.proposedIn`).

## D36. Versioning, compatibility and the detection of breaking changes

Decided on 3 December 2026.

**Question.** VDBC exposes a public API in three hosts (`api/python`, `api/typescript/vdbc.d.ts`, `api/java`), an SPI
that the vendor drivers of three hosts implement, the IR schema, the toolchain protocol (`vecdsl serve`), the coverage
index files, the TCK adapter protocol, error codes and diagnostic details, environment variables, the CLI of vecdsl-cli,
the tools of vecdsl-mcp and the settings of the VS Code extension. Before anything is published to npm, Maven Central or
PyPI: is each contract versioned, is a breaking change detected, and is the compatibility between core, driver,
toolchain and language versions defined and checked? On 3 December (HEAD `1809012`) every contract but the coverage
index format had a version marker, but no check compared a contract with its previous state. The audit of the
repository's whole history (59 commits, 20 November to 3 December) with the tool below finds 13 breaking element
changes in 3 commits (the SPI of all three hosts on 21 and 24 November, three new steps of the adapter protocol on 21
November) and 117 additive ones; no marker moved (VDBC stayed 0.1, both protocols stayed 1), 10 of the 13 were
announced in prose (the SPEC Changes row of 21 November and D22), 3 only by the new rows of ADAPTER.md. Behavioral
breaks (a cancelled statement raised VT002 instead of VE000 from 21 November) are invisible to any signature check and
were announced in SPEC Changes. Three gaps of the run-time checks were found: the Python drivers do not declare their
VDBC version and vecDSL range but inherit the installed core's (so the core's check of them can never fail); the
Java drivers state the core as a bare Maven version, which Maven treats as a preference, not a range; the
coverage index format has no version marker.

**Options.** (A) Leave versioning to the release (RELEASING.md) and review. (B) Version every contract by its own
marker, record a baseline of each contract in the repository, classify every difference against the base of a change
as breaking or additive by written rules, and fail CI on a breaking difference that is not announced. (C) Use one
external tool per host (api-extractor, japicmp, stubtest) as the gate.

**Decision.** B.

1. **Artifacts and versions.** Each artifact has a semantic version of its own: the cores (`vecdsl`, `@vecdsl/driver`,
   `vecdsl-driver`), each vendor driver, the toolchain (`vecdsl-cli` and its wheels and npm packages), vecdsl-mcp and
   the VS Code extension. VDBC (SPEC.md with the sketches in `api/`) has a version x.y whose marker is `apilevel`
   (Python), `VDBC_VERSION` (TypeScript) and `Vdbc.VERSION` (Java); the three and the SPEC title MUST agree, and each
   core implements exactly one VDBC version. vecDSL and the IR keep VERSIONING.md. The toolchain protocol and the TCK
   adapter protocol are integers. The coverage index format and the recorder format (`v`) are integers.
2. **What is breaking.** An element is removed or renamed; a signature changes (a parameter added without a default,
   a type changed, a return type changed); a member a driver, an adapter or an application implements or sends is
   added without being optional (an SPI method without a default, a required protocol parameter, a field every adapter
   must send, a step every adapter must perform); a literal of an enumeration or union is removed; a member the core
   returns becomes optional; a schema narrows (a new required property, a removed property or alternative, a new
   constraint, a value removed from an enumeration); an error code changes category or transient flag; an environment
   variable, a CLI flag, an MCP argument or an editor setting is removed or renamed; a default changes; a documented
   behavior changes (another code raised for the same situation, another order of results). Additive: a new function,
   type, member the core returns, optional member or parameter, default method, literal, response field, method,
   error code for a new situation, variable, flag, setting; a schema that widens. Behavioral changes are announced by
   hand, the TCK detects them; the check below detects the rest.
3. **Ranges and who checks them at run time.** A driver declares in its descriptor the VDBC version and the vecDSL
   range it implements (its own values, not the core's), in its package metadata a range of the core (a range in
   Maven too: `[0.1.0,0.2.0)`), and the SDK range of SPEC 5, item 3. The core refuses a driver of another VDBC version
   or a vecDSL range outside its own with `VI000`, an SDK outside the range with `VN003` at connect, a toolchain of
   another protocol, language, IR or coverage index with `VI000` (SPEC 5, item 6), an IR document outside its range
   with `VV002`. The runner of the TCK stops an adapter of another protocol (exit status 2). pip and npm enforce the core
   ranges at installation. The toolchain's package version is not compared by any core: its protocol, language, IR and
   coverage index are what decides compatibility, and they are checked.
4. **Baselines and the gate.** `vdbc/api/check/api_check.py` dumps each contract into elements (a key, a normalized
   signature, a role: "in" for what drivers, adapters or applications implement or send, "out" for what they call or
   read), `vdbc/api/baseline/<contract>.json` holds the dump of the tree (the IR schema files are their own baseline),
   and `.github/workflows/api.yml` fails when a baseline is stale or when a breaking difference against the base of a
   pull request (or the commit before a push) is not announced. An announcement is an entry of
   `vdbc/api/baseline/announced.json` (contract, element patterns, the contract version it applies to, a reference to
   the decision, RFC or SPEC Changes row) made in the change itself. The job also checks the compatibility matrix of
   COMPATIBILITY.md against the tree, the adapter document against the runner, and, with a built jar, the CLI and the
   serve protocol against the running process (including the IR hash of PROTOCOL.md's example program).
5. **Deprecation.** A deprecated element is marked in the sketch of every host with the version that deprecated it
   (`@deprecated since 0.y`, `@Deprecated(since = "0.y", forRemoval = true)`, a `Deprecated since 0.y` docstring) and in
   a SPEC Changes row; it works unchanged for at least one minor version (0.y: until 0.(y+1); from 1.0: until the next
   major and at least six months); its removal is a breaking change announced as in item 4. `api_check.py matrix` fails
   on a deprecation without its version.
6. **0.x until the contracts are declared stable.** Every artifact stays below 1.0 until the contracts are declared
   stable. Before an artifact's first publication (`vdbc/api/baseline/released.json` holds null for its contracts) a
   breaking change needs its announcement and no version move. From the first publication on, a breaking change moves
   the minor version of a 0.y artifact and an additive change moves its patch version; the check refuses a breaking
   change whose contract marker is not above the released one. At the freeze VDBC becomes 1.0 and every core and
   driver 1.0.0; from then on a breaking change moves the major version. The IR schema is past 1.0 already
   (specification 1.0 was frozen on 16 November): a narrowing needs IR 2.0.

**Reason.** A cannot detect anything: the audit shows that every breaking change of the period went in without a
version move, and that the reviews which found them were reading prose. C covers three of fifteen contracts, and none of
the three tools classifies a difference (api-extractor reports any change of its report; japicmp needs published jars of
both versions; stubtest checks an implementation against its stub, not a stub against its previous state). B is one
small tool with one rule set for every contract, standard library Python plus the hosts' own compilers (the TypeScript
parser, javac and javap), and it reads the contracts from the files that already define them (the sketches, the
schema files, the protocol tables, SPEC 8.2), so it adds no second definition that could drift. The direction of an
element (in or out) is what makes "a new member" additive for a type the core returns and breaking for a type a driver
implements, which is the distinction that the SPI changes of the period needed.

**Consequences.** New: `vdbc/COMPATIBILITY.md` (the inventory, the policy and the generated matrix),
`vdbc/api/check/` (api_check.py, dump_ts.mjs, package.json with its lock, 53 unit tests), `vdbc/api/baseline/`
(14 baselines, announced.json, released.json), `.github/workflows/api.yml` (Linux and Windows, and a live job with
the jar). SPEC 5 gains items 8 to 11 and a Changes row. Open: the Python drivers pass their own
`vdbc_version` and `vecdsl_range`, the Java drivers declare the core as a range, the coverage index files gain a
format version at the next jar rebuild, docs/internals/releasing.md sets `released.json` at a first publication, the URL forms of ten
vendors move from the drivers' READMEs into SPEC 6.1, and the editor's `vecdsl/generate` request gets a
version handshake. The public contracts are versioned, and a breaking change is
detected before it is merged, with the audit's numbers.

## D35. The platform contract of the scripts and tools, and how it is enforced

Decided on 1 December 2026.

**Question.** The CI scripts, the repository's tools and the release checks run in two places: GitHub's
`ubuntu-latest` (every job of ci.yml) and Windows in Git Bash. ci/README.md says that Git
Bash is the supported way on Windows, but no check runs there, and Windows runs
stopped for reasons Linux cannot show: `/c/...` paths handed to Windows Python and Node under
`MSYS_NO_PATHCONV=1` (venvs made under `C:\c\Users\...`, comparison tools not found), `curl -o /dev/null` failing
under pipefail, the JDK's read-only `classes.jsa` stopping `shutil.rmtree`, `lib/server` where Windows has
`bin/server`, LanceDB folders locked by a running process, an apostrophe inside a quoted `${NAME:?...}` message, and
CRLF written by a text-mode write. Which platforms must each script support, by which rules, and what checks the rules
before a person runs a script?

**Evidence.** The four scripts that export
`MSYS_NO_PATHCONV=1` hand only native paths to Windows tools (the taint analysis of `ci/lint_scripts.py` over the 28
CI scripts and the 12 other shell scripts; 3137 files linted, 259 Python and 171 JavaScript or TypeScript). The committed `vdbc-tck/tools/gate3_runs.json` has CRLF on 173 of 173 lines (written on Windows
on 28 November by `gate3_table.py --fill`, a text-mode write). `vdbc-java/core/check.sh` and the Java adapter's class
path fail from a checkout folder with a space, on every OS (javac argfile, unquoted `--adapter` word);
`run_tck.py` keeps the quotes of a quoted word on Windows (`shlex.split(posix=False)`). The Python core's unit tests
and the Python host's TCK Core are run by no CI job on any OS.

**Options.** (A) Keep the contract in prose (ci/README.md) and let the Windows runs find what
breaks. (B) Run every CI job on Windows as well. (C) A written contract (`docs/internals/platforms.md`) with one rule per bug class,
a static linter of the scripts and tools that encodes each rule with a test from the bug it came from, and a Windows
leg in its own workflow that runs the rules' premises on the real OS and the server-free scripts that every platform
must run identically; the rest of the server-free scripts on Windows as information.

**Decision.** C. Script classes: CI scripts (`ci/`), repository tools (`*/tools/`, `vdbc-tck/`, `*/check.sh`, the TCK
adapters, `builders/generator`) and tests run on Linux and on Windows 10/11 in Git Bash (bash 5), macOS on a best-effort
basis; CI scripts are tested from a folder with a space;
`ci/run_all.ps1` runs in Windows PowerShell 5.1 and PowerShell 7. The rules (`docs/internals/platforms.md`): P1 paths (native paths
for Windows programs, no reliance on Git Bash's conversion, folders with spaces, paths of 150 characters or less,
`pathlib`/`tempfile`/`os.devnull`/`fileURLToPath`), P2 line ends (bytes kept, LF everywhere but a named allowlist,
`newline=` on every text write of a tool), P3 processes (`ci/lib.sh` strict mode, curl output to `/dev/null` only by
redirection, `$PYTHON`, no `python3` or `bash` spawned by name, no apostrophe in a quoted `${NAME?...}`), P4 file
system (rmtree with `onexc`/`onerror` on trees that may hold read-only files, file locks released before a removal),
P5 external tools (Java 21 with `bin/server` on Windows, Python 3.10+ through `$PYTHON` and a venv's
`Scripts/python.exe`, Node 22.13+, Maven 3.9+, Docker only for server jobs). Enforcement:
`.github/workflows/windows.yml` with the required jobs `lint-scripts` (Linux and Windows: `ci/test_lint_scripts.py`,
`ci/test_platform_fixes.py`, `ci/lint_scripts.py` with `ci/lint_scripts_baseline.jsonl`), `windows-core`
(`platform-smoke.sh`, `run_all.ps1 coverage-index`, `platform-core.sh`, `typescript-core.sh`, `java-core.sh`) and
`space-path` (the same scripts on Linux from a checkout folder with a space), and the informational job
`windows-extended` (the other server-free scripts on Windows). A finding is accepted only by a `platform-ok: PLn
<reason>` comment on its line or by a baseline entry with its reason; a stale baseline entry fails the job.

**Reason.** A misses by design: each bug was found by a person at the end of a run. B doubles
CI time and still cannot run the server jobs (GitHub's Windows runners have no Linux containers), and most of its
minutes would repeat platform-neutral JVM and Node work (`tests.sh`, `build-lsp.sh`). C stops each known class at the
commit that introduces it, statically, in seconds, on both OSes; the smoke step proves on Windows that each rule's
premise holds and its safe form works, so a rule that stops being needed shows up in the log. The scripts that must
give identical numbers (the three hosts' TCK Core, the cores' and the embedded drivers' unit tests) carry the expected
numbers of `ci/expected.env` on Windows too, which turns a platform difference into a failed check. The baseline keeps
the existing accepted cases visible with their reasons instead of rewriting files other sessions own.

**Consequences.** New: `docs/internals/platforms.md`, `.github/workflows/windows.yml`, `ci/lint_scripts.py`,
`ci/lint_scripts_baseline.jsonl`, `ci/test_lint_scripts.py`, `ci/test_platform_fixes.py`, `ci/platform-core.sh`,
`ci/platform-smoke.sh`; `ci/expected.env` (`PY_CORE_TESTS`, `PY_TCK_CORE`); `.gitignore` (`!/PLATFORMS.md`);
`ci/README.md` (one paragraph). Fixed with a test each: `gate3_table.py` and `gate3_runs.json` (LF),
`python_adapter.py` (fixture files byte for byte), `run_tck.py` (`split_command`), `vdbc-java/core/check.sh`
(relative argfile), `ci/java-core.sh`, `ci/java-drivers-servers.sh`, `ci/java-drivers-chroma-weaviate.sh` (quoted
class path), `build_wheel.py` (LF in the wheel). The branch protection of `main` lists the three required jobs.
`windows-extended` steps move into `windows-core` one by one after five green runs on `main`. A new bug class found on
Windows becomes a rule of `ci/lint_scripts.py` with a test from the bug, and a line of `docs/internals/platforms.md`.

## D38. Architecture conformance checked in CI, and the budget of a driver

Proposed and decided on 1 December 2026 (engineering review 7, architecture conformance and driver
thinness).

**Question.** SPEC 3, 3.1 item 5, 9.1 and 9.4 make claims about every driver and every core: the core behaves alike for
every vendor; a driver does not parse vecDSL, validate a program, decide capability or depend on the toolchain; it adds
no retries, caching or pooling, logs no program text, values or credentials and provides no visibility waits of its
own; the code it runs for a statement is the generated code. Until this decision these claims were held by review only.
Which parts can be checked on the source, how is a permitted construct told apart from a violation, and what keeps a
driver thin once the review is over?

**Options.** (A) Keep the rules to review. (B) A static check of the source of every driver and core in CI, with a
register of the constructs the rules permit and of the open items, and a budget per driver that fails CI when the
driver grows. (C) Dynamic detection (TCK runs that record sleeps, retries and log output) or third-party analysers per
host (ArchUnit for Java, an import linter for Python, a TypeScript AST tool).

**Decision.** B, with these definitions.

1. Rules. Fourteen checks (`tools/architecture/README.md`): ARCH-IMPORT, ARCH-PROCESS, ARCH-MANIFEST (rule 5 and
   SPEC 3: no toolchain, parser, validator or core internal, by import, fully qualified name or reflective load, no
   process, no toolchain dependency in the build file), ARCH-PLAN (only the SPI's StatementPlan fields, read from
   `vdbc/api`), ARCH-COMPILED and ARCH-RUNTIME-SYNC (D1: `execute` calls `plan.compiled`, every shipped runtime file is
   compared with the generator by the host's sync tool), ARCH-RETRY, ARCH-CACHE, ARCH-POOL (rule 3), ARCH-LOG and
   ARCH-SECRET (rule 4 and SPEC 10), ARCH-SLEEP and ARCH-VISIBILITY (rule 6), ARCH-SPI (9.1: the public surface is the
   driver object or class and literal constants). `vecdsl._driver`, the Python driver toolkit, counts as SPI until
   `spi.pyi` holds its names.
2. Logging. A driver logs nothing at all. Rule 4 forbids what is logged, which a static check cannot see; a driver has
   no need to log, because instrumentation is the core's (SPEC 13).
3. Permitted constructs, each recorded in the register with the drivers named one by one: a memo derived only from the
   installed package (the loaded runtime module and its source, the SDK's client classes, one subclass per loaded
   runtime module); per-session or per-connection state, held by the session or keyed weakly by the connection (the
   runtime clients adopted per generated runtime class, the statements a cancellation watch tracks); the timers of a
   cancellation watch (SPEC 6.4, "Execution", item 6); the recovery of a session after a stopped statement, bounded
   (DuckDB sends ROLLBACK at most three times), which repeats no statement. Anything else the check reports is a
   violation.
4. Open items. A violation whose fix lies outside the drivers is entered in the register with its open item id. The
   entry names its drivers and symbols, so a new driver or a new export is not covered and fails the check. An entry no
   finding uses, and a driver an entry lists without a matching finding, fail the check too, so a fixed item leaves the
   register.
5. Core identity. Every vendor id, vendor SDK name and comparison on a value named vendor or target in the code of the
   three cores, comments and docstrings masked, is listed and justified in `core-vendors.json`.
6. Measures. Hand-written lines are the non-blank, non-comment lines (Python docstrings excluded) of the driver's own
   code, not of the shipped generated runtime; the share generated is runtime lines over all lines; the cyclomatic
   complexity is McCabe's, 1 plus the decisions of a function; duplication is the share of a driver's normalized lines
   that lie in a window of six lines found in another driver of the same host, the vendor's name replaced.
7. Budget. Per driver, its hand-written lines may grow to the measured value plus 10 %, rounded up to ten, and its most
   complex function to the measured value plus 3. A driver without an entry (a new one) stays within its host's Tukey
   upper fence of the measured drivers: Python 290 lines and 31, TypeScript 481 and 39, Java 817 and 56. Raising a budget
   is a change to `tools/architecture/budget.json` in the change that needs it, with its reason.

**Reason.** The review found four violations of 9.1 that earlier reviews had passed, and 150 reported constructs no
document listed: 56 that the rules permit and 94 that are open items with a cause outside the drivers. A check that
runs on every push keeps that state, and the register makes every exception visible with its reason. A is what let the
violations in. C sees only the code paths a TCK run reaches, needs vendor servers, and the analysers cover one host
each and still need the register. An absolute budget (for example 300 lines or a complexity of 15 per function) would
fail every Java driver and every `translate` of today, and would be raised wholesale or ignored. The ratchet records
the measured state and makes growth a decision: ten per cent leaves room for a fix, three for one or two branches. A new
driver above its host's upper fence is an outlier of its host by definition and has to be explained before its budget
is set.

**Consequences.** `tools/architecture/` (the check, its tests, the register, the core justifications, the budget),
`.github/workflows/architecture.yml` (Linux and Windows), `vdbc/ARCHITECTURE-METRICS.md`, the line `!/tools/` in the
allowlist of `.gitignore`, a paragraph after SPEC 9.4 rule 6 and a row of SPEC Changes. Four drivers changed: the
Python Qdrant and Milvus drivers' `is_local` and `is_lite` became private, the Java DuckDB and pgvector drivers'
`SESSION_SETTINGS` became package-private. Open items: BH-OI-1 (the kinds of a BATCH plan's children, or
a public result kind, in the SPI of the three cores, which removes 26 imports of core internals and the twelve copies
of the kind table in the Java drivers), BH-OI-2 (the TypeScript drivers' exports beyond the SPI, with the SDK version
lookup and the tilde range in `@vecdsl/driver`), BH-OI-3 (the Java TCK's reflective probes of two drivers). When shared
helpers move into a core's SPI toolkit, the budgets of the drivers concerned are lowered in
the same change.

## D40. The SPI's child kind of a BATCH plan, and the versions a driver declares itself

Decided on 6 December 2026.

**Question.** For a BATCH plan a driver adapts the hits of the children that return rows, but the SPI gave only the
statement's own kind (`plan.kind`). So the 14 Python drivers imported `vecdsl._ir` and called `_ir.kind`, the 12
TypeScript drivers imported `ir` from `@vecdsl/driver/internal` (an entry the core declares not part of the API, which
also re-exports the toolchain bridge), and the 12 Java drivers each carried the table of SPEC 6.5 in `Raw.java`. And the
core's check of a driver's VDBC version and vecDSL range could not fail in Python, because the toolkit's `Descriptor`
lent the installed core's own values; the Java drivers named the core as a bare Maven version (a preference, not a
range). Which SPI element closes the first gap in all three hosts, and how does a driver declare its own versions?

**Options.** (A) The kinds of the children as plan data: `StatementPlan.child_kinds` (`childKinds`), one kind per child.
(B) A function of the SPI module: the result kind of an IR node, `kind_of(node)` (`kindOf`). (C) Make the cores'
internal kind table public as it is.

**Decision.** B.
1. `vecdsl.spi.kind_of(node) -> ResultKind`, `kindOf(node): ResultKind` of `@vecdsl/driver`, `Spi.kindOf(Map)` in Java:
   the result kind of the IR node of a statement by the table of SPEC 6.5 (SKIPPED for a connection statement, DONE
   for a construct the table does not name), the function that gives `plan.kind`. A driver asks it for each child of a
   BATCH plan. Declared in the three sketches of `vdbc/api`; additive by D36 (`api_check.py`: one element added per
   SPI contract).
2. `@vecdsl/driver/internal` stays an export of the package: the TCK adapter, the tools and the tests (the drivers'
   `driver.test.ts` take `BRIDGE` from it) need it, and it keeps re-exporting the toolchain bridge for them. No driver
   source imports it: the drivers type an IR node with a local `IrNode` and `isIrNode` (plan.ir is JSON, SPEC 9.3), and
   ARCH-IMPORT of D38 has no register entry for it or for `vecdsl._ir` any more, so a driver that imports either again
   fails `tools/architecture/check.py`.
3. A Python driver passes `vdbc_version` and `vecdsl_range` to its `Descriptor`; the toolkit's defaults are empty and the
   core refuses with `VI000` a driver that declares none, another VDBC version or a vecDSL range outside its own
   (SPEC 5, item 10). TypeScript drivers already declared literal values and a peer range `>=0.1.0 <0.2.0`. A Java
   driver's pom names the core `[0.1.0,0.2.0)`; the Java core refuses another declared VDBC version as before;
   `api_check.py --strict matrix` fails on a bare version.
4. The drivers are changed by a codemod per host, by pattern and not by a list, so drivers added before it is applied are changed alike; a file it cannot match
   is left untouched and reported BY HAND.

**Reason.** B is the form of the SPI helpers every host already has (`sdk_info`, `driver_features`, `driver_error`),
keeps one table in each core, and lets the Java drivers keep their recursive adaptation and their unit tests unchanged.
A carries the same information but changes the shape of a type every host and the TCK's fakes construct, and a nested
BATCH child would carry no kinds of its own. C would publish the core's whole IR view for one function. The defaults of
the Python toolkit made the check of SPEC 5, item 10 vacuous; declared values are what TypeScript and Java do.

**Consequences.** The three cores (the function, the Python check of an undeclared version, tests in each host: the
Python core 9, the TypeScript core 6, the Java core 5 cases), `vdbc/api` (the three sketches, the baselines
`spi.python`, `spi.typescript`, `spi.java`, the matrix label of a ranged Java core), `vdbc/COMPATIBILITY.md`, the 38
drivers of 6 December (Python: one import and the descriptor; TypeScript: the import replaced by `kindOf` and a local
IR node type; Java: 23 lines of `Raw.java` removed, `Spi.kindOf`, the pom range), the register of D38 (the two
ARCH-IMPORT entries of BH-OI-1 removed), the Java drivers' budgets lowered by their measured 19 lines,
`vdbc/ARCHITECTURE-METRICS.md` re-measured, `tools/architecture/tests/test_d40.py`, SPEC 9.1, 9.3 and a row of Changes.
The shared helpers of the drivers and the test-support entry for `BRIDGE` remain open.

## D41. The keys an insert generates are part of its result

**Context.** An `auto-id` collection leaves the primary key to the target or to the generated program. An application needs the
keys: to read, change or delete the records it has just written, or to store them beside its own data. Until now only Milvus
generated such keys, and VDBC dropped them, because a `COUNT` result held named numbers only.

**Options.** (A) A new result kind for such an insert. (B) A member of the `COUNT` result, empty for every other write.
(C) Named counts that hold the keys as text. (D) Nothing: the application searches for its records.

**Decision.** B. `StatementResult` has `generatedKeys` (`generated_keys()` in Python), the keys in the order of the records of the
statement; the raw result is the map of counts with the list `generated_keys` beside them, and the Java SPI gives the
drivers one helper for it (`Spi.counts`). A bulk import reports its count only. A transaction reports the keys of each step.

**Reason.** The kind of a statement stays a function of its construct, as section 6.5 has it (A would break that, and every program
that reads the count). C mixes data into counts. JDBC answers the same need beside the update count (`getGeneratedKeys`)
[JDBC-STMT]. The order is promised because every runtime knows the keys before it writes the records, or gets them from the
engine in the order of the request (Milvus).

**Consequences.** Additive by D36: `api.*` and `spi.java` gain members, nothing changes its shape, and a driver that returns no
keys needs no change. `RawResult.Counts` keeps its constructor with one argument. The TCK checks the keys and their order on
every target that generates them (T-SEM-1, `tck_auto_id`). `vecdsl-mcp` returns them up to its row limit.
