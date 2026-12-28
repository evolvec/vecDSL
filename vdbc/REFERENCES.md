# References

Sources cited by the VDBC documents. External sources were read on 19 November 2026 at the version named. Paths of
the form `vecDSL:<path>` are files of the vecDSL repository (grammar, IR, toolchain, generators) at the state of
19 November 2026, which is the state this specification was written against.

## External sources

| key | source | version | location |
|---|---|---|---|
| JDBC-PKG | Package `java.sql`, package summary (JDBC 4.3 API) | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/package-summary.html |
| JDBC-DM | `java.sql.DriverManager` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/DriverManager.html |
| JDBC-DRV | `java.sql.Driver` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Driver.html |
| JDBC-CONN | `java.sql.Connection` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html |
| JDBC-STMT | `java.sql.Statement` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Statement.html |
| JDBC-PS | `java.sql.PreparedStatement` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/PreparedStatement.html |
| JDBC-DMD | `java.sql.DatabaseMetaData` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/DatabaseMetaData.html |
| JDBC-EX | `java.sql.SQLException` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/SQLException.html |
| JDBC-NT | `java.sql.SQLNonTransientException` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/SQLNonTransientException.html |
| JDBC-T | `java.sql.SQLTransientException` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/SQLTransientException.html |
| JDBC-FNS | `java.sql.SQLFeatureNotSupportedException` | Java SE 21 | https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/SQLFeatureNotSupportedException.html |
| ODBC-DIAG | SQLGetDiagRec function | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/syntax/sqlgetdiagrec-function |
| ODBC-RULES | Diagnostic Handling Rules | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/develop-app/diagnostic-handling-rules |
| ODBC-STATE | Appendix A: ODBC Error Codes | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/appendixes/appendix-a-odbc-error-codes |
| ODBC-LEVELS | Interface Conformance Levels | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/develop-app/interface-conformance-levels |
| ODBC-FUNC | SQLGetFunctions function | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/syntax/sqlgetfunctions-function |
| ODBC-INFO | SQLGetInfo function | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/syntax/sqlgetinfo-function |
| ODBC-MORE | SQLMoreResults function | ODBC 3.x, Microsoft Learn | https://learn.microsoft.com/sql/odbc/reference/syntax/sqlmoreresults-function |
| PEP249 | PEP 249, Python Database API Specification v2.0 | status Final | https://peps.python.org/pep-0249/ |
| SQLSTATE-DB2 | SQLSTATE values and common error codes (classes an application may define) | IBM Db2 for z/OS 13 | https://www.ibm.com/docs/en/SSEPEK_13.0.0/codes/src/tpc/db2z_sqlstatevalues.html |
| SQLSTATE-PG | `src/backend/utils/errcodes.txt` (comment on implementation-defined classes) | PostgreSQL source | https://github.com/postgres/postgres/blob/master/src/backend/utils/errcodes.txt |
| LSP | Language Server Protocol, `Diagnostic` and positions | 3.17 | https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/ |
| LC-VS | LangChain `langchain_core/vectorstores/base.py` (`VectorStore`, relevance score functions, async methods) | master, reference commit 5069b326 linked from reference.langchain.com | https://github.com/langchain-ai/langchain/blob/master/libs/core/langchain_core/vectorstores/base.py |
| LI-VS | LlamaIndex `VectorStoreQueryResult` (`nodes`, `similarities`, `ids`) | llama-index-core, current reference | https://developers.llamaindex.ai/python/framework-api-reference/storage/vector_store/ |
| R2DBC | R2DBC, Reactive Relational Database Connectivity, specification | 1.0.0.RELEASE (2022-04-25) | https://r2dbc.io/spec/1.0.0.RELEASE/spec/html/ |
| OTEL-DB | OpenTelemetry semantic conventions for database client spans, attribute registry `db.*` | stable conventions, current | https://opentelemetry.io/docs/specs/semconv/db/database-spans/ |
| QDRANT-PY | Qdrant Python client documentation (sync and async clients) | qdrant-client, async since 1.6.1 | https://python-client.qdrant.tech |
| LANCEDB-PY | LanceDB Python API reference (`connect`, `connect_async`) | current reference | https://lancedb.com/documentation/python/python.html |
| DUCKDB-PY | DuckDB Python DB API ("compliant with the DB-API 2.0 specification") | DuckDB 1.5 documentation | https://duckdb.org/docs/1.5/clients/python/dbapi |
| DUCKDB-NODE | DuckDB Node API (`@duckdb/node-api`), README ("Native support for Promises") | 1.5.2-r.1 | https://cdn.jsdelivr.net/npm/@duckdb/node-api@1.5.2-r.1/README.md |
| ANTLR | ANTLR 4 README (target languages) | antlr/antlr4, current | https://github.com/antlr/antlr4 |
| XTEXT | Eclipse Xtext home page (ANTLR LL(*) parser generator, LSP support) | current | https://eclipse.dev/Xtext/ |
| PY-EP | Python Packaging User Guide, Entry points specification | current | https://packaging.python.org/en/latest/specifications/entry-points/ |
| PY-EXTRAS | Python Packaging User Guide, Dependency specifiers (extras) | current | https://packaging.python.org/en/latest/specifications/dependency-specifiers/ |
| CENTRAL-NS | Sonatype Central, Register a namespace | current | https://central.sonatype.org/register/namespace/ |
| RFC2119 | Key words for use in RFCs to Indicate Requirement Levels (BCP 14) | RFC 2119, RFC 8174 | https://www.rfc-editor.org/rfc/rfc2119 |
| PY-EXC | Python documentation, Built-in Exceptions (`ConnectionError`, `TimeoutError` are built-in exception classes) | Python 3.11 | https://docs.python.org/3.11/library/exceptions.html |
| JLINK | JEP 282: jlink: The Java Linker | Java SE 9 and later | https://openjdk.org/jeps/282 |
| APPCDS | JEP 350: Dynamic CDS Archives (`-XX:ArchiveClassesAtExit`, `-XX:SharedArchiveFile`) | Java SE 13 and later | https://openjdk.org/jeps/350 |

