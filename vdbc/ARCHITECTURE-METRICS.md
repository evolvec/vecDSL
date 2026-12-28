# VDBC architecture metrics: driver thinness and architecture conformance

A record of 1 December 2026, when 38 of the 42 drivers existed. The runtimes have grown since, and all 42 drivers are in
the repository. One command from the repository root prints the tables of the current tree:

```
python tools/architecture/check.py --metrics
```

The definitions are D38's and `tools/architecture/archcheck/metrics.py`'s.

## Definitions

- **Hand-written lines**: non-blank lines that hold code after comments (and Python docstrings) are removed, in the
  driver's own files: Python `src/vecdsl_driver_<vendor>/`, TypeScript `src/`, Java the driver's package without its
  `runtime` subpackage.
- **Runtime lines**: the same count for the generated runtime the driver ships byte for byte (Python
  `vecdsl_<vendor>_runtime.py` and `vecdsl_shapes.py`, TypeScript `runtime/`, Java `runtime/`).
- **Share generated**: runtime lines / (runtime lines + hand-written lines).
- **CC**: McCabe's cyclomatic complexity per function, 1 plus its decisions (Python: if, elif, loops, except, boolean
  operands, conditional expressions, comprehension clauses, assert, match cases; TypeScript and Java: if, for, while,
  case, catch, &&, ||, ??, the conditional operator). CC total sums the driver's functions, CC max is its most complex one.
- **Duplication**: the share of the driver's normalized lines (comments removed, whitespace collapsed, lines without a
  letter or digit dropped, the vendor's name replaced by VENDOR) that lie in a window of six consecutive lines also
  found in another driver of the same host. **Lines unique in the host** are the normalized lines outside every such
  window: an estimate of the vendor-specific code.
- **Outliers**: Tukey's fences per host (below Q1 - 1.5 IQR or above Q3 + 1.5 IQR) on hand-written lines and CC total.

The TypeScript and Java function boundaries and complexities are found on masked source, not on a syntax tree. They
were checked against the TypeScript 6.0.2 compiler's tree and javac 21's tree on all 58 hand-written files of the 24
TypeScript and Java drivers: the most complex function agrees in 58 of 58 files, the function count in 56, the total in
55, and the sum of all totals differs by 0.08 %. Python uses its
own syntax tree.

## The table

> Re-measured on 6 December 2026 after D40 (the SPI's child kind, the drivers' own
> versions), with `python tools/architecture/check.py --metrics`; the sections below the tables cite the
> measurement of 1 December.

