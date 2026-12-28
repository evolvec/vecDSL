# Expected values

Every file here except `results.json` files is written by `tools/record_expected.py` from the vecDSL toolchain
(vecdsl-cli), and `run_tck.py --check-expected --jar <jar>` proves that the toolchain still writes each of them byte for
byte. Do not edit them by hand: change the toolchain or the corpus, then record again.

```
python vdbc-tck/tools/record_expected.py --jar vecdsl-cli/target/vecdsl-cli.jar
```

The corpus is `spec/conformance/`: the valid programs (a program, its IR and an empty diagnostics document) and the
rejected programs (a program and its diagnostics document). The kit points to those files and never copies them. The
targets are the fourteen vendor ids with a coverage index.

## Layout

| file | content | written from | used by |
|---|---|---|---|
| `<program>/program.json` | pointers to `program.vecDSL`, `ir.json` (null for a rejected program) and `diagnostics.json` in `spec/conformance/<program>/`; the program's `targets` list; the IR hash of `ir.json` | the corpus | G3-1, G3-3, T-PREP-2, T-PREP-3, T-RS-2 |
| `<sample>/<target>/check.json` | `vecdsl check` of the sample with its targets line replaced by `targets [ <target> ]`: the error diagnostics of `check --json` and the warnings of the text output (severity, code, message, line, column) | `vecdsl check --json -o`, `vecdsl check` | G3-1, G3-2 |
| `<sample>/<target>/explain.json` | the projection of `vecdsl explain <program> --target <target> --json`: per statement its label, construct id, line and the constructs it uses as `[construct, status]`, or `[construct, status, "pending"]` for a row whose generation is pending | `vecdsl explain --json` | T-PROV-1, T-CAP-2, T-PREP-3 |
| `coverage/<target>.json` | `vecdsl coverage --target <target> --json`: every coverage row of the target | `vecdsl coverage --json` | T-CAP-1 |
| `coverage/summary.json` | `vecdsl coverage --json`: rows per status for every target, pending rows counted apart | `vecdsl coverage --json` | T-CAP-3 |
| `coverage/index.json` | vendor, source path, `sourceSha256` and row count of each `index/<vendor>.json` of the runtime bundle | the index files | T-CAP-3, T-PROV-2 |
| `<sample>/<target>/results.json` | the normalized results of the sample's generated program run against the vendor (below) | recorded, reviewed, then frozen | T-RS-1, T-EXEC-1 |

Notes on the recorded files:

1. **Targets line.** A sample's targets line is replaced in place, so line numbers do not move; a sample without one
   gets the clause at the end of its `script` line. Since specification 1.1 `duckdb` is a vendor
   id like the other thirteen: the duckdb `check.json` files are recorded with `targets [ duckdb ]` and carry its
   coverage warnings, and G3-2 runs for duckdb. (Under vecDSL 1.0 the line was removed for duckdb and G3-2 skipped it.)
   The recorder of `results.json` (`tools/record_results.py`) still removes the line for duckdb; the recorded files say
   so in their `prepare` step (`"targets": null`).
2. **Explain projection.** The per-row fields that `explain --json` repeats for every use of a construct (calls per
   language, reason, reference) are those of `coverage/<target>.json` for the same row, so the projection keeps the
   construct, its status and the pending flag. A row whose id differs from the construct would be kept as a fourth
   element; none does in this corpus.
3. **IR hash.** SHA-256 hex of the canonical JSON of the `program` member of `ir.json`: keys sorted by code point, no
   whitespace, UTF-8, numbers in the form of SEMANTICS.md N14. The kit computes it from the IR file; `prepare` must
   report the same value (G3-3).
4. **Comparison.** G3-1 compares the projected errors of `prepare` with `diagnostics.json` in order. G3-2 compares the
   `VC001` warnings with the `vecdsl.coverage.unsupported` warnings of `check.json` as sets of (line, column, code,
   message). T-PROV-1 compares statements in order and the constructs of each statement as sets.

## results.json

The expected results of an Execute-level sample run. They are recorded by running the generated program of the sample
standalone (its `run`) against the vendor (`tools/record_results.py`, interface below), reviewed once by the language
designer, then frozen. VDBC must reproduce them through the API: `prepare` the sample, `execute` it with the
parameters' defaults, and normalize each statement's result as below.

A sample is recorded for a target when no statement other than its connection statement has a refusal finding there. The
files name the run that made them: `recorded` holds the host, the versions of the toolchain, the SDK and the server, and
the date. The server targets run against the images of the generated docker-compose files (`recorded.engine` `server`).