## vecDSL sources

| key | file | what it is cited for |
|---|---|---|
| GRAMMAR | `vecDSL:spec/VecDSL-1.0.xtext` | header (D1 to D15, canonical score table), rules Script, Parameter, Labeled, Method |
| SEM | `vecDSL:spec/SEMANTICS.md` | section 1 (program, IR, statuses), section 2 (N1 to N14), sections 3 to 7 (concepts, divergences) |
| VERS | `vecDSL:spec/VERSIONING.md` | language and IR versioned together, tools and drivers apart, patch/minor/major |
| IRS | `vecDSL:spec/ir/vecdsl-ir-1.1.schema.json` (specification 1.1; `vecdsl-ir-1.0.schema.json` is the record of 1.0) | `document`, `diagnostics`, `diagnostic`, `span`, `ParamRef`, `EnvRef`, `Parameter`, `EParamType`, `$norm` entries |
| CONF | `vecDSL:spec/conformance/` (`MANIFEST.md`, `<name>/program.vecDSL`, `ir.json`, `diagnostics.json`) | the conformance corpus; `MANIFEST.md` counts the samples and the rejected programs |
| COV | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/` (`index/<vendor>.json`, `CoverageEntry.java`, `CoverageStatus.java`, `ConstructIds.java`, `Pending.java`) | coverage index format, statuses, construct ids |
| COVCHK | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/editor/CoverageCheck.java`, `CoverageIssues.java` | the `vecdsl.coverage.unsupported` warnings shared by editor, CLI and language server |
| STMTCODE | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/editor/StatementCode.java` | class comment: the generators read their selection from system properties, so every generation in one JVM runs under one lock |
| CLI | `vecDSL:vecdsl-cli/README.md` | `check`, `explain`, `ir`, `coverage`, `gen`, `version`, exit statuses |
| LSPSRV | `vecDSL:vecdsl-lsp/README.md` | diagnostics pushed by the language server, `vecdsl/generate`, JSON-RPC over standard streams ("Command line"), the `preview_sweep.py` run (9282 requests, 0 errors, 111 s) |
| SHAPES | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/common/shapes/README.md` | candidate and result shapes, pipeline, window rule, refusals |
| CODE | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/code/Code.java`, `duckdb/DuckdbPython.java` line 128, `qdrant/QdrantStatements.xtend` lines 206 to 219 | how a generator turns an `Unsupported` into a run-time `rt.unsupported(...)` call per statement |
| RT-DUCKDB | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/python/vecdsl_duckdb_runtime.py` | `Client` (session settings, extensions), `UnsupportedFeature`, `query`, `change`, `transaction` |
| RT-QDRANT | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/qdrant/python/vecdsl_qdrant_runtime.py` | `Client = QdrantClient`, `connect`, `similarity`, `vector_search` |
| RT-DUCKDB-TS | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/typescript/vecdslDuckdbRuntime.ts` | the TypeScript runtime: exported `async` functions (`connect`, `query`, `change`, `transaction`) |
| RT-DUCKDB-JAVA | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/java/DuckdbRuntime.java.template` | `UnsupportedFeature extends UnsupportedOperationException` |
| GENPROPS | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/<vendor>/<vendor>.properties` (fourteen files) | the pinned host versions: `python.min`, `java.release`, `typescript.version`, `types.node.version`, `node.min`, SDK packages and ranges |
| GEN-TSCONFIG | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/typescript/tsconfig.json`, `qdrant/typescript/tsconfig.json` | `target: ES2022`, `lib: [ES2022]`, `types: [node]`, `strict: true` of the generated TypeScript projects |
| GEN-PKG | `vecDSL:org.ftn.vecDSL.tests/generated/duckdb/typescript/package.json` and `<vendor>/<Vendor>TypeScript.java` (the `engines` line) | `engines.node` is `>=<node.min>` of the vendor's properties; `typescript ~5.9.3`, `@types/node ^22.20.5` |
| GEN-DUCKDB | `vecDSL:org.ftn.vecDSL.tests/generated/duckdb/python/product_catalog.py` and `run-python.txt` | generated module of the duckdb demo sample and its recorded output |
| GEN-QDRANT | `vecDSL:org.ftn.vecDSL.tests/generated/qdrant/python/product_catalog.py` | generated module of the qdrant demo sample |
| SPIKE | a measurement record that is not published | native-image spike of vecdsl-cli, 19 to 20 November 2026: jar, jlink, CDS and AppCDS measurements; the unrun native build |
| MAP-DUCKDB | `vecDSL:org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/MAPPING.md` | note 8 (transactions) |