| vendor | host | placed | hand-written lines | runtime lines | share generated | functions | CC total | CC max (function) | duplication | lines unique in the host |
|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|
| chroma | python | yes | 239 | 500 | 67.7% | 24 | 129 | 23 (__init__.py:translate) | 44.4% | 133 |
| chroma | typescript | yes | 430 | 836 | 66.0% | 36 | 173 | 20 (index.ts:hits) | 54.6% | 159 |
| chroma | java | yes | 722 | 976 | 57.5% | 46 | 230 | 34 (ChromaDriver.java:translate) | 63.6% | 206 |
| duckdb | python | yes | 177 | 183 | 50.8% | 16 | 84 | 21 (__init__.py:_hits) | 42.4% | 102 |
| duckdb | typescript | yes | 331 | 226 | 40.6% | 31 | 129 | 19 (index.ts:hits) | 47.7% | 138 |
| duckdb | java | yes | 705 | 418 | 37.2% | 51 | 224 | 23 (Raw.java:hits) | 62.9% | 205 |
| elasticsearch | python | yes | 200 | 425 | 68.0% | 20 | 114 | 21 (__init__.py:_hits) | 66.5% | 67 |
| elasticsearch | typescript | yes | 391 | 613 | 61.1% | 33 | 175 | 26 (index.ts:translate) | 67.4% | 103 |
| elasticsearch | java | yes | 721 | 951 | 56.9% | 41 | 224 | 37 (ElasticsearchDriver.java:translate) | 70.9% | 166 |
| lancedb | python | yes | 122 | 807 | 86.9% | 14 | 66 | 20 (__init__.py:_hits) | 74.6% | 31 |
| lancedb | typescript | yes | 274 | 1113 | 80.2% | 29 | 103 | 18 (index.ts:hits) | 58.0% | 92 |
| lancedb | java | yes | 507 | 1727 | 77.3% | 37 | 152 | 23 (Raw.java:hits) | 48.5% | 207 |
| milvus | python | yes | 214 | 609 | 74.0% | 21 | 114 | 26 (__init__.py:translate) | 37.9% | 133 |
| milvus | typescript | yes | 338 | 854 | 71.6% | 31 | 161 | 35 (index.ts:translate) | 57.1% | 117 |
| milvus | java | yes | 720 | 1319 | 64.7% | 46 | 229 | 33 (MilvusDriver.java:translate) | 64.9% | 197 |
| mongodb | python | yes | 232 | 1173 | 83.5% | 18 | 120 | 30 (__init__.py:translate) | 40.7% | 137 |
| mongodb | typescript | yes | 474 | 1438 | 75.2% | 33 | 201 | 33 (index.ts:translate) | 40.7% | 226 |
| mongodb | java | yes | 772 | 1974 | 71.9% | 44 | 251 | 38 (MongodbDriver.java:translate) | 52.8% | 287 |
| opensearch | python | yes | 205 | 1089 | 84.2% | 20 | 120 | 21 (__init__.py:translate) | 68.8% | 64 |
| opensearch | typescript | yes | 395 | 1386 | 77.8% | 33 | 172 | 24 (index.ts:translate) | 61.4% | 123 |
| opensearch | java | yes | 733 | 1868 | 71.8% | 43 | 233 | 38 (OpenSearchDriver.java:translate) | 72.4% | 160 |
| oracledb | python | yes | 257 | 195 | 43.1% | 22 | 123 | 21 (__init__.py:_hits) | 32.3% | 174 |
| oracledb | typescript | yes | 448 | 221 | 33.0% | 36 | 182 | 22 (index.ts:translate) | 43.0% | 207 |
| oracledb | java | yes | 798 | 478 | 37.5% | 58 | 252 | 22 (Raw.java:hits) | 50.0% | 316 |
| pgvector | python | yes | 187 | 155 | 45.3% | 15 | 86 | 21 (__init__.py:_hits) | 38.5% | 115 |
| pgvector | typescript | yes | 522 | 203 | 28.0% | 42 | 194 | 24 (index.ts:translate) | 32.9% | 281 |
| pgvector | java | yes | 908 | 417 | 31.5% | 66 | 269 | 23 (Raw.java:hits) | 56.0% | 313 |
| pinecone | python | yes | 241 | 944 | 79.7% | 20 | 127 | 21 (__init__.py:translate) | 46.5% | 129 |
| pinecone | typescript | yes | 427 | 1396 | 76.6% | 32 | 191 | 31 (index.ts:translate) | 47.8% | 180 |
| pinecone | java | yes | 622 | 1614 | 72.2% | 43 | 201 | 28 (PineconeDriver.java:translate) | 59.6% | 198 |
| qdrant | python | yes | 188 | 780 | 80.6% | 19 | 108 | 21 (__init__.py:translate) | 47.9% | 98 |
| qdrant | typescript | yes | 359 | 1055 | 74.6% | 31 | 160 | 20 (index.ts:translate) | 62.3% | 109 |
| qdrant | java | yes | 722 | 1954 | 73.0% | 42 | 233 | 34 (QdrantDriver.java:translate) | 71.5% | 162 |
| redis | python | yes | 222 | 668 | 75.1% | 19 | 123 | 26 (__init__.py:translate) | 39.6% | 134 |
| redis | typescript | yes | 387 | 1037 | 72.8% | 32 | 168 | 25 (index.ts:translate) | 49.5% | 157 |
| redis | java | yes | 706 | 1311 | 65.0% | 41 | 220 | 25 (RedisDriver.java:translate) | 60.6% | 217 |
| vespa | python | yes | 229 | 779 | 77.3% | 20 | 128 | 21 (__init__.py:_hits) | 35.4% | 148 |
| vespa | typescript | yes | 386 | 1234 | 76.2% | 30 | 180 | 20 (index.ts:translate) | 40.4% | 189 |
| vespa | java | yes | 696 | 1466 | 67.8% | 51 | 236 | 26 (VespaDriver.java:translate) | 55.0% | 243 |
| weaviate | python | yes | 209 | 811 | 79.5% | 18 | 119 | 27 (__init__.py:translate) | 50.7% | 103 |
| weaviate | typescript | yes | 398 | 974 | 71.0% | 33 | 191 | 33 (index.ts:translate) | 58.5% | 134 |
| weaviate | java | yes | 848 | 1905 | 69.2% | 54 | 280 | 45 (WeaviateDriver.java:translate) | 54.6% | 302 |

| host | drivers | hand-written lines median (IQR) | runtime lines median | share generated median | CC max median | duplication median | lines unique in the host, median | outliers (Tukey) |
|---|---:|---|---:|---:|---:|---:|---:|---|
| python | 14 | 212 (191 to 231) | 724 | 76.2% | 21 | 43.4% | 122 | python/duckdb, python/lancedb, python/pgvector |
| typescript | 14 | 393 (366 to 429) | 1006 | 72.2% | 24 | 52.0% | 148 | typescript/lancedb |
| java | 14 | 722 (705 to 762) | 1392 | 66.4% | 30 | 60.1% | 206 | java/lancedb, java/pgvector, java/weaviate |

Fourteen vendors times three hosts are 42 cells; 38 drivers existed on that day, 30 placed and 8 unplaced. TypeScript and Java
had no Oracle Database and no Pinecone driver yet.
The TypeScript Oracle and Pinecone drivers came on 6 December 2026; their two rows were
measured then with the same command, and the other rows and the host table above on 1 December
(with all fourteen TypeScript drivers the TypeScript line reads 14 drivers, 390 (363 to 426) lines, outlier
typescript/lancedb).

## What the numbers support