Server targets (Qdrant, pgvector) differ from the embedded ones in three ways. The `connect` step is
`{"op": "connect", "url": "{connection}"}`, so a case runs against the server of the TCK run's `--url`, and
`connection` keeps the URL of the recording. `recorded.engine` names what ran the program (`server` for the committed
files), and `recorded.server` is the server's version string as the recorder read it (`Qdrant 1.20.0`; for PostgreSQL
the `version()` text and the pgvector extension's version). A statement that chooses records at random (a `sample`
without `method first`, a `distance-matrix`) on a server target or on LanceDB has `size` (the number of rows, or of
the value's items) instead of `rows` or `value`, and the runner compares its kind and size, and for a sample that no
record repeats (`tools/record_results.py`, rule 7; which statements and targets: `vdbc-tck/volatility.json`, section
"Volatility (D34)" below).

| key | content |
|---|---|
| `format` | `vdbc-tck results 1` |
| `sample`, `target` | the sample and the target |
| `recorded` | how the file was made: `host` (the host whose generated program ran), `toolchain` (vecdsl-cli version), `irHash` (of the sample), `sdk` (`package`, `version`), `server` (server version, or null for an embedded target), `engine` (server targets: what ran the program), `date`, `reviewed` (false until the review, then true) |
| `connection` | the URL the recorder used, without secrets (`{tmp}` kept as written) |
| `steps` | the steps the runner sends for the case (ADAPTER.md): `fixture` when the program reads files of the generator's `environment/` folder, `connect` with the recorded URL (`{tmp}` for a fresh folder of the case), `prepare` with `targets` (the targets line of the case, null for duckdb), `execute` |
| `statements` | one entry per statement in document order (below) |

| key of a statement entry | content |
|---|---|
| `index`, `label` | position and label |
| `construct` | the statement's construct id, `Method <Class>` |
| `kind` | `ROWS`, `COUNT`, `VALUE`, `DONE`, `BATCH` or `SKIPPED` (SPEC 6.5) |
| `size` | instead of `rows` or `value`, for a statement a random rule of `vdbc-tck/volatility.json` selects (a sample or a distance matrix on a server target or on LanceDB): the number of rows or items |
| `rows` | for `ROWS`: the hits in result order, each `{"key", "score", "fields"}`; `score` is the canonical similarity as a string rounded to 6 fraction digits from its exact binary value, half to even (`0.977841`), or null for statements without a score; `fields` holds the output fields by name, nested values as objects |
| `keyField` | for `ROWS`: the name of the primary key field |
| `count`, `counts` | for `COUNT`: the primary count and every named count the target reports |
| `value` | for `VALUE`: the JSON value |
| `applied` | for `DONE`: true, false, or null when the target does not report it |
| `results` | for `BATCH`: the entries of the contained queries or steps, in this form |
| `reason` | for `SKIPPED`: the reason |
| `provenance` | the constructs the statement used, `[construct, status]` (the form of `explain.json`) |

Rounding to six digits from the exact binary value is the same operation in every host: Python
`Decimal(score).quantize(Decimal("0.000001"), ROUND_HALF_EVEN)`, Java
`new BigDecimal(score).setScale(6, RoundingMode.HALF_EVEN).toPlainString()`, and in TypeScript a decimal library
given the exact value of the double.

A statement entry carries nothing else. The runner refuses a recording that relaxes its own comparison (`random`,
`tieAtCut`, `scoreVolatile`, `volatileCut`, or the text `"<volatile>"` as a value): that belongs in the model below.

### Volatility (D34)

`vdbc-tck/volatility.json` (schema `vdbc-tck/volatility.schema.json`, reader `tcklib/volatility.py`) is the one place
where an observation may differ from its recording. The runner (`tcklib/compare.py`) and the recorder
(`tools/record_results.py`) read the same file; the recordings hold values only. Its sections:

| section | what it relaxes or requires | entries |
|---|---|---|
| `scores` | the score grid: 6 fraction digits from the exact binary value, half to even, compared as equal text (no window); why six, in the file | one |
| `random` | statements compared by kind and size (and distinct keys for a sample), selected by the IR node and the target, never by the recording | sample without `method first`, distance matrix; 13 targets |
| `describe` | keys of a describe or an await index left out on both sides (`ignore`, `ignoreBeside`), statistics elements reduced to `docs.count` (`keepOnly`), lists of names compared as sets (`unordered`) | Milvus, Elasticsearch and OpenSearch, Redis |
| `constraints` | what the observed value must satisfy whatever the comparison leaves out | an awaited Milvus index is finished with nothing pending; an awaited Redis index is ready at 100 percent |
| `statements` | named statements compared as a multiset (D28 `multiset`, `multisetAtCut`) or with their last group of equal scores cut by the limit (D27 `tieAtCut`) | MongoDB `mongodb_full` `hotWords`, `coarseNearest`, `hybridRrf` |
| `pins` | host-dependent engine settings that a run must set | Qdrant `DEFAULT_SEGMENT_NUMBER=8` |
| `servers` | the server version each target was recorded against, and the CI image of it | 12 server targets |

The equal-score rule of D27 (rows of equal canonical score compared as a multiset) holds for every target and needs no
entry. D31's views (`tcklib/introspection.py`) are applied first on the targets they map (Milvus) and are not part of
the model; the model's `constraints` are checked on those targets too.

To add an exception: put the entry in `volatility.json` with `why` and `evidence` (the differing runs), run
`python -m pytest -q vdbc-tck/tcklib/tests` (the file is validated, its statement rules must name a recorded statement
with rows, a recorded `size` must go with a random rule), and record the decision. `record_results.py --repeat` adds
`tieAtCut` rules itself, with its run files as evidence. A rule whose statement moved (another index or label after a
new recording) fails the tests until it is moved or dropped.

### Example

Hand-written for the duckdb sample `duckdb_demo` to show the form; the values are illustrative, not recorded. Four of
its fourteen statements are shown.

```json
{
  "format": "vdbc-tck results 1",
  "sample": "duckdb_demo",
  "target": "duckdb",
  "recorded": {"host": "python", "toolchain": "0.1.0", "irHash": "98f67e8e11711366216dc217b25af9d0657818ac49e4f6a0fa4e994093fcd442", "sdk": {"package": "duckdb", "version": "2.0.0"}, "server": null, "date": null, "reviewed": false},
  "connection": "vecdsl:duckdb::memory:",
  "steps": [{"op": "prepare"}, {"op": "execute"}],
  "statements": [
    {"index": 0, "label": "connectLocal", "construct": "Method Create", "kind": "SKIPPED", "reason": "connection statements are not executed under VDBC", "provenance": [["Method Create", "native"], ["Create.name", "not-applicable"], ["Create.definition", "native"], ["Concept Connection", "native"]]},
    {"index": 3, "label": "seed", "construct": "Method Insert", "kind": "COUNT", "count": 4, "counts": {"insert_count": 4}, "provenance": [["Method Insert", "native"], ["Insert.name", "not-applicable"], ["Insert.collection", "native"], ["Insert.source", "native"], ["Insert.waitForPersistence", "concealed"]]},
    {
      "index": 4,
      "label": "similar",
      "construct": "Method VectorSearch",
      "kind": "ROWS",
      "keyField": "id",
      "rows": [
        {"key": 1, "score": "1.000000", "fields": {"title": "Milvus in action: vector database design", "category": "books", "price": 39.5}},
        {"key": 2, "score": "0.977841", "fields": {"title": "Approximate nearest neighbour search", "category": "books", "price": 52.0}},
        {"key": 4, "score": "0.754831", "fields": {"title": "Graph databases explained", "category": "books", "price": 28.0}}
      ],
      "provenance": [["Method VectorSearch", "native"], ["VectorSearch.name", "not-applicable"], ["VectorSearch.collection", "native"], ["VectorSearch.topK", "native"], ["VectorSearch.input", "native"], ["VectorSearch.vectorField", "native"], ["VectorSearch.scoreForm", "concealed"], ["VectorSearch.bounds", "concealed"], ["VectorSearch.output", "native"], ["VectorSearch.filter", "native"]]
    },
    {"index": 8, "label": "cheapBooks", "construct": "Method Count", "kind": "VALUE", "value": 2, "provenance": [["Method Count", "native"], ["Count.name", "not-applicable"], ["Count.collection", "native"], ["Count.filter", "native"]]}
  ]
}
```

### Recorder interface

`tools/record_results.py --sample <sample> --target <target> --host python|typescript|java --url <connection URL>
[--out <folder>]` generates the sample for the target and host with `vecdsl gen`, runs the generated module's `run`
against the instance the URL names, normalizes each statement's return value to the entry form above, and writes
`<out>/<sample>/<target>/results.json` with `reviewed: false`. The rules the
recorder applies are in its docstring. `run_tck.py --check-expected` leaves these files out (they are not the
toolchain's).

### Introspection statements (D31)

The value of a `describe` (`Method Describe`) and of an `await index` (`Method AwaitIndex`) is the server's own
description of the object, in the shape of the host's SDK. For a target with a mapping in `tcklib/introspection.py`
(Milvus) such a statement is compared by its `kind` and by the view of its `value`: the keys the program names (an
index's name, field, type, metric and declared parameters; a collection's name, description, fields, functions,
aliases and time to live; the row count of its statistics). A key the observing host does not report is not a
difference; the names are always required. Other targets, and values the mapping does not recognize, are compared as
the recording holds them, with rule 8 of the recorder (`stable_describe`, the `describe` section of
`vdbc-tck/volatility.json` since D34).

### Introspection statements in the canonical form (D32)

The Milvus runtimes return `describe` and `await index` in the canonical form:
the keys of SPEC 9.3 and the SDK's answer in `vendor`. `python vdbc-tck/tools/rederive_d32.py` derives the
recording `milvus_full/milvus/results.json`: it applies the shipped Python runtime's `index_view` and
`describe_view` to the recorded answer, which becomes `vendor` (statements 15, 16 and 37; `--check` proves it is
current). The TCK compares such a value by its canonical keys, `vendor` aside, and fails a value that holds the text of
an object (`vdbc-tck/tools/check_introspection_values.py`).
