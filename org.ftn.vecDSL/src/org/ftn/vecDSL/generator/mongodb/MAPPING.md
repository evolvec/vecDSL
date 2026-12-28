# vecDSL on MongoDB: mapping notes

Target: MongoDB 9.0.4 with mongot 1.70.1, deployed as the image `mongodb/mongodb-atlas-local:9.0.4` (a single-node replica set
with MongoDB Search and Vector Search). Clients: Python `pymongo` 4.20, TypeScript `mongodb` 7.9, Java
`org.mongodb:mongodb-driver-sync` 5.14 with Gson 2.13. COVERAGE.md lists every construct with its status and reference; the
notes below explain the choices that shape many rows.

1. **Everything is built at generation time.** Collection options, `$jsonSchema` validators, index definitions, filters and
   aggregation pipelines are written into the generated program as literal documents; the runtimes only send them and turn the
   replies into records. This is the Elasticsearch approach (request bodies at generation time), applied to database commands
   (https://www.mongodb.com/docs/manual/reference/command/).
2. **Collections are documents keyed by `_id`.** The declared primary key's value is `_id` (typed: int or long for integer
   keys, string for varchar, text and uuid); results carry it back under the declared key name. The validator lists the
   declared fields with `additionalProperties: false` unless the collection is `dynamic`
   (https://www.mongodb.com/docs/manual/core/schema-validation/specify-json-schema/).
3. **Numbers keep one BSON type in every language.** Integral values are int32 (int64 beyond its range), other numbers
   doubles, and vectors are always arrays of doubles; `{"$date": ISO}` values become BSON dates. Without this rule the
   Python, TypeScript and Java programs would send different BSON types for the same script (Python sends `0.0` as an int).
4. **Search indexes.** Each vector index is one `vectorSearch` index whose fields are the vector and every filterable field
   (plus `_id` and the hidden fields), so any filter of the script is a `$vectorSearch` pre-filter
   (https://github.com/mongodb/mongot/blob/v1.70.1/packages/search-index-schema/schema/vectorSearch/). Full-text fields form
   one search index `vecdsl_text` (string with the declared analyzer, plus autocomplete for prefix queries), with `_id` and
   `vecdsl_stamp` for the visibility probes.
5. **Scores follow D3.** mongot reports `(1 + cos) / 2`, `(1 + dot) / 2` and `1 / (1 + d²)` (Lucene `VectorSimilarityFunction`,
   https://github.com/mongodb/mongot/blob/v1.70.1/); the pipelines convert them back to the canonical similarity (`2s - 1`,
   `-sqrt(1/s - 1)`) in an `$addFields` stage, so bounds, sorting and fusion use one scale.
6. **Hidden fields.** `vecdsl_tenant`, `vecdsl_namespace`, `vecdsl_partition` (slices), `vecdsl_version` (if-version),
   `vecdsl_stamp` (visibility) and `vecdsl_expires` (ttl, with a TTL index) are written by the runtimes and removed from every
   result. Declared field names may not start with `vecdsl_`.
6a. **Logical databases.** A vecDSL database is a MongoDB database. `list databases` (`listDatabases`) leaves out `admin`,
   `config`, `local` and every database named `__mdb_internal...`: MongoDB 9 with mongot keeps its search index catalog
   in `__mdb_internal_search` (`indexCatalog`, `indexStats`, `serverState`), found on the Atlas Local 9.0.4 image on 25 November 2026.
7. **Tenants, namespaces and partitions are values, with views.** A slice is a value of a hidden field, a filter field of
   every vector index; `create tenant x` adds a filtered view `<collection>_tenant_x`, and dropping a slice deletes its
   documents and the view.
8. **Aliases are views.** A view with an empty pipeline; swapping an alias is `collMod` with a new `viewOn`
   (https://www.mongodb.com/docs/manual/core/views/).
9. **Visibility (VDBC D26).** mongot indexes from the change stream, so a search may miss a write for a while (eventual
   consistency, https://www.mongodb.com/docs/atlas/atlas-vector-search/vector-search-stage/). A statement sees the effects of
   the statements before it (VDBC SPEC 6.4, "Execution", item 9), so every write into a collection with search indexes
   (insert, upsert, update, delete, truncate, bulk import, and the writes of a transaction after its commit) stamps its
   documents and polls each search index of the collection until it shows them (deletes: until the keys are gone), with a
   timeout and a clear error; `wait` and `consistency` keep their meaning for other connections. Until 24 November 2026 only
   a `wait` write, or a write into a collection with `consistency strong`, waited. Search indexes: a created index is awaited
   until READY and queryable; an updated one (alter, rebuild-index, a changed analyzer) through `update_search_index`, which
   first waits until `$listSearchIndexes` lists the new definition (`latestDefinitionVersion` past the one before), because
   the old index stays READY and queryable while the new one builds
   (https://www.mongodb.com/docs/atlas/atlas-search/manage-indexes/), and then through `await_index`. A default value of an
   added field is written before the search indexes are updated. Checked on 25 November 2026 against MongoDB 9.0.4 with
   mongot 1.70.1: `latestDefinitionVersion` is reported and advances, and three TCK runs of
   332 cases returned every record the recordings hold.
9a. **Scores between executions (VDBC D28, server finding).** Two executions over the same records may return different
   scores, and so a different order, for statements mongot scores from index state it changes in the background and
   offers no wait for: a keyword search after an update or delete of a matching document (Lucene keeps the old copy in
   the BM25 statistics until a segment merge), a vector search over a quantized index (scalar quantization takes its
   parameters per segment: 0.7530 and 0.7864 observed for an exact cosine of 0.7549), and a hybrid search with such a
   leg (`$rankFusion` ranks move with them). The records returned do not change (note 9). The TCK compares the three
   statements of `mongodb_full` that showed it (`hotWords`, `coarseNearest`, `hybridRrf`) as marked `scoreVolatile`
   (VDBC SPEC 6.6, item 7). Where the limit cuts the candidates, the selection moves too (`hybridRrf`, `top 3`: keys
   [1, 2, 4] in one run for the recorded [1, 5, 2]); that statement is also marked `volatileCut`.
10. **Hybrid search.** `fusion rrf` with k 60 and unweighted legs is `$rankFusion` (MongoDB 8.0+, `1 / (60 + rank)`, ranks
    from 1, https://www.mongodb.com/docs/manual/reference/operator/aggregation/rankFusion/); other fusions run in the runtime
    over one aggregate per leg.
11. **Recommendation** uses the average-vector strategy: `avg(positive) + (avg(positive) - avg(negative))` as the query vector
    of `$vectorSearch`, with the examples excluded by a pre-filter.
12. **Grouping.** A grouped search carries the group value as `vecdsl_group` through the projection, groups with `$group`
    and `$topN`, which keeps the `size` best hits of a group (a group document that pushed every hit could exceed 16 MB), and
    removes `vecdsl_group` with `$unset`. A vector search groups the 10,000 nearest records, or the written `candidates`, and
    reports it as concealed (T32 in spec/TARGET-DEFINED.md). Sort with group-by is refused; groups follow their best hit.
    The page comes before the bounds and the sort clauses: `$sort` by score, `$skip`, `$limit`, `$match` on the score, `$sort`
    by the clauses (SEMANTICS.md, ScoreBounds and ResultShape).
13. **Geo values.** vecDSL writes a geo_point value as a parameter (the validator admits no literal); the generator marks it
    `{"$geoPoint": "lat,lon"}` and the runtimes store a GeoJSON point (longitude first) for the 2dsphere index and
    `$geoWithin` with `$centerSphere` (https://www.mongodb.com/docs/manual/reference/operator/query/centerSphere/).
14. **Transactions** run the steps' commands in one session with read concern snapshot (or majority, local) and write
    concern majority, then wait for mongot after the commit
    (https://www.mongodb.com/docs/manual/core/transactions/).
15. **Credentials** come only from `VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD`; user information in a declared URI is
    removed at generation time, and the runtimes refuse a URI that carries credentials.

## Native rows

16. **Recommendation clauses** (`group by`, `group size`, `aggregate`, `with total`, `sort`) are the vector search's stages after
    the computed `$vectorSearch`: the average-vector query of note 11 replaces the query vector, and the generator builds the
    same `$group`, `$facet` and `$sort` stages as for a vector search (notes 12 and the vector-search rows of COVERAGE.md;
    https://www.mongodb.com/docs/manual/reference/operator/aggregation/group/,
    https://www.mongodb.com/docs/manual/reference/operator/aggregation/facet/,
    https://www.mongodb.com/docs/manual/reference/operator/aggregation/sort/). The positive and negative records stay out of the
    results as before.
17. **Update from records** (`update ... from <records>`) is one `update` command per record with `$set` of the record's fields
    (without the key and the version field), `$inc` of `vecdsl_version` when the collection is versioned, and `upsert: false`
    (https://www.mongodb.com/docs/manual/reference/command/update/: with upsert false a query that matches no document updates
    nothing). The runtimes call it write op `patch`. The count is the number of matched documents, so a record whose document is
    missing is skipped without an error. `ids` keeps the records with those keys. A filter, a slice, field clauses
    (`set`, `remove`, `append`), `if version` or `mode replace` together with records are unsupported: each would need a second
    query per record whose result the statement does not define.
18. **Rows that wait for the shared result-shape module** (generator/common/shapes): `mmr` and `boost` on
    vector, keyword and recommendation searches, and the result clauses of a hybrid search (`with total`, `sort`, `aggregate`,
    `boost`, `mmr`, `group by`). Each needs one implementation over the ranked records that serves both the `$rankFusion` path
    and the runtime fusion of note 10; writing it here would duplicate the module. Note 20 wires them
    through the module.
19. **Hybrid explain and highlight** are described in note 22. `$rankFusion` documents `scoreDetails`
    (https://www.mongodb.com/docs/manual/reference/operator/aggregation/rankFusion/), but its documentation says nothing about
    passing search highlights of the text leg through, and the runtime fusion has no score details for its vector legs
    (https://www.mongodb.com/docs/atlas/atlas-search/highlighting/ documents highlights only for `$search`). They wait for a
    server check.

## Shared result-shape module

20. **Boost and mmr, and the result clauses of a hybrid search, through the shared result-shape module.** MongoDB has no stage
    for maximal marginal relevance or for vecDSL's boost functions, and its `$rankFusion` and the runtime fusion end in a list of
    fused records. These clauses therefore go to `rt.shape`, which hands the candidates and the statement's spec to the shared
    module of generator/common/shapes (`vecdsl_shapes.py`, `vecdslShapes.ts`, `Shapes.java`, written next to the runtime of every
    generated project; contract in generator/common/shapes/README.md). The spec is `ShapeSpec.of(statement)` with the field names the collection has
    after rename-field, `keyField` the declared key and, where ShapeSpec leaves it null, the diversity field's metric
    (`MongodbShapes`). The candidates are the candidate window `ShapeSpec.window()`: ten times limit plus offset, or
    `max(candidates, limit + offset)` when mmr writes candidates (generator/common/shapes/README.md, "The window rule"). A vector search or a recommendation asks
    `$vectorSearch` for that many records (`limit` the window, `numCandidates` from it as for any limit,
    https://www.mongodb.com/docs/atlas/atlas-vector-search/vector-search-stage/); a keyword search keeps its `$search` and filters;
    a hybrid search keeps its legs and their limits and fuses as before (`$rankFusion` for rrf with k 60, else the runtime); then
    `$sort` by score and key, `$limit` the window (https://www.mongodb.com/docs/manual/reference/operator/aggregation/limit/) and a
    projection of the key, the score, the output fields, the fields the spec reads (group, sort, boost and aggregation fields), the
    diversity field's stored vector and, with with-vectors, every vector field; the runtime fusion keeps the window's fused records
    with offset 0, without bounds and unrounded. A keyword search's highlights and score details pass through (a hit's `highlights`
    becomes the module's `highlight`). A statement that writes boost or mmr runs all its result clauses in the module (offset,
    bounds, sort, groups, totals, aggregations), because they apply after the boost or the selection; a vector, keyword or
    recommendation search without them keeps its stages (`$skip`, `$limit`, `$group`, `$sort`, `$facet`; notes 12 and 16), the
    module not used. **Window rule, diverged from the pgvector generator:** totals, aggregations, groups and boosts cover the window,
    not every record the search matches; a group whose best record lies outside the window is missing, and a boost cannot raise a
    record from outside it. Boosts follow the pgvector generator: the functions apply to the canonical score (the
    fused score of a hybrid search) with their combine and apply modes. The result forms are the module's (pgvector's): a
    with-total or aggregate result is `{hits, total, aggregations}`, and an aggregation value prints as pgvector prints it (a max
    is a number), not as the `$facet` answer of a vector search (`[{"value": ...}]`). The refusals of the pgvector generator are
    raised at generation time by ShapeSpec (sort or mmr with group-by, boost or mmr with score native); the module's
    UnsupportedShape maps to the runtime's unsupported error. Not changed: cursors stay unsupported on searches (their reason in
    COVERAGE.md), the hybrid explain and highlight stay pending (note 19), mmr on a keyword search stays unsupported.
    Whole numbers beyond 2^53 - 1 in Python and Java: the module compares numbers as doubles, so the runtime hands it a
    stand-in for each such value and puts the values back into its answer; groups, terms, `min` and `max` are exact, and a
    sum over them is refused.

21. **Element conditions**: `within F ( condition )` on a vector search is unsupported. An element
    condition holds on one element of the array (SEMANTICS.md, FilterBlock: "an element predicate tests that some element of
    an array of structs satisfies a condition"), and the `$vectorSearch` pre-filter accepts `$eq`, `$ne`, `$gt`, `$gte`,
    `$lt`, `$lte`, `$in`, `$nin`, `$exists`, `$and`, `$or`, `$not` and `$nor`
    (https://www.mongodb.com/docs/atlas/atlas-vector-search/vector-search-stage/, filter), with no `$elemMatch`, so the
    conditions would match on different elements; the generator refuses the predicate `any` in a vector search for the
    same reason. The plan of 15 Nov, `nestedRoot` vector indexes over arrays of embedded documents
    (https://www.mongodb.com/docs/atlas/atlas-vector-search/vector-search-type/), scores vectors inside the elements, which a
    search cannot name (`using` resolves among the fields of the collection), and so is `collapse`. Not taken: the ids of the
    records with a matching element first, then `$vectorSearch` restricted to them, which needs the key as a filter field of
    every vector index and a second round trip.

22. **Hybrid highlight and explain**, concealed; supersedes note 19. A hybrid search that writes
    highlight or explain fuses in the runtime (also for rrf with k 60, which otherwise is `$rankFusion`): the documentation of
    `$rankFusion` names `scoreDetails` of the fusion but nothing passes search highlights of an input pipeline through
    (https://www.mongodb.com/docs/manual/reference/operator/aggregation/rankFusion/), and highlights are search metadata of
    `$search` only (https://www.mongodb.com/docs/atlas/atlas-search/highlighting/). The keyword legs' `$search` asks for
    `highlight: {path: [...]}` (full-text fields only) and `scoreDetails: true`
    (https://www.mongodb.com/docs/atlas/atlas-search/score/get-details/) and project `{$meta: "searchHighlights"}` and
    `{$meta: "searchScoreDetails"}`; vector legs project neither (`$vectorSearch` has no score details). `rt.hybrid` keeps on
    each fused record the highlights of the first leg that returned them and, with `explain: true`, an `explanation` list with
    one entry per leg in leg order: that leg's score details, null for a vector leg and for a leg that did not return the
    record. This is the form of Elasticsearch's and OpenSearch's runtime fusion (their notes 25 and 29). Through the shared
    result-shape module (note 20) the highlights become the candidate's `highlight` and pass through. Verified on the MongoDB
    stub in Python, TypeScript and Java (identical results, commands byte-identical).

23. **Prefetch stages**, concealed, with pgvector's meaning (its MAPPING.md note 34; LanceDB note
    31, Elasticsearch note 30, OpenSearch note 34): each stage is a `$vectorSearch` of its own input (else the search's) on its
    own vector field (else the search's), with its own filter and limit (`numCandidates` from the limit as for any search),
    among the documents its nested stages return, followed by `{$project: {_id: 1}}`; the search ranks only the documents of
    its top-level stages. `rt.aggregate` takes the stages (`stages: [{pipeline, stages?}]`), runs them depth first, collects
    their `_id` values in stage order, each once, and restricts the first stage of the search's pipeline to them:
    `{_id: {$in: [...]}}` as the `$vectorSearch` filter (with `$and` beside the search's own filter; `_id` is a filter path of
    every vectorSearch index the generator creates), or beside the `$match` of the exact scan. An empty list matches no
    document. Weight and params of a stage are listed as ignored; unsupported: another metric than the field's, a stage with
    an id input, prefetch on a query by stored vector. Verified on the MongoDB stub in three languages (identical); the
    results equal LanceDB's real recording of vectorStaged and vectorNested.

24. **max_size in UTF-8 bytes**. `max_size` was only the
    $jsonSchema `maxLength` of the field, which MongoDB counts in characters, so the same program refused other values
    than on the targets that count bytes. Now the runtime checks the smallest `max_size` of a varchar or text field in
    UTF-8 bytes before each write (insert, upsert, bulk import, update from records: every record before the first command;
    update with `set`: the `$set` values), with the Qdrant runtime's message; the `maxLength` keyword stays as a looser
    backstop for writes from outside EvolVEC. `max_size` on another type, which `maxLength` does not apply to, and limits
    of sub-fields, which were dropped, are refused. `check_limits` / `checkLimits` check one record as the writes do.

## CSV files, hybrid legs and imports in a transaction

25. **CSV files.** The runtime reads the file. With format csv the first record names the fields, an unknown column or
    a record of another length is an error, an empty cell is null, and each cell is typed by its field (numbers,
    booleans, JSON for vectors, arrays and objects, text otherwise).
26. **Vector legs.** An exact leg sends `exact: true`; a leg with another metric scores the records in the pipeline
    and orders them by that score. A leg's filter and the search's filter both hold for the leg; the bounds of a
    vector leg are a condition on the leg's canonical similarity after the leg's limit, so ranks and normalization
    count the records within them (DuckDB note 45). A search with such a leg is fused in the pipeline and not with
    `$rankFusion`.
27. **An index a later statement creates** sends the options of the declared form (`hnswOptions` of max-degree and
    build-candidates, quantization, flat). It replaces the definition of the field's search index with `updateSearchIndex`
    under the name the index has, because a field has one vector index and the writes wait for it by that name; mongot
    rebuilds it and serves the earlier definition until then. Another metric than the field's is refused before execution.

## Generated keys

A collection declared `auto-id` gives its records their keys. An insert returns them in the order of its records
(`generated_keys` in the result of the generated program, `StatementResult.generated_keys()` in VDBC); a bulk import only
counts them. Running an insert again stores its records again, under new keys. An upsert, an `on-conflict` other than error
and a record that brings a key are refused, because each of them needs a key that the writer chose.

- A varchar, text or uuid key gets a random UUID (version 4) of 36 characters. The program makes the key.
  An ObjectId would be another type than the declared one.
- A whole-number key is refused: the engine has no sequence, and a counter kept by the programs could give two writers the same number.
- Every record has its key before the first request. The driver
  repeats a write once after a network error; the server recognizes it, and the key is the same.
- An insert that ends with an error can have stored some of its batches; the error names no keys. Look for the records before
  you run the insert again.
- A clone holds the keys of its source as data.

## Known limitations

- Atlas Local only: an Atlas cluster is not a target, and features of paid Atlas tiers raise Unsupported.
- mongot indexes asynchronously; reads after a write use the runtime's stamp and probes (note 9).
- Keyword scores after updates or deletes and scores over quantized vectors may differ between executions (note 9a).
- The cursor rows of vector, keyword, recommend and hybrid searches are unsupported: ranked results have no key order
  to continue after.
- The Python, TypeScript and Java call columns of COVERAGE.md are empty for most native and concealed rows; the notes
  and the generated code name the commands.
- Not generated in 2.0, each refused with its way out in COVERAGE.md: int8_vector and
  binary_vector (`VectorField`).
