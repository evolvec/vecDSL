# vecDSL to Elasticsearch: mapping notes

How the Elasticsearch generator maps vecDSL 7.1 onto a self-hosted Elasticsearch 9.5.6 server with the basic (free)
license. COVERAGE.md has one row per grammar construct with its status and reference;
References point at the source tree of the release tag, https://github.com/elastic/elasticsearch/blob/v9.5.6/ (below
`SRC/`), and at the REST API specification in `SRC/rest-api-spec/src/main/resources/rest-api-spec/api/` (below `API/`).

## Versions (checked 2026-11-12)

| part | version | source |
|---|---|---|
| server | `docker.elastic.co/elasticsearch/elasticsearch:9.5.6` | https://github.com/elastic/elasticsearch/releases/tag/v9.5.6 |
| Python | `elasticsearch` 9.5.1, `>=9.5.1,<9.6` | https://pypi.org/project/elasticsearch/ |
| TypeScript | `@elastic/elasticsearch` 9.5.1 (Node 22 or later), TypeScript 5.9.3, `@types/node` 22.20.5 | https://www.npmjs.com/package/@elastic/elasticsearch |
| Java | `co.elastic.clients:elasticsearch-java` 9.5.6 (low-level `Rest5Client`), Gson 2.13.2, release 17 | https://github.com/elastic/elasticsearch-java/releases/tag/v9.5.6 |

## Notes

1. **One request model, three thin runtimes.** The generator builds every request body (index creation, mappings, query
   DSL, aggregations, scripts) as a language-neutral Code value, so the three printed programs carry the same JSON. The
   runtimes only send it (`perform_request` in Python, `transport.request` in TypeScript, `Rest5Client.performRequest` in
   Java) and shape the answer.
2. **Status codes in Java.** `Rest5Client` returns every answer below 500 without throwing
   (sources of elasticsearch-java 9.5.6, class
   `co.elastic.clients.transport.rest5_client.low_level.Rest5Client`, method `isCorrectServerResponse`: `statusCode < 500`). The Java runtime therefore checks the status itself: 2xx is a result, a listed `ignore` status is null,
   anything else raises `ElasticsearchFailure` with the server's reason. Python (`ApiError`) and TypeScript
   (`ResponseError`) raise on 4xx by themselves.
3. **Collections are indices.** Index names are the snake-case, lower-case collection names (`booksCopy` becomes
   `books_copy`), because index names must be lower case
   (`SRC/server/src/main/java/org/elasticsearch/cluster/metadata/MetadataCreateIndexService.java`, `validateIndexName`). Every index gets one shard and no
   replica unless a cluster declares otherwise; the mapping is `dynamic: strict`, so a misspelled field fails instead of
   creating a new mapping.
4. **Logical databases are name prefixes.** `catalog.notes` is the index of collection `notes` in logical database
   `catalog`. Dropping the database deletes `catalog.*` through `rt.drop_matching`, which lists the matching indices and
   deletes them by name (wildcard deletes are refused by `action.destructive_requires_name`, true by default in
   `SRC/server/src/main/java/org/elasticsearch/action/support/DestructiveOperations.java`).
5. **Tenants, namespaces and partitions are concealed.** Each becomes a hidden keyword field (`vecdsl_tenant`,
   `vecdsl_namespace`, `vecdsl_partition`) and a filtered alias `<index>-<kind>-<value>` per declared value
   (`API/indices.update_aliases.json`). Writes into a slice set the field; reads add a term filter.
6. **Vector fields.** `float_vector`, `bfloat16_vector`, `int8_vector` and `binary_vector` map to `dense_vector` with
   element type float, bfloat16, byte and bit (`SRC/server/.../DenseVectorFieldMapper.java`); `sparse_float_vector` maps to
   `sparse_vector` with `index_options.prune: false`, so no token is dropped. Without a declared index the generator writes
   `index_options: {type: hnsw}`, because the default since 9.0 is quantized (`int8_hnsw`, or `bbq_hnsw` from 384
   dimensions, `BBQ_DIMS_DEFAULT_THRESHOLD`) and would change scores silently.
7. **Quantization.** scalar 8 and 4 bits map to `int8_hnsw`/`int8_flat` and `int4_hnsw`/`int4_flat`, binary to
   `bbq_hnsw`/`bbq_flat` (64 dimensions or more, `BBQ_MIN_DIMS`); `rescore oversampling` is `rescore_vector.oversample`.
   Product quantization, IVF (`bbq_disk`, enterprise) and GPU indexing (enterprise) raise Unsupported.
