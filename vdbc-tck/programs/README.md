# Programs for the Core checks

Programs for the Core checks that the conformance corpus of `spec/conformance/` does not cover. Each folder is named
after its check and holds the program (or programs), an `expected.json` written by hand, and one `<program>.check.json`
per program written by `tools/record_expected.py` (`vecdsl check` of the program as written). `run_tck.py
--check-expected` proves that every `.check.json` and IR document is still what the toolchain writes.

Every program passes `vecdsl check` with no error and no warning: the condition each check tests is one that `prepare`,
`bind` or `execute` finds, not one the editor finds. T-LVL-2 uses the corpus sample `duckdb_demo` and `vc001.vecDSL`;
T-REG-1 needs no program.

| folder | check | target | expected code | statement | `vecdsl check` |
|---|---|---|---|---|---|
| `T-BIND-1` | T-BIND-1 unknown name | duckdb | VB001 at `bind` | none | passes |
| `T-BIND-2` | T-BIND-2 wrong type, one case per `EParamType` (and one accepted value each) | duckdb | VB002 at `bind` | none | passes |
| `T-BIND-3` | T-BIND-3 missing value without default | duckdb | VB003 at `execute` | `similar` | passes |
| `T-BIND-4` | T-BIND-4 wrong vector dimension (3 and 5 elements for a field of dimension 4) | duckdb | VB005 at `bind` | `similar` | passes |
| `T-BIND-5` | T-BIND-5 defaults applied when unbound | duckdb | none (effective values) | `similar`, `keywords` | passes |
| `T-PREP-1` | T-PREP-1 excluded target (`targets [ qdrant ]` prepared for milvus) | milvus | VC004 at `prepare` | none | passes |
| `T-PREP-4` | T-PREP-4 pending construct (`Snapshot.scope` on Qdrant; no shipped row is pending, so `tools/pending_fixture.py` marks it so in a synthetic index) | qdrant | VC002 warning, VC002 at `execute` | `grouped` | passes |
| `T-PREP-5` | T-PREP-5 concealed construct (`VectorSearch.bounds` on DuckDB) under `deny`, `warn`, `allow` and the default | duckdb | VC006 | `similar` | passes |
| `T-SEC-1` | T-SEC-1 string literals in `api-key`, `password`, `token` (`literal.vecDSL`) and the `env(...)` form (`env.vecDSL`) | duckdb | VN002 warning, three and none | `connectRemote` | both pass |
| `T-VER-1` | T-VER-1 IR documents with `"vecdsl-ir"` 2.0 and 0.9 (outside `>=1.0,<2.0`) and 1.0 | duckdb | VV002 at `prepareIr` | none | `program.vecDSL` passes; the IR documents are not programs |
| `T-LVL-2` | T-LVL-2 `execute` at level Core, `capabilities()` | duckdb | VC005 at `execute` | none | (corpus sample) |
| `T-LVL-2` | T-LVL-2 an unsupported construct before `VC005` (`vc001.vecDSL`: a field limit on LanceDB, row `FieldLimit` unsupported) | lancedb | VC001 warning, VC001 at `execute` | `createProducts` | passes (no `targets` line; with `targets [ lancedb ]` the editor warns) |
| `T-REG-1` | T-REG-1 a URL with an unknown vendor | none | VC005 at `connect` | none | (no program) |

## expected.json

| key | content |
|---|---|
| `check`, `level`, `code` | the check id, its level, the VDBC code the check is about (null for T-BIND-5) |
| `about` | what the folder tests |
| `program`, `target`, `connection` | the program (repository path), the target and the connection of every case, unless a case overrides them |
| `irVersions` | T-VER-1 only: the `"vecdsl-ir"` values of the IR documents `record_expected.py` writes |
| `cases` | `{"case", "steps", "expect"}`; `steps` as in ADAPTER.md; `expect` lists, per step index, what must hold |

| key of an `expect` item | meaning |
|---|---|
| `step` | the index of the step |
| `ok` | the step completes |
| `raises` | the step raises this code; with `statement` (a label) the error names that statement, with `parameter` that parameter, with `onlyError` no other error diagnostic is present; a null `statement` is not compared |
| `diagnosticsInclude`, `diagnosticsExclude` | diagnostics of the step that must, or must not, match each pattern (every key of the pattern compared; `statement` by label) |
| `count` | the number of diagnostics per code |
| `bindings` | the effective values a `bindings` step reports |
| `provenanceInclude` | provenance entries (statement label, construct, status) that must be present |
| `capabilities` | fields a `capabilities` step reports |

## Readings the kit takes

1. **Pre-flight before VC005.** T-BIND-3, T-PREP-4 and T-PREP-5 expect the pre-flight refusal (`VB003`, `VC002`,
   `VC006`) from `execute` at level Core, where execution itself raises `VC005`. The kit assumed this order on
   19 November 2026; the specification states it since 20 November 2026 (SPEC 6.4, "Execution", item 3; section 4;
   SPEC "Changes"; T-LVL-2), so it is no longer a reading of the kit.
2. **The json type.** Every JSON value is a valid `json` binding, so the wrong-type case for `json` uses the
   `{"$host": "non-json"}` marker of ADAPTER.md, "Values".
