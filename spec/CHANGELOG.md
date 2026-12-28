# vecDSL changelog

## 1.1, corrections folded in before the first public release (15 Dec 2026)

Two validator rules that reject programs the earlier 1.1 accepted, folded into specification 1.1 under the pre-release
exception of VERSIONING.md. No IR key, schema or namespace URI changes; no sample or recorded IR moves.

```
WF-Candidates: a written candidates pool below top + offset (params, mmr), below a prefetch stage's
  limit or a hybrid leg's written limit is an error before execution (wf.candidates.belowTop)  15 Dec 2026
WF-Null: a comparison with the literal null is an error before execution
  (wf.cmp.nullLiteral); SEMANTICS.md section 5 states Definition 7.20 (a) to (g)  15 Dec 2026
```

Stated on 16 Dec 2026, before the first public release; no IR key or validator rule changes.

```
SEMANTICS.md section 6: max_size counts UTF-8 bytes of a text value, array_len items,
  max-length characters (no unit was stated before)  16 Dec 2026
SEMANTICS.md section 6: normalized is a declaration the 2.0 runtime does not verify; scores
  are undefined when it is false; a runtime may refuse a write that violates it  16 Dec 2026
VDBC SPEC 6.4: a parameter bound to null in eq, neq, in or not_in is refused in the
  pre-flight check with wf.cmp.nullLiteral (VV000), as the literal is at check  16 Dec 2026
```

Stated on 24 Dec 2026, before the first public release; no IR key or validator rule changes.

```
SEMANTICS.md section 4: the default operator of a keyword search and of a keyword leg is or
  (no default was stated before)  24 Dec 2026
SEMANTICS.md section 4: returned vectors of a cosine field may be normalized (target-defined)  24 Dec 2026
SEMANTICS.md section 3: a member of a nested create belongs to the collection the statement
  names; a merge that sets a field to null leaves it null  24 Dec 2026
SEMANTICS.md section 3: a restore replaces the records of the collection  24 Dec 2026
```

One validator rule reaches a place it missed; no sample or recorded IR moves.

```
T-Input-Vec: the query vector of a prefetch stage, its own or the one it takes from the search,
  must have the dimension of the stage's field (t.input.dimension)  24 Dec 2026
```

TARGET-DEFINED.md lists every point the specification leaves to the target (24 Dec 2026). It changes no definition.

Stated on 25 Dec 2026, before the first public release; the grammar, the IR and the validator do not change.

```
SEMANTICS.md section 2, N2: the cosine similarity of a zero vector is undefined             25 Dec 2026
SEMANTICS.md section 3: a field without a value takes its default, or null when it is
  nullable; two records of one key in one source are undefined; the counts of the writes;
  an update without a mode is a merge (T14 fixed)                                           25 Dec 2026
SEMANTICS.md section 4: offset and top take the page, the inclusive bounds then drop
  records of it, and sort orders what remains; a group holds one record when size is not
  written (T18 fixed); null group values form the group null; k, leg weight, leg length
  and equal leg scores of the fusions                                                       25 Dec 2026
TARGET-DEFINED.md: T32 to T37 are new; T14 and T18 move to the fixed points                 25 Dec 2026
SEMANTICS.md sections 3 and 6: the keys of an auto-id collection, the order in which an
  insert returns them, and the writes that are errors on it; TARGET-DEFINED.md: T38 is new  25 Dec 2026
SEMANTICS.md section 3: what a null that a record writes becomes; TARGET-DEFINED.md: T39 and
  T40 are new  25 Dec 2026
```

## 1.1.1, documentation erratum (26 Nov 2026)

Documentation only (VERSIONING.md, "patch"): no program changes meaning; the grammar, metamodel, IR and every generated
program are unchanged. It states in SEMANTICS.md what the generators have realized since 24 Nov 2026 (VDBC D26).

```
SEMANTICS.md, section 1, "Sequence": a statement observes the completed effects of every earlier
  statement of the same execution; async, consistency eventual or bounded, and as-of are the
  written exceptions; WriteOptions: wait concerns what other connections see                D26     26 Nov 2026
```

## 1.1 to 1.1.1 (22 Nov 2026)

Patch-level clarification (VERSIONING.md, "patch"; decided on 21 Nov 2026): no program changes
meaning, the grammar and metamodel are unchanged, and every program the validator accepted is still accepted. The
language and IR keep reporting 1.1 (`language`, `ir.writes` and `"vecdsl-ir"` carry major.minor only), so no version
string moves; the change is to one IR annotation of boosted queries.

```
N2: the canonical range of a boosted query (a boost block with its boost functions) is null:
  the functions change the score beyond the metric's range (a boosted cosine search on
  duckdb_full returned 2.484314); form stays similarity, higherIsBetter true. 
  IrNormalizer.score, ModelUtil.boosted  22 Nov 2026
T-Bounds: the bounds of a boosted query apply to the boosted score, so only their order is
  checked; no sample writes bounds and boost on one query  22 Nov 2026
IR hashes moved for the six samples whose boosted queries had a range: duckdb_full,
  elasticsearch_full, mongodb_full, opensearch_full, oracledb_full, pgvector_full (corpus,
  TCK expected files, recorded results); no generated program changes  22 Nov 2026
Tests: VecDSLIrNormalizationTest n02BoostedScoreHasNoRange, VecDSLValidatorTest
  boundsOfABoostedQueryAreNotRangeChecked  22 Nov 2026
```

## 1.0.1 to 1.1 (21 Nov 2026)

Minor release (VERSIONING.md, "additive"): every 1.0 program parses with the same meaning, every IR 1.0 document still
validates (against the 1.1 schema) and reads, and the metamodel and its namespace URI `http://www.ftn.org/vecDSL/VecDSL/7`
are unchanged. Language and IR move to 1.1 together.