8. **Scores (D3).** Elasticsearch reports a transformed similarity: l2 `1/(1+d²)`, cosine `(1+c)/2`, dot product
   `(1+d)/2` (byte vectors `0.5 + d/(dims·32768)`), max inner product `d<0 ? 1/(1-d) : d+1`, bit vectors `(dims-h)/dims`
   (https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/dense-vector, "similarity"). The runtimes invert
   these formulas into the canonical vecDSL similarity; `score native` keeps the server value. Bounds apply to the form the
   statement asks for.
9. **Exact search and other metrics.** `exact`, a metric different from the field's, `filter-strategy pre_filter` and
   `exhaustive` become a `script_score` query over the filtered documents with the painless vector functions
   (`cosineSimilarity`, `dotProduct`, `l1norm`, `l2norm`, `hamming`). Manhattan distance exists only this way.
10. **kNN options.** `num_candidates` comes from `params { candidates }`, else from the index's `search-candidates`, else it
    is left to the server (`1.5 × k`, `NUM_CANDS_MULTIPLICATIVE_FACTOR` in
    `SRC/server/src/main/java/org/elasticsearch/search/vectors/KnnSearchBuilder.java`). `filter-strategy post_filter` moves the filter to `post_filter`.
11. **MMR.** `mmr lambda` uses the `diversify` retriever of type `mmr` (`SRC/server/.../DiversifyRetrieverBuilder.java`),
    which lives in the server module without a license check; `candidates` is its `rank_window_size`.
    **Pages, sort and groups.** A sort in a `_search` body orders every match and the page is cut from that order, while vecDSL
    sorts the hits of the page (SEMANTICS.md, ResultShape). The runtime therefore takes the page by score and orders it with a
    second request for its ids; one request suffices when `knn.k` equals the page. Bounds drop hits of the page. A group-by collapses the
    10,000 nearest records, or the written `candidates`, and reports it as concealed (T32 in spec/TARGET-DEFINED.md). Sort with
    group-by is refused; groups follow their best hit.
12. **Hybrid search is fused in the runtime.** The `rrf` and `linear` retrievers need an enterprise license
    (`SRC/x-pack/plugin/rank-rrf/.../RRFRankPlugin.java`), so each leg is its own search and the runtime applies the D3
    fusion: rrf sums `1/(k + rank)`, weighted sums `weight × similarity`, relative_score sums weighted min-max normalized
    similarities; ties go by key. This is the main concealment of the target: the same request on an enterprise cluster
    would be one retriever.
13. **Recommendation.** The runtime fetches the example vectors with `_mget` and searches with Qdrant's average-vector
    strategy, `avg(positive) + (avg(positive) - avg(negative))`, excluding the examples (`must_not ids`).
14. **Keyword search.** BM25 is the default similarity of text fields; an analyzer with `bm25-k1`/`bm25-b` adds a custom
    similarity. One field is `match`; several are `multi_match` of type `most_fields` with `^boost` per field; phrase,
    prefix, fuzzy, wildcard, regex and `query_string` map to the queries of the same names. Full-text fields carry a
    `raw` keyword sub-field so that equality filters and sorting stay exact.