1. **The code that maps vecDSL to vendor calls is the generated code (D1).** In all 38 drivers `execute` calls
   `plan.compiled`, and in the 30 placed drivers every shipped runtime file is one the host's sync tool compares with
   the generator's output (ARCH-COMPILED, ARCH-RUNTIME-SYNC: no finding). Over all 38 drivers 35,465 runtime lines stand
   against 16,545 hand-written lines: 68 % of what a driver ships is generated (median per driver: Python 75 %,
   TypeScript 72 %, Java 65 %).
2. **The driver is small next to its runtime, and the absence of an SDK does not make it larger.** The drivers without a
   vendor SDK (Vespa in all hosts, Chroma in Java, both over the JDK's or the platform's HTTP client) are not outliers:
   Java Vespa 715 and Java Chroma 741 hand-written lines against a Java median of 740. The HTTP calls live in the
   generated runtime (Java Vespa 1,357 runtime lines, Java Chroma 976), not in the driver.
3. **The rules hold where the check can see them.** No driver imports the toolchain, the parser or the validator,
   starts a process, declares a toolchain dependency, reads a plan field outside the SPI, logs, prints, creates a pool,
   reads a secret from an option, or calls refresh, flush or a wait of its own (no finding for ARCH-PROCESS,
   ARCH-MANIFEST, ARCH-PLAN, ARCH-LOG, ARCH-POOL, ARCH-SECRET, ARCH-VISIBILITY). The constructs the check reports are
   listed with their reason in `tools/architecture/exceptions.json`: 56 permitted by D38, 94 open items.
4. **The cores carry no vendor-specific behavior that the source shows.** The code of the three cores holds no vendor
   id and no vendor SDK name outside comments; the 18 comparisons on a value named vendor or target are registry,
   coverage-index and cache-key lookups or absence tests (`tools/architecture/core-vendors.json`).
5. **Where a driver's own logic is.** In all 38 drivers the most complex function is `translate` (vendor errors to
   VDBC codes) or the hit adaptation (`hits`, `_hits`, `Raw.hits`): the two obligations the SPI leaves to the driver.

## What the numbers do not support

1. **"Thin" in absolute size, in every host.** The median driver has 210 hand-written lines in Python, 386 in TypeScript
   and 740 in Java. A large part is copied: 43 % (Python), 55 % (TypeScript) and 63 % (Java) of a median driver's lines
   lie in windows shared with another driver of its host. The vendor-specific estimate (lines unique in the host) is
   122, 142 and 208. The difference is boilerplate the hosts' SPI toolkits do not offer:
   the SDK version lookup and the tilde range in TypeScript (11 and 9 identical copies), the kind table, the version
   range, the reflective adoption of a runtime client and the float conversion in Java (11 or 12 identical copies), the
   result adaptation in all three hosts.
2. **Lines across hosts.** A Java line is not a Python line. Compare drivers within a host; across hosts compare shares
   (share generated, duplication), not counts.
3. **Effort or quality.** Lines and complexity say how much code a reviewer reads, not how hard it was to write or how
   correct it is. `translate` is long and branchy by nature: it is a table of vendor errors.
4. **The rules that are not static.** Rule 1 (the semantics of SEMANTICS.md) and rule 2 (a runtime refusal raised as
   VC003) are behavior: the TCK checks them, this check does not. The checks are heuristics on masked source: a retry
   written as recursion, an import through a computed string or a log through a variable alias are not seen. They are
   tested against real and synthetic violations (`tools/architecture/tests`), not proven complete.
5. **Unplaced drivers.** The eight unplaced drivers are measured as shipped; the merge session may change them. Their
   budget entries hold the shipped values.

## Outliers, explained from the vendor

| driver | measure | why |
|---|---|---|
| python/lancedb | low lines (121), low CC | an embedded engine: one URL form, no network, no authentication, few error kinds; 31 lines unique in the host |
| python/duckdb, python/pgvector | low CC total (84, 86) | SQL engines: errors carry SQLSTATE or a typed class, so `translate` is short; the cancellation watch is the core's `_driver.Watch` |
| typescript/lancedb, java/lancedb | low lines (271, 526) | embedded, as in Python; the Java driver has no `Adopt.java` |
| typescript/pgvector | high lines (519) | the cancellation watch of the driver's own (a second connection sends `pg_cancel_backend`, repeated until the statement stops), ROLLBACK after a stop, a wrapped `pg.Pool` lending one client per session |
| java/pgvector | high lines (927) | the same cancellation watch as a thread, a tracker of the runtime's open JDBC statements, a table of connections per database for programs that name several |
| java/weaviate | high lines (867), CC max 45 | two transports (REST and gRPC) whose errors `translate` maps from two families (HTTP status and gRPC status), and a client subclass that records its endpoint for each generated runtime class |

## Budgets

`tools/architecture/budget.json` holds, per driver, the measured lines plus 10 % (rounded up to ten) and the measured
most complex function plus 3, and per host the ceilings of a new driver (the upper fences of the table above: Python
290 lines and 31, TypeScript 481 and 39, Java 817 and 56). CI fails when a driver exceeds its entry (D38).
