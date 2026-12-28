# Target-defined behaviour of specification 1.1

Some details differ between engines, for example the form of generated keys. This page lists them, so that you can write a
program that gives the same answer everywhere.

The canonical list of the points where vecDSL 2.0 (specification 1.1) fixes no value and the target decides
([SEMANTICS.md](SEMANTICS.md), section 1, "Unspecified in 1.0"). A program whose result depends on one of them is
portable only between targets that agree. The last column says how to write a program that does not depend on the
point.

An id is never reused. A later minor release may fix a point ([VERSIONING.md](VERSIONING.md)); the point then moves to
section 4 with the version that fixed it. A change of SEMANTICS.md or of the VDBC specification that adds, fixes or
removes a target-defined point changes this file in the same pull request.

## 1. Points that SEMANTICS.md calls target-defined

| id | point | where | portable program |
|---|---|---|---|
| T1 | whether a later statement sees the effect of a statement marked `async` | section 1, Sequence | leave `async` out: a statement then observes every statement completed before it |
| T2 | the metric in force when neither the query, the field nor the field's index writes one | section 2, N6 | write `metric` on the vector field |
| T3 | the write consistency and `wait` when not written | section 3, WriteScope, WriteOptions | write them where another connection reads the data; later statements of the same execution see a completed write in any case (section 1, Sequence) |
| T4 | the result of a `cursor` together with `group-by` or `mmr` | section 4, Paging | page a search without the two clauses |
| T5 | the read consistency when not written | section 4, ReadScope | write `consistency`; within one execution the Sequence rule of section 1 holds without it |
| T6 | how boost functions combine with each other (`combine`) and with the relevance (`apply`) when not written | section 4, Reordering | write `combine` and `apply` |
| T7 | the fusion of a hybrid search when not written | section 4, HybridSearch | write `fusion` |
| T8 | the meaning of the `weight` of a prefetch stage; a target that does not apply it refuses the statement or reports it as concealed (section 4, SearchParams) | section 4, MmrConfig, Prefetch | leave the stage's `weight` out |
| T9 | whether a primary key is unique in the collection or in each partition | section 6, VectorCollection | use keys that are unique in the whole collection |
| T30 | whether `with-vectors` returns the vector of a field under the cosine metric as written or in unit length | section 4, ResultShape | write unit-length vectors, or compare returned vectors by direction |
| T31 | what becomes of an alias when its collection is dropped | section 3, Drop | drop or swap the alias before the collection |
| T25 | whether an update counts a record that already holds the written value | section 3, Update | do not rely on the count |
| T32 | the records from which a `group-by` forms its groups and which a `boost` ranks again: every match, or the nearest ones up to a limit of the target, which the target reports for a `group-by` as concealed | section 4, ResultShape, Reordering | narrow the search with a filter, or write `candidates` where the target admits it |
| T33 | the length of a hybrid leg without a limit together with `group-by`, `cursor`, `mmr`, `boost`, `with-total` or `aggregate`, and on a target that fuses to a depth of its own (Weaviate) | section 4, HybridSearch | write `limit` on every leg where the target admits it |
| T34 | the scale of a fused score on a target that divides the leg weights by their sum (Weaviate); the order of the records does not depend on it | section 4, HybridSearch | write no `bounds` on a hybrid search, and compare ranks, not scores |
| T35 | whether a write is an error or stores null when a record has no value for a field that is neither nullable nor has a default | section 3, RecordSource | give every such field a value |
| T36 | whether a field with a default takes the default or null when an update with `mode replace` does not name it | section 3, Update | name every field that has a default |
| T37 | whether the count of a delete by `ids` includes an id that no record has (Milvus counts it) | section 3, Delete | do not rely on the count, or delete by a filter on the key |
| T38 | the form of the keys of an `auto-id` collection: whole numbers or text, UUIDs or not, growing or not, with gaps or without | section 6, VectorCollection | declare the key `varchar` with `max-length 36` or more, or `bigint` where the target has sequences; read no order from it |
| T39 | whether a null that a record writes to a field that is neither nullable nor has a default behaves like a missing value (T35); MongoDB stores a missing value and refuses a written null | section 3, RecordSource | declare the field `nullable`, or write a value |
| T40 | whether a null that a record writes to a field with a default is stored or replaced by the default (Milvus stores the default) | section 3, RecordSource | leave the field out to get the default, and write no null to a field that has one |

## 2. Points of the driver API that hold for every result

The section numbers are those of [vdbc/SPEC.md](../vdbc/SPEC.md).

| id | point | where | portable program |
|---|---|---|---|
| T10 | the order of rows with equal canonical score, and which of them the limit keeps | 6.6, item 6 | write a `sort` that ends with the key |
| T11 | whether totals and aggregations cover the candidate window or every match | 6.6, item 3 | read `features().windowedTotals` of the connection |
| T29 | the scores of a statement whose index state the target changes in the background (keyword statistics, quantized vectors), and the order that follows from them | 6.6, item 7 | none on such a target; the driver's README names the constructs |

## 3. Points that SEMANTICS.md leaves open without the word

The section is the one the point belongs to.

| id | point | where | portable program |
|---|---|---|---|
| T12 | the canonical similarity of a zero vector under `cosine`, which is undefined: 0, not a number, or the record is left out | section 2, N2 | store and query no zero vector under `cosine` |
| T15 | the records an update selects when it writes both `ids` and a filter | section 3, Update | write one of the two |
| T16 | which records a delete with `limit` removes; `limit` bounds only their number | section 3, Delete | select the records by `ids` or by a filter |
| T17 | a source with two records of the same key, which is undefined: which of them remains, whether both do, and whether the write is an error; and whether the records before a conflicting one stay written | section 3, RecordSource, Insert | use unique keys in a source, and write `on-conflict` |
| T19 | the records whose `group-by` field is null on a target that does not form the group null for them, which it reports as concealed (Qdrant leaves them out, Vespa groups them under the value it keeps for a missing one) | section 4, ResultShape | group by a field that is not nullable |
| T20 | the order of the records a get returns | section 4, GetById | look the records up by their key |
| T21 | how far a count without `exact` may differ from the number of matching records | section 4, Count | write `exact` |
| T22 | the recall of a search that writes none of `exact`, `exhaustive` and `target-recall` | section 4, VectorSearch, SearchParams | write `exact`, or measure the recall |
| T26 | which records a random sample or the sample of a distance matrix holds, and the order of a distance matrix | section 4, Sample, DistanceMatrix | use a first sample where the records matter |
| T27 | which slice of a sliced scroll holds a record; the slices partition the records on every target | section 4, Scroll | read every slice |
| T28 | the scores of a field declared `normalized` when a stored or query vector does not have unit length | section 6, VectorField | normalize the vectors, or leave the declaration out |

## 4. Points that the specification has fixed

| id | point | fixed by |
|---|---|---|
| T13 | the width of a `float` value: binary32 on every target | section 5, Width of `float`, since 1.1 |
| T14 | the mode of an update when `mode` is not written: `merge` | section 3, Update, since 1.1 |
| T18 | the number of hits per group when `size` is not written: 1 | section 4, ResultShape, since 1.1 |
| T23 | null in a filter: a condition is two-valued, and the unary tests are the only predicates that observe null | section 5, Null in filters, since 1.1 |
| T24 | a comparison with the literal `null`: an error before execution (WF-Null) | section 5, Null in filters, since 1.1 |