15. **Writes.** Insert, upsert and import use `_bulk` with `refresh=true`, so every write is visible to the next
    statement and `wait` needs no request (https://www.elastic.co/docs/reference/elasticsearch/rest-apis/refresh-parameter).
    on-conflict error is `create` (409 raises), ignore is `create` with 409 counted as skipped, update is `update` with
    `doc_as_upsert`, replace is `index`.
16. **Updates and deletes by query.** One constant painless script reads `params.set`, `params.remove`, `params.append`
    and `params.pull`; values never enter the script source, so hostile strings stay data. `if-version` is optimistic
    concurrency control: `if_seq_no` with the document's primary term read before the update
    (https://www.elastic.co/docs/reference/elasticsearch/rest-apis/optimistic-concurrency-control).
17. **Schema evolution.** add-field is a mapping update (a default is written with `_update_by_query`). Elasticsearch
    cannot remove or rename mapped fields, so rename-field adds the new field and moves the values, and drop-field removes
    the values while the mapping keeps the old field. rename copies the write-blocked index with `_clone` (hard-linked
    segments) and deletes the old one.
18. **Operations.** load and release are `_open` and `_close`; compact is `_forcemerge`; rebuild-index is a force merge
    into one segment, which rebuilds the per-segment HNSW graph; both end with `_refresh` unless the compact is `async`
    (server finding 4); await-index waits for index health yellow with a timeout; flush is `_flush`.
19. **Snapshots.** An `fs` repository named `vecdsl` under `path.repo` (set in the compose file) holds snapshots; backup
    schedules are snapshot lifecycle policies (SLM, basic license), with five-field cron expressions converted to the
    six-field Quartz form Elasticsearch expects.
20. **Security.** The compose file enables security with the `elastic` user and the password from
    `VECDSL_ELASTICSEARCH_PASSWORD`. Roles are `PUT _security/role` with index privileges (basic license). Token
    authentication needs standard, PKI and auditing gold, SAML/OIDC platinum (`SRC/x-pack/plugin/security/.../Security.java`);
    these raise Unsupported.
21. **What is not there.** Transactions, document TTL, models and inference (enterprise), rerankers (enterprise),
    multi-vector fields (`rank_vectors`, enterprise), external tables and per-index deletion protection raise
    Unsupported with the reasons in COVERAGE.md.

## Pending rows closed (2026-11-15)

22. **Cursors.** A cursor is the key of the last hit of the previous page. A vector, keyword or
    recommendation search with a cursor sorts by `_score` descending, then by the key, and the runtime sends `search_after`
    with the cursor record's score and key. search_after continues after the sort values of the last hit, and the query and
    sort must stay the same (https://www.elastic.co/docs/reference/elasticsearch/rest-apis/paginate-search-results). The score
    comes from a probe: the same query in a bool must with an ids filter on the cursor, size 1 (a clause in filter context does
    not contribute to the score, https://www.elastic.co/docs/explore-analyze/query-filter/languages/querydsl). A cursor the search does not match gives no hits. Vector searches use a knn query with k and
    num_candidates 1000. Unsupported with offset, sort, group-by
    and mmr (the pgvector generator; sort because search_after needs the score order).
23. **Boosts on vector searches and recommendations.** function_score around a knn query (or the exact script_score or the
    sparse query), with the functions of note 13
    (https://www.elastic.co/docs/reference/query-languages/query-dsl/query-dsl-function-score-query,
    https://www.elastic.co/docs/reference/query-languages/query-dsl/query-dsl-knn-query). The score is the function_score
    `_score`, returned unchanged (relevance form): a boost combines with Elasticsearch's transformed similarity, so the result
    is not the D3 similarity; specification 1.0 does not standardize boosted scores across targets. Boost with mmr: unsupported (the diversify retriever ranks the similarity of
    its kNN retriever).
24. **Recommendation clauses.** The generator builds the full search body with an empty `query_vector` wherever the vector
    goes (knn section, knn query, diversify retriever, script_score params); the runtime computes the average vector and
    fills every empty `query_vector`. mmr, group-by, with-total, sort and aggregate are then the vector search's clauses. A
    query by stored vector (`query id`) uses the same path, so group-by, mmr and exact search now work with it.
    Highlight on a recommendation is unsupported: highlighters extract the terms of the query
    (https://www.elastic.co/docs/reference/elasticsearch/rest-apis/highlighting), and a recommendation has no text.
25. **Hybrid search clauses** (runtime, `rt.hybrid`). The offset and the size take the page of the fused records, and the bounds then drop records of it; the total and
    the aggregations count every fused record within the bounds. explain and highlight are sent with every leg request; a fused record carries one explanation per leg
    (null where the leg did not return it) and the first highlight. group-by: each leg asks for the group field as a doc
    value (`docvalue_fields`), the runtime groups the fused records in fused order. cursor: the page after the cursor
    record in fused order. mmr: maximal marginal relevance over the first `candidates` fused records (10 times limit plus
    offset by default), lambda times the fused score minus (1 - lambda) times the highest D3 similarity of the diversity
    field to a picked record; the vectors are read with `_mget`. sort: an ids query of the
    page with the sort clauses, so the server's sort semantics apply (missing last, exact forms). with-total: the number of
    fused records. aggregate: a size 0 ids query of the fused records with the aggs
    (https://www.elastic.co/docs/reference/query-languages/query-dsl/query-dsl-ids-query). Unsupported: sort with group-by
    and mmr with group-by, sort by relevance (the fused order is the relevance order, and the ids
    query has no fused score). boost stays pending.
26. **Get by id within a slice.** An ids query with the slice filter on `_search` (size the number of keys); the runtime
    returns the records in the order of the keys, as `_mget` does.
27. **Scroll slices.** `slice {id, max}` needs a scroll or a point in time; the runtime opens a point in time on the index,
    searches `/_search` with `pit.id` (the index is left out of the path) and closes it
    (`open_point_in_time.json`, `close_point_in_time.json`). Without a scroll the server slices with a DocIdSliceQuery
    (`server/src/main/java/org/elasticsearch/search/slice/SliceBuilder.java`, `createSliceQuery`), so which records a slice
    holds is the server's; the slices of one count together hold every record. `slice 0 of 1` sends no slice.
28. **Update from records.** `_bulk` update operations with `doc` and without `doc_as_upsert` (runtime op `patch`). An
    update of a missing document without an upsert raises DocumentMissingException
    (`server/src/main/java/org/elasticsearch/action/update/UpdateHelper.java`, `prepareUpsert`); the runtime does not count
    such a record. `ids` keep the records whose key is listed (the validator requires ids or where on an update); a
    filter, a slice, field clauses, if-version and mode replace are unsupported (bulk operations address documents by id).

29. **Element conditions**: `within F ( condition )` on a vector search. A record qualifies
    when at least one element of the nested field F satisfies the whole condition, every predicate on the same element
    (SEMANTICS.md, FilterBlock: "an element predicate tests that some element of an array of structs satisfies a
    condition"), which is the meaning of the filter predicate `any F ( condition )` this generator already maps; `within F`
    without a condition asks for an element. The clause becomes the same nested query (`{"nested": {"path": F, "query":
    ...}}`, `match_all` below F without a condition) and joins the search's filters, so it restricts the candidates before
    the top k (https://www.elastic.co/docs/reference/query-languages/query-dsl/query-dsl-nested-query; the knn `filter` of rest-api-spec search.json at v9.5.6); the score stays the similarity of the search's vector field. F must be a nested field (a nested
    mapping), as for `any`. `collapse` and `collapse-k` combine element scores and are unsupported: an element carries no
    vector a search can name (`using` resolves among the fields of the collection), and Elasticsearch has no multi-vector
    fields; the frozen grammar gives element scores only to a multi-vector field. Arrays of structs reach the index
    through a JSON Lines file (`environment/shelf.jsonl`, read by `bulk-import`), because a record literal has no object
    form (SEMANTICS.md, RecordSource): the row needs no grammar change. Not taken: a kNN search inside the nested field, which scores the elements' vectors. `spec/conformance/elasticsearch_coverage` runs it on the server.

30. **Prefetch stages**, concealed, with pgvector's meaning (its MAPPING.md note 34, the meaning
    of Qdrant's prefetch): each stage is a nearest-neighbour search of its own input (else the
    search's) on its own vector field (else the search's), with its own filter and limit, among the documents its nested
    stages return; the search ranks only the documents of its top-level stages. The generator writes each stage as a knn
    search body (`k` and `size` the stage limit, `_source` false) and the search's filter gains an `ids` query whose values
    are the call `rt.staged(index, bodies)`: the runtime runs the stage bodies in order and returns their `_id` values in stage
    order, each once. A nested stage is the same call inside the stage body's filter, so the stages run depth first before
    the search. No stage document leaves an empty `ids` list, which Elasticsearch rewrites to `match_none` (IdsQueryBuilder.java
    at v9.5.6, doRewrite: "if (ids.isEmpty()) return new MatchNoneQueryBuilder"), so the search has no hits. A knn filter is a
    pre-filter (rest-api-spec search.json, knn `filter`): the search's k nearest are taken among the stage documents. A stage's
    weight and params are listed as ignored, as pgvector and LanceDB list them
    ; unsupported: another metric than the field's, a stage on a sparse field, a stage with other than
    vector input, prefetch stages on a query by stored vector (id input) and with the post_filter strategy (the stages
    restrict what the search ranks). Verified on the es stub in Python, TypeScript and Java (identical results and requests);
    the results of vectorStaged and vectorNested of `spec/conformance/elasticsearch_coverage2` equal LanceDB's real recording
    of the same statements (lancedb_coverage).

31. **Boost on a hybrid search**, concealed, through the shared result-shape module
    (generator/common/shapes; contract, pipeline and window rule in its README.md), as MongoDB and OpenSearch close it: the
    runtime fusion (note 25) keeps the fused records of the candidate window (ten times limit plus offset, or the mmr
    candidates) with offset 0 and no bounds (the legs keep their limits, limit plus offset by default, as on MongoDB, its note
    20), every leg's `_source` also includes the fields the module reads (group, sort,
    boost and aggregation fields) and, with mmr, the diversity vector; then `rt.shape` hands them to the module, which applies
    the boost functions to the fused score with their combine and apply modes (multiply) and
    runs the statement's other result clauses (offset, bounds, groups, mmr, sort, totals, aggregations) on the window. Window
    rule, diverged from note 25: totals, aggregations, groups and boosts cover the window, not every fused record. Highlights
    and explanations of the legs pass through (`highlight`, `explanation`). The generated projects now carry the module
    (`vecdsl_shapes.py`, `vecdslShapes.ts`, `Shapes.java`), one file more per language. A hybrid search without boost keeps
    its output byte for byte. Verified on the es stub in three languages (identical results), and on the
    server.
    Whole numbers beyond 2^53 - 1 in Python and Java: the module compares numbers as doubles, so the runtime hands it a
    stand-in for each such value and puts the values back into its answer; groups, terms, `min` and `max` are exact, and a
    sum over them is refused. An aggregation that the server computes is a double (its `min`, `max` and `sum` are rounded
    beyond 2^53 - 1).

32. **Field limits**, concealed: the runtime checks the declared limits
    before each write, as on Qdrant, Weaviate, Chroma and Pinecone, with the same messages ("<field> has <k> items; at
    most <n> are allowed", "<field> is larger than <n> bytes"). No ingest pipeline: Elasticsearch applies a pipeline to an update
    only through doc_as_upsert or the upsert document (TransportBulkAction.getIndexWriteRequest, v9.5.6, lines 404-409), so the partial
    update of the runtime (bulk `update` with `doc`) would bypass it; the check runs in the runtime instead, which sees
    every value a statement writes, and the partial update path is unchanged. array_len is max_items of an array field (a
    single value counts as one item), max_size the UTF-8 bytes of a varchar or text value (pgvector's octet_length).
    Checked: insert, upsert, update from records and bulk import through the runtime (every record, merged with the
    index's defaults, before the first `_bulk` request, so nothing is written when one record breaks a limit), update with
    set (`check_limits` on the assigned values before the update request) and the default fill of an added field.
    vector_dim equal to the declared dimension is the mapping's `dims`; another value is refused. Refused with a message:
    array-append on a field with a limit (the runtime sees the appended items, not the stored array), array_len on a
    non-array, max_size on other types, limits of sub-fields, a limit outside a field declaration. Writes that do not pass
    through EvolVEC are not checked: this is what concealed means, and the default policy reports the row as a warning.

33. **max-length checked by the runtime, no ignore_above**,
    concealed. A field's `max-length` was `ignore_above` in the mapping: a longer value was stored but not indexed as a
    keyword, so an exact filter missed it without a message. Now `max-length` is the limit's `max_length` (characters),
    checked before each write as the field limits of note 32 are, with the Qdrant runtime's message, and the mapping has
    no `ignore_above` for it (the keyword sub-field of a full-text field keeps 8191 when no max-length is written).
    A write from outside EvolVEC is then indexed, or rejected by Elasticsearch when a term is longer than Lucene's limit of
    32766 bytes (`IndexWriter.MAX_TERM_LENGTH`; the document fails with `max_bytes_length_exceeded_exception`, "Document
    contains at least one immense term"), never stored unfindable. verified on 9.5.6 before the mapping
    changes; `ElasticsearchIndex.IGNORE_ABOVE` restores the old mapping beside the runtime check if the probe finds otherwise.
    `max-length` on a sub-field is refused (the runtime checks top-level fields). An array-append on a field with a
    max-length is refused as for the other limits (note 32).

## CSV files, hybrid legs and imports in a transaction

34. **CSV files.** The runtime reads the file. With format csv the first record names the fields, an unknown column or
    a record of another length is an error, an empty cell is null, and each cell is typed by its field (numbers,
    booleans, JSON for vectors, arrays and objects, text otherwise).
35. **Vector legs.** An exact leg, a leg with another metric and a sparse leg send the query the vector search sends
    for the same clauses. A leg's filter and the search's filter both hold for the leg; the bounds of a vector leg are
    a condition on the leg's canonical similarity after the leg's limit, so ranks and normalization count the records
    within them (DuckDB note 45).
36. **Options of a payload index.** `prefix-match` of a `full_text` index that the collection declares is `index_prefixes: {}` of the
    text field, which also indexes the first 2 to 5 characters of each word (https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/index-prefixes);
    a prefix query returns the same records with or without it. An index created after its field cannot take the option and is refused.
    On a keyword index the option is concealed: the terms of a keyword field are sorted, so a prefix is a range of them. `lowercase` of a
    `full_text` index is concealed, because every analyzer of the generated mappings lowercases. `lowercase` of a keyword index is
    refused, as on Weaviate and MongoDB: a normalizer applies to the query too, so `eq "Abc"` would match `abc`, and groups and
    facets would return the values in lower case.
37. **An index a later statement creates** (`create c if-not-exists with { create vector-index ... }`) sends its family,
    max-degree, build-candidates and quantization with `PUT /<index>/_mapping`, as the index declared with the collection
    does, and its `search-candidates` serve the searches that name no candidates. A `dense_vector` field has one index, so
    the statement changes it: Elasticsearch accepts a step up only (`flat`, `int8_flat`, `int4_flat`, `bbq_flat`, `hnsw`,
    `int8_hnsw`, `int4_hnsw`, `bbq_hnsw`; `DenseVectorFieldMapper` 9.5.6) and never a smaller `m`, so a step down and a
    smaller max-degree are refused before execution, and so is another metric than the field's. Segments written before
    the statement keep their graph until they are merged; `compact` merges them.

## Server findings

Behavior observed on the server at the pinned version that the documentation does not state, with the change it led to.

1. **Alias drop.** `remove` with `index: *` and `must_exist: true` fails on the first index without the alias. Change:
   `drop <alias>` is `DELETE /*,-.*/_alias/<name>` (404 only when no index has it; `if-exists` ignores it).
2. **Grouped kNN search.** Collapse `inner_hits` rerun the request's query; a top-level `knn` section is not part of it,
   so the inner hits scored 0. Change: a grouped search sends a `knn` query instead of the top-level section.
3. **Bit vectors.** Elasticsearch 9 reads a string vector in a document as base64 but a string `query_vector` as hex, so
   hex documents were stored as other bits. Change: bit vectors are arrays of signed bytes in documents and queries.
4. **A force merge is invisible until a refresh.** `_forcemerge` returns when the merge is done, but searches keep the
   old segments until the next refresh (`refresh_interval`, 1 s). Found on OpenSearch 3.9.0 on 24 Nov 2026 (OpenSearch
   generator, server finding 8: `opensearch_full`'s `hybridRrf` and `hybridMarked` changed order between runs when two
   documents with equal BM25 scores came back in the order of the old segments, then of the merged one); Elasticsearch
   shares the Lucene refresh model and the generator sent the same request, and the `_forcemerge` API's documentation
   does not say that the merged segment is searchable before a refresh. Not yet reproduced on an Elasticsearch server
   (three runs of the TCK). Change: a synchronous `compact` and `rebuild-index` end with
   `POST /<index>/_refresh` in all three host languages, so every later statement of the execution sees the merged
   segment (VDBC D26, SPEC 6.4 "Execution" item 9); an `async` compact returns at once and sends no refresh.

## Generated keys

A collection declared `auto-id` gives its records their keys. An insert returns them in the order of its records
(`generated_keys` in the result of the generated program, `StatementResult.generated_keys()` in VDBC); a bulk import only
counts them. Running an insert again stores its records again, under new keys. An upsert, an `on-conflict` other than error
and a record that brings a key are refused, because each of them needs a key that the writer chose.

- A varchar, text or uuid key gets a random UUID (version 4) of 36 characters. The program makes the key and
  not the server: the key is also a field of the document, by which filters, sorts and cursors find it, and an `_id` that the
  server assigns is not in the source.
- A whole-number key is refused: the engine has no sequence, and a counter kept by the programs could give two writers the same number.
- Every record has its key before the first request. The client is
  set to repeat no request; a request that a proxy repeats meets the documents it wrote
  and ends with an error; it stores nothing twice.
- An insert that ends with an error can have stored some of its batches; the error names no keys. Look for the records before
  you run the insert again.
- A clone holds the keys of its source as data.

## Known limitations

- Basic license only: RRF and linear retrievers, inference and rerankers raise Unsupported; hybrid fusion
  runs in the runtime.
- Boosted vector scores are Elasticsearch's function_score `_score`, not the D3 similarity.
- A cursor page reads the first 1000 hits; a cursor further down gives no hits.
- The BM25 scores depend on Lucene's segment statistics; the same program can score differently after merges.
- Not generated in 2.0, each refused with its way out in COVERAGE.md: sharding and partitions by key, hash or range,
  and sub-partitions (`Cluster`, `Partition`); custom (`Function`); lowercase of a keyword index (`PayloadIndex`).
