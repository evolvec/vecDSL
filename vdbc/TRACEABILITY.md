# VDBC 0.1: traceability

Each section of SPEC.md is mapped to the decisions it rests on (DECISIONS.md), the sources, and the TCK checks it
needs. The TCK checks are defined in the second table. Checks marked G3 are the prepare checks: together they make
"prepare() rejects exactly what the Eclipse editor and the LSP reject, for a program loaded in a resource set of its
own" testable, with `VC004` named as the one intended difference (D9). An editor workspace that indexes several files
may resolve references across them; the comparison is defined on the program alone. The TCK in
[../vdbc-tck/](../vdbc-tck/README.md) implements the checks: [../vdbc-tck/CHECKS.md](../vdbc-tck/CHECKS.md) is
generated from the second table and shows the status of each check per host.

## Sections to sources and checks

| SPEC section | decisions | vecDSL source (file, section) | IR schema element | coverage index field | JDBC / ODBC / DB-API counterpart | TCK checks |
|---|---|---|---|---|---|---|
| 0 Conventions | | | | | RFC2119 (requirement key words) | |
| 1 Scope, non-goals | D2 (non-goal 9) | SEM, section 1 ("Unspecified in 1.0") | | | JDBC-PKG (scope of the core API) | |
| 2 Terms | D1 (IR hash, generated module), D15 (toolchain process) | SEM, section 1 (statuses, IR body), N14; GRAMMAR, rules Script, Method, Labeled; RFC-REG (`duckdb`) | `VendorId`, `Script`, `document` | `construct`, `status`, `pending` | | |
| 3 Architecture | D1, D2, D15, D16, D24 (the build identity in the cache key) | CLI (introduction, `gen`, "Runtime"); STMTCODE (generation lock); CODE (`rt.unsupported`) | `document` | | JDBC-DRV (driver per vendor) | T-GEN-1, T-GEN-2, T-TC-1 to T-TC-3 |
| 4 Conformance levels | D1 (toolchain at Core) | CONF, `MANIFEST.md` | | | JDBC-DRV (`jdbcCompliant`), ODBC-LEVELS | T-LVL-1, T-LVL-2 |
| 5 Versioning | D1 (toolchain version in the cache key), D17, D18, D20, D21, D24 | VERS (all sections); CLI ("Runtime"); GENPROPS; GEN-TSCONFIG; GEN-PKG | `document."vecdsl-ir"` | `source`, `sourceSha256` | JDBC-DMD (version methods), ODBC-INFO (`SQL_DBMS_VER`, `SQL_DRIVER_VER`) | T-VER-1, T-VER-2, T-VER-3, T-HOST-1 |
| 6.1 Registry | D11 (discovery, distribution), D1 and D15 (core options), D23 (the URL forms of the Qdrant and pgvector drivers) | | | | JDBC-DM, JDBC-DRV, PY-EP, PY-EXTRAS, CENTRAL-NS | T-REG-1, T-REG-2, T-REG-3 |
| 6.2 Driver | D11 | | | | JDBC-DRV | T-LVL-1 |
| 6.3 Connection | D3, D6, D12, D18 | RT-DUCKDB (`Client`); RT-QDRANT (`Client = QdrantClient`); GEN-DUCKDB, GEN-QDRANT (`connect_local`) | `Connection` | `Method Transaction` rows | JDBC-CONN (autocommit, `isValid`, `close`, `Wrapper`), PEP249 (`commit`, `rollback`, `threadsafety`) | T-CONN-1 to T-CONN-5, T-HOST-1 |
| 6.3 item 7 Name resolution | D3 | GRAMMAR, rules Script and Create; SEM, section 3 (D6); CONF (`linking_unknown_field`) | references as qualified paths (N12) | | JDBC-PS (server-side resolution, by contrast) | G3-1 (linking errors) |
| 6.4 Preparation pipeline | D1 (step 6), D2 (steps 1, 2, 3, 5 in the toolchain), D9 (rejection), D10 (`VC003` from the plan) | CLI (`check`, `gen`); COVCHK (`findings`); LSPSRV (diagnostics); CODE | `document`, `diagnostics` | `status`, `pending`, `reason` | JDBC-PS (`prepareStatement`) | G3-1, G3-2, G3-3, T-PREP-1 to T-PREP-6 |
| 6.4 Parameters and binding | D1 (bound values as arguments) | SEM, N9; SEM, section 4 (QueryInput, T-List-Vec) | `Parameter`, `ParamRef.$norm.slot`, `EnvRef`, `EParamType` | | JDBC-PS (setters, `clearParameters`, `getParameterMetaData`), PEP249 (`paramstyle`) | T-BIND-1 to T-BIND-6 |
| 6.4 Execution | D5, D7 (`setMaxRows`), D26 (visibility) | SEM, section 3 (Create: DDL not atomic, RFC-14); GEN-DUCKDB (`run`) | `Script.methods` | | JDBC-STMT (`setQueryTimeout`, `cancel`) | T-EXEC-2 to T-EXEC-7 |
| 6.5 Execution results | D5 (`continue` entries) | GEN-DUCKDB (`run-python.txt`) | `Method.any` (statement classes) | `construct` (`Method <Class>`) | JDBC-STMT (`getMoreResults`), ODBC-MORE, PEP249 (`nextset`) | T-EXEC-1 |
| 6.6 ResultSet | D7, D8, D27 (equal scores), D28 (volatile scores) | SEM, N2, N6; GRAMMAR, header (D3 table); SHAPES, sections 1 and 3; RT-QDRANT (`vector_search`) | `$norm.score`, `$norm.metric` | | PEP249 (`fetchmany`, `arraysize`, `rowcount`), JDBC-STMT (`setFetchSize`, `setMaxRows`), JDBC-PS (`getMetaData`) | T-RS-1 to T-RS-5 |
| 6.7 Provenance | D9, D10 (index SHA-256 on every entry) | SEM, section 1 (status definitions); CLI (`explain`) | `document.spans` (IR paths) | `construct`, `status`, `pending`, `reason`, `reference`, `calls`, `sourceSha256` | none | T-PROV-1, T-PROV-2 |
| 7 Capabilities | D10 | COV; CLI (`coverage`, `explain`) | | every field | JDBC-DMD, ODBC-INFO, ODBC-FUNC | T-CAP-1 to T-CAP-4 |
| 7.4 Driver features | D4, D6, D7, D8, D23 (what a server can stop) | SHAPES, section 3 (window rule); RT-DUCKDB (session settings) | | | JDBC-DMD (`supportsTransactions` and siblings) | T-CAP-4, T-CONN-2, T-RS-4 |
| 8.1 Diagnostic | D14 (`detail` always set) | CLI (`check`, `--json`); CONF (`diagnostics.json`) | `diagnostic`, `span` | `reason` | ODBC-DIAG, LSP (`Diagnostic`) | G3-1, G3-2, T-ERR-3 |
| 8.2 Codes | D14 | VecDSLValidator codes; COVCHK (`vecdsl.coverage.unsupported`) | | | JDBC-EX (SQLState), JDBC-NT, JDBC-T, JDBC-FNS (class 0A), ODBC-STATE, SQLSTATE-PG, SQLSTATE-DB2 | T-ERR-2 |
| 8.3 Exceptions | D14 | RT-DUCKDB (`UnsupportedFeature`); RT-DUCKDB-JAVA (`UnsupportedFeature extends UnsupportedOperationException`) | | | JDBC-EX (chain, cause, vendor code), ODBC-RULES, PEP249 (exception hierarchy) | T-ERR-1, T-ERR-2 |
| 9 Driver SPI | D1 (`compiled` always present), D2 (IR the only input), D15, D22, D26 (rule 6) | RT-DUCKDB, RT-QDRANT; GEN-QDRANT (collection metadata); CODE (`rt.unsupported`); SHAPES, section 2 (refusals) | `Method.any` (the plan's IR node) | `calls` | JDBC-DRV | T-SPI-1, T-SPI-2, T-SPI-3 |
| 10 Security | D1 (generated code, cache key), D12 | SEM, section 5 (Literals); GEN-QDRANT (`VECDSL_QDRANT_API_KEY`); GEN-DUCKDB (`$n` placeholders) | `Connection.apiKey`, `password`, `token` | `Concept Connection` (Qdrant) | | T-SEC-1 to T-SEC-4 |
| 11 Host renderings | D4, D11, D14, D16, D18 | | | | PEP249 (globals, exceptions, `threadsafety`), PY-EXC | api/ sketches compile (T-API-1); the Python core matches its sketch (T-API-2) |
| 12 Relation to JDBC, ODBC, DB-API | D1, D2, D3, D6, D16 | | | | all of the above | |
| 13 Instrumentation | D13 (amended: the recorder), D15 (toolchain events) | | | | OTEL-DB | T-INS-1 to T-INS-5 |
| 14 Deferred items | D3, D5, D7, D12, D26 (erratum) | DECISIONS.md | | | | |

## TCK checks

The corpus is the conformance seed (samples and rejected programs [CONF]), with the expected native
calls and the expected normalized results. "Every target" means the fourteen vendors with a coverage
index. Checks that need a vendor instance run at level VDBC Execute and above.

| check | asserts | level |
|---|---|---|
| G3-1 | `vecdsl check` and `prepare` load each program alone, in a resource set of its own. For every program of the corpus, every target `t` the program's `targets` list admits (every target when the list is empty) and every host, `prepare` raises if and only if `vecdsl check` reports an error, and the error diagnostics, projected as SPEC 8.1 item 1, equal the program's `diagnostics.json` byte for byte. For a target the list excludes, `prepare` raises `VC004` and nothing else: this is the one intended difference from the editor (D9). A word of the list that is not a vendor id excludes no target (`wf_targets_unknown`: the editor's error at every target, no `VC004`). | Core |
| G3-2 | For every program and every target `t`, the `VC001` warnings of `prepare` equal the `vecdsl.coverage.unsupported` warnings of `vecdsl check` for the program with `targets [t]` (construct, line, column, message). `VC002` and `VC003` warnings are VDBC-only and are reported apart (D9). | Core |
| G3-3 | For every valid program, `ir()` equals the program's `ir.json` in canonical JSON. | Core |
| T-LVL-1 | `conformance()` is CONFORMANT only for a driver whose TCK run in CI is recorded for the reported versions. | Execute |
| T-LVL-2 | At level Core, `execute` runs the pre-flight check and, for a program that passes it, raises `VC005`; a program that fails it gets the pre-flight error (T-BIND-3, T-PREP-4, T-PREP-5, and `VC001` of an unsupported construct), not `VC005`; `capabilities()` answers (D5, amended 20 November 2026). | Core |
| T-VER-1 | An IR document with a `"vecdsl-ir"` outside the core's range is refused with `VV002`. | Core |
| T-VER-2 | An installed SDK outside the driver's supported range raises `VN003` at connect. | Execute |
| T-VER-3 | The driver's supported SDK range equals the range pinned by the generated code for the same vendor and host. | Execute |
| T-REG-1 | URLs `vecdsl:<vendor>:<part>` select the driver by vendor; an unknown vendor raises `VC005`. | Core |
| T-REG-2 | A URL or options carrying a secret value raise `VN002`. | Execute |
| T-REG-3 | Installed drivers are discovered (entry points, ServiceLoader) or registered (TypeScript). | Execute |
| T-CONN-1 | `close()` on a wrapped connection leaves the vendor client usable; on an owned connection it closes it. | Execute |
| T-CONN-2 | On a wrapped client, the session settings changed equal `features().sessionSettings`. | Execute |
| T-CONN-3 | `isValid` is false after the server stops (server targets) or the client closes. | Execute |
| T-CONN-4 | Every operation on a closed connection raises `VS000`. | Execute |
| T-CONN-5 | `commit()` does nothing and `rollback()` raises `VC007` when `features().transactions` is `none` (D6). | Execute |
| T-CONN-6 | `connect`, `isValid` and `close` return within the deadlines the core owns plus 3 s whatever the vendor does: through a server that accepts and never answers, `connect` raises a transient `VN` or `VT` error, or returns and `isValid()` is false; `close()` returns (D33). | Execute |
| T-PREP-1 | A program whose `targets` excludes the connection's target is refused with `VC004`, as `vecdsl gen` refuses it. | Core |
| T-PREP-2 | `parameters()` equals the IR's parameters with each `$norm.slot` type and `hasDefault`. | Core |
| T-PREP-3 | `statements()` lists every statement in document order with label, construct id, kind and the parameters it reads. | Core |
| T-PREP-4 | A pending construct gives `VC002`; execution of its statement is refused before any vendor call. | Core |
| T-PREP-5 | With policy `deny`, a concealed construct gives `VC006` and execution of its statement is refused; with `warn`, a `VC006` warning; with `allow`, it appears in the provenance only. | Core |
| T-PREP-6 | For every generator call site that refuses a value (an `Unsupported` raised while generating a statement, emitted as `rt.unsupported(...)` in the statement's method), a program that triggers it gets a `VC003` finding at `prepare` on that statement, and execution of the statement is refused before any vendor call (D1, D10). The corpus of triggering programs grows with the vendor drivers. | Core |
| T-GEN-1 | For every sample and target, the module the core loads is byte-identical to the files `vecdsl gen --target <t> --lang <host>` writes for the program (D1). | Core |
| T-GEN-2 | A second `prepare` of a text that differs from the first only in layout hits the module cache (same IR hash) and calls no generator; a change of toolchain version, target or host misses it. An ahead-of-time module whose manifest matches is loaded without the toolchain, and one whose manifest differs in any key part is not loaded (D1, SPEC 10, item 4). | Core |
| T-TC-1 | In Python and TypeScript, the first `prepare` of a process starts exactly one toolchain process (`vecdsl serve`), and further `prepare` calls on other connections reuse it (D15). | Core |
| T-TC-2 | After the toolchain process is killed, the next `prepare` restarts it and succeeds; a `prepare` in flight when it exits raises `VI000` (D15). | Core |
| T-TC-3 | Two concurrent `prepare` calls in one process both succeed, and the instrumentation events show them served one after the other (the 0.1 serialization limit, D15). | Core |
| T-BIND-1 to T-BIND-5 | `VB001` unknown name, `VB002` wrong type for each `EParamType`, `VB003` missing value without default, `VB005` wrong vector dimension; defaults apply when unbound. | Core |
| T-BIND-6 | `env("V")` resolves through the connection's resolver; a missing variable raises `VB004`. | Execute |
| T-EXEC-1 | Each of the 36 statement classes yields the kind of SPEC 6.5 on every target where its row is native or concealed. Statements that choose records at random are compared by kind and size (`expected/README.md`, rule 7 of `tools/record_results.py`, D23). Rows with equal canonical scores are compared as a set, and a group the limit cuts (a `tieAtCut` rule) by score and count (D27). A statement of a `multiset` rule is compared as a multiset of its records, without scores or order, and one of a `multisetAtCut` rule by count, distinct keys and the fields of the recorded keys (D28). These rules, the random choices, the volatile keys of introspection values, the constraints on awaited indexes and the score grid are `vdbc-tck/volatility.json`, which a recording may not override; a statement the observation holds and the recording does not is a difference (D34). | Execute |
| T-EXEC-2 | A program with a refused statement makes no vendor call at all (counted through the instrumentation events). | Execute |
| T-EXEC-3 | A failure in statement k raises `ExecutionError` with k and the results of statements 0 to k-1. | Execute |
| T-EXEC-4 | A statement exceeding its timeout raises `VT000` with `transient` true. | Execute |
| T-EXEC-5 | `onError: continue` on a read-only program (every statement to run of kind `ROWS` or `VALUE`; `AwaitIndex` is read-only: it observes index state and changes nothing) runs every statement of a program whose statements name no declared object (in 0.1 a program that queries a collection carries its `create`, D3, and is not read-only), and reports a result or an error per position; on a program with a write, a schema change, a batch or a transaction it is refused with `VC007` in the pre-flight check (D5, amended 21 November 2026). | Execute |
| T-EXEC-6 | A statement stopped by `cancel()` raises `VT002` with `transient` true, the vendor's interrupt error, if any, as its cause; a statement of the same execution that had not started raises `VT002` too; `cancel()` on a driver whose `features().cancel` is false raises `VC007`. | Execute |
| T-EXEC-7 | Every statement of `tck_visibility` observes the statements before it: counts, hits and values equal the expected ones on every run, without `wait` in the program (D26). | Execute |
| T-EXEC-8 | A statement whose vendor call does not return within its deadline raises `VT000` with `transient` true within the deadline plus 3 s (plus 2 s for a driver whose `features().timeout` is `vendor`), whatever `features().timeout` says and with no `setTimeout` (the connection option `deadline.statementMs`), also when the server stops answering mid-call; `close()` then returns (D33). | Execute |
| T-SEM-1 | Every filtered scroll of `tck_null_rule` returns the keys Definition 7.20 gives (SEMANTICS.md section 5): a positive comparison is false on a record that lacks the field, `neq`, `not_in` and `not` are true on it; keys are compared as a set. Over 120 records under an HNSW index, a count without `exact` is the number of matching records and a search with top 100 returns 100 records, with and without a written pool of 100 on every target that maps `candidates` (R-C). On Oracle, texts of 5000 and 40000 characters are written, read back equal, compared and found by full-text search. On the targets that filter, bound or score the legs of a hybrid search in generated code, both the filter of the search and that of a leg hold, the bounds of a vector leg keep the records whose similarity lies within them, and an exact, a re-metered and a sparse leg return their nearest records (`tck_legs`). On the targets that generate keys, two equal inserts into an `auto-id` collection store four records, and each returned key is the key of the record at its position (`tck_auto_id`). | Execute |
| T-RS-1 | For every sample and target with a recorded `results.json` (`expected/README.md`), hits (keys, canonical scores to 6 fraction digits, fields) equal the recorded results; a sample VDBC refuses in the pre-flight check is reported, not compared. Statements that choose records at random are compared by kind and size (`expected/README.md`, rule 7 of `tools/record_results.py`, D23). Rows with equal canonical scores are compared as a set, and a group the limit cuts (a `tieAtCut` rule) by score and count (D27). A statement of a `multiset` rule is compared as a multiset of its records, without scores or order, and one of a `multisetAtCut` rule by count, distinct keys and the fields of the recorded keys (D28). These rules, the random choices, the volatile keys of introspection values, the constraints on awaited indexes and the score grid are `vdbc-tck/volatility.json`, which a recording may not override; a statement the observation holds and the recording does not is a difference (D34). | Execute |
| T-RS-2 | `scoreInfo()` equals the statement's `$norm.score` and `$norm.metric` in the IR. | Core |
| T-RS-3 | Groups, totals and aggregations follow the shared module's fixture (101 cases, 14 window cases [SHAPES]) on targets wired to the module. | Execute |
| T-RS-4 | `features().nativeScore` is false for every driver that does not declare it; `Hit.nativeScore` is set exactly when `prepare` requested it and the driver declares it; requesting it from a driver that declares false raises `VC007` at `prepare` (D8). | Execute |
| T-RS-5 | `columns()` of a prepared statement equals the columns of its executed result. | Execute |
| T-PROV-1 | For every statement and target, the provenance constructs equal those `vecdsl explain --target <t> --json` reports for the statement, with the same statuses. | Core |
| T-PROV-2 | Every provenance entry carries the SHA-256 of `capabilities().coverage()`. | Core |
| T-CAP-1 | `status()` equals `vecdsl coverage --json` for every row of every target (456 rows each). | Core |
| T-CAP-2 | `check(program)` equals `vecdsl explain --json` plus the per-statement verdict. | Core |
| T-CAP-3 | `coverage()` reports the index's vendor, source and `sourceSha256`. | Core |
| T-CAP-4 | `features()` values are consistent with behavior (cancel, timeout, streaming false in 0.1, nativeScore, async, windowedTotals, transactions `none` in 0.1). | Execute |
| T-ERR-1 | A vendor error keeps the vendor's message, code and exception as cause. | Execute |
| T-ERR-2 | Every raised code belongs to SPEC 8.2 and carries the `transient` flag of the table. | Core and Execute |
| T-ERR-3 | The LSP projection gives zero-based ranges and the detail code. | Core |
| T-SEC-1 | A string literal in `apiKey`, `password` or `token` gives a `VN002` warning; an `env(...)` reference gives none (D12). | Core |
| T-SEC-2 | Bound text values containing quotes, backslashes and the target's query syntax are stored and matched literally. | Execute |
| T-SEC-3 | String literals with the host language's quote and escape characters reach the generated code through the generators' quoting and execute literally (D1). | Execute |
| T-SEC-4 | No instrumentation event contains a bound value, a vector, a record or a credential; program text only with the consent flag. | Core |
| T-SPI-1 | A plan's `collections` equal the collection information the generated code passes to the runtime for the same statement (SQL texts name the collection; a `table` or `collection` argument has the plan's name, key field, vector fields and metrics). A vector field the target computes and does not store (Qdrant's sparse BM25 field over a text index) is a field of the plan that the runtime's stored vectors may lack; no other field may be missing (D23). | Execute |
| T-SPI-2 | A runtime refusal at execution surfaces as `VC003` with the runtime's message. | Execute |
| T-SPI-3 | A driver never receives a plan for a refused statement. | Execute |
| T-INS-1 | Events are emitted in the order of SPEC 13 for prepare and execute. | Core |
| T-INS-2 | With no listener registered, no event is recorded and no file is written. | Core |
| T-INS-3 | The core distribution of each host declares no dependency on an OpenTelemetry package, and importing or loading the core loads no OpenTelemetry module or class (D13). | Core |
| T-INS-4 | With the recorder on (by `VECDSL_EVENTS` and in code), every line of the file is a JSON object with `v`, `session`, `seq`, `name` and `timestamp_ns`; a prepare writes `prepare.start` and `prepare.end` with `cache`; no line contains a sentinel placed in a bound value, a literal, a URL or a credential variable; program text appears only with the flag. | Core |
| T-INS-5 | An execution writes one `statement.end` per statement run, with label, construct, kind, outcome and duration; a failing statement has outcome `failed`, the VDBC code and the vendor's error type, not its message; a refused program writes none. | Execute |
| T-HOST-1 | On a host below the minimum of SPEC 5, item 7 (Python 3.10, Node 20, Java 17), importing or loading the core fails with a message that names the minimum; `capabilities().versions().host` reports the host runtime version (D18). | Core |
| T-API-1 | The api/ sketches type-check: `mypy --strict --python-version 3.11` (Python stubs), `tsc --strict --noEmit` with TypeScript 5.9 and target ES2022 (TypeScript), `javac -Xlint:all -Werror --release 21` (Java), each with its example (D18). | none |
| T-API-2 | The Python core implements its api/ sketch: `python -m mypy.stubtest vecdsl` with `MYPYPATH=vdbc/api/python` reports no difference between the installed `vecdsl` package and the stubs `__init__.pyi`, `vdbc.pyi`, `aio.pyi` and `spi.pyi`. | Core |