```
'duckdb' is a VendorId (targets [duckdb], extension duckdb { ... }) and a soft keyword
  in ValidID, so every 1.0 program that names something duckdb parses with the same meaning;
  wf.targets.unknown names 14 ids; VS Code grammar 585 keywords (14 vendor ids)  20 Nov 2026
Language and IR version 1.1: IrWriter.VERSION, vecdsl-cli Manifest.LANGUAGE and `vecdsl
  version`, vecdsl-lsp `version`, serve initialize (language 1.1, ir writes 1.1, reads
  1.0 and 1.1); IrReader reads IR 1.0 and 1.1 (IrWriter.READS), a 1.0 document naming
  duckdb is refused  21 Nov 2026
IR 1.1 schema spec/ir/vecdsl-ir-1.1.schema.json: VendorId enumeration widened to 14,
  "vecdsl-ir" 1.0 or 1.1; vecdsl-ir-1.0.schema.json kept as the record of 1.0  21 Nov 2026
spec/VecDSL-1.1.xtext; KEYWORDS.txt (563 hard, 22 soft); GRAMMAR.md, METAMODEL.md
  regenerated; README "What 1.1 is"; SEMANTICS.md "Script" names the 14 vendor ids and
  wf.targets.unknown  21 Nov 2026
Conformance corpus regenerated as IR 1.1 (the "vecdsl-ir" value of 62 documents; the IR
  hashes, computed over the program member, are unchanged); duckdb_demo writes
  targets [ duckdb ]  21 Nov 2026
VDBC: SPEC 2 ("target", "IR"), 5 (a core accepts the IR versions of its range, D21), 14;
  the TCK runs the 28 G3-2 cases of duckdb  21 Nov 2026
```

RFC process (VERSIONING.md, items 1 to 5): the sample is `duckdb_demo` (`targets [ duckdb ]`); the tests are
VecDSLParsingTest `rfc1_duckdb_target` and `rfc1_duckdb_soft_keyword`, TargetsLineTest
`everyVendorIdIsAccepted` and VecDSLIrRoundTripTest `everySampleReadsAsIr10` and `ir10NamingDuckdbIsRefusedAndIr11Read`
(no normalization rule changed); the IR schema is regenerated by `spec/tools/ir_schema.py`.

## 1.0 to 1.0.1 (16 Nov 2026)

Documentation patch (VERSIONING.md, "patch"): no program changes meaning, the grammar, metamodel and IR are unchanged.

```
Paging.cursor defined: the key of the last record of the previous page (SEMANTICS.md, Paging)    16 Nov 2026
SEMANTICS.md: highlight on vector searches, read consistency and fuzzy matching, as observed on
  the target servers                                                                             16 Nov 2026
```

## 7.1 to 1.0 (16 Nov 2026)

Specification 1.0 is grammar 7.1 frozen. Every 7.1 program is a 1.0 program with the same meaning, and the metamodel is
unchanged (namespace `http://www.ftn.org/vecDSL/VecDSL/7`).

```
Grammar: header comment only (version line; namespace kept)  16 Nov 2026
Reserved words frozen: 563 hard keywords, 21 soft keywords (spec/KEYWORDS.txt)  16 Nov 2026
IR 1.0: JSON document per program, schema spec/ir/vecdsl-ir-1.0.schema.json, normalization
  rules N1 to N14 (spec/SEMANTICS.md), exporter and importer org.ftn.vecDSL.ir  16 Nov 2026
Semantics document, metamodel inventory, grammar document, conformance seed, versioning policy  16 Nov 2026
```

Recorded but not changed: the CSV exports of 7.1 (6 Nov) predate the additive 8 Nov change (Snapshot `as`), so
their `metrics.csv` gives MCC 1117 and AVS 8.75 where grammar 7.1 as it stands, and therefore 1.0, gives 1118 and 8.76;
the other four CSVs are identical (spec/csv/).

## 7.0 to 7.1 (6 and 8 Nov 2026)

From the CHANGED IN V7.1 block of the grammar. Additive: every 7.0 program parses with the
same meaning; namespace URI stays /7.

```
SearchParams 'target-recall' targetRecall=SignedNumber -> declared recall floor, first element,
  checked by WF-Recall; realizable only where the target exposes a query-time accuracy target   D15  6 Nov 2026
OptNameID for optional names before soft keywords      -> not adopted: v7.0 already parses these
  positions unambiguously, and excluding soft keywords from optional names contradicts D7 and
  would reject v7.0 programs such as "vector-field type type float_vector"                    D16  6 Nov 2026
Documentation versions re-pinned from one source type per system (header)  6 Nov 2026
Validator: WF-Recall, generic SearchParams admissibility, WF-CreateTop, WF-Upd, WF-Del          D15  6 Nov 2026
Capability manifests for the 13 VendorIds, entry target-recall                                  D15  6 Nov 2026
Milvus generators: target-recall raises Unsupported in Python, TypeScript and Java              D15  6 Nov 2026
Snapshot ('as' snapshotName=STRING)?                    -> optional snapshot name, the string that
  Restore and DropSnapshot refer to; default is the statement label (additive)  8 Nov 2026
Extension banners 17.1 and 17.2 pinned to Vespa 8.781.11 and Qdrant 1.20.0, content  8 Nov 2026
  re-checked against the pinned documentation (17.1 placeholder removed)
```

The validator's type rules (T-Collection, T-Record, T-Ids, T-Cmp, T-VF, T-List-Vec, T-Bounds, T-Hybrid and the `top`
check) are in `VecDSLValidator.java`, are part of the 1.0 well-formedness judgments, and were not changed for 1.0.
