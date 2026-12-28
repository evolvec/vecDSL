# vecDSL to Vespa: mapping notes

Vespa 8.781.11 (`vespaengine/vespa:8.781.11`), one node. Each note names the construct, the requests the generator builds and the
reference that fixes the behavior. COVERAGE.md has one row per grammar construct; this file explains the choices behind the rows.
Abbreviations: `DOCS` = https://docs.vespa.ai/en/ (checked against the documentation repository at commit
7acd7ad152f0ce1eb2d087153ffdaffe403bfe9e), `SRC` = https://github.com/vespa-engine/vespa/blob/v8.781.11/. "ES" and "OS" name the
Elasticsearch and OpenSearch generators, the two other engines with a query language and BM25; each note says where Vespa agrees
with them and where it diverges.

## Application package

1. **The program owns one application.** Vespa has no "create index" request: schemas, rank profiles and clusters live in an
   application package that the config server deploys as a whole (DOCS `reference/api/deploy-v2.html#prepareandactivate`). The
   generator therefore tracks the package as the script's statements change it and every DDL statement deploys the complete
   package: `services.xml`, `schemas/<type>.sd` for every collection that exists at that point, and the default query profile. The
   runtime zips the files and POSTs them to `/application/v2/tenant/default/prepareandactivate`. Diverges from ES and OS, which
   create and change one index per request. Consequence: a program replaces whatever application was deployed on the node before.
2. **services.xml.** One container cluster `default` with `<document-api/>` and `<search/>`, one content cluster `vecdsl` with every
   document type in `mode="index"`, one node `node1` and `min-redundancy` 1. No `hosts.xml`: a package without one is deployed on
   the config server's own host (`SRC/config-model/src/main/java/com/yahoo/config/model/provision/SingleNodeProvisioner.java`).
   The query profile `default` raises `maxHits` to 10000 and `maxOffset` to 100000 so that scrolls and id selections page in 1000s
   (DOCS `reference/querying/query-profiles.html`).
3. **Created and dropped types are checked by the runtime.** Before deploying, the runtime reads the active package
   (`GET .../content/schemas/`, DOCS `reference/api/deploy-v2.html#get-application-content`): `create` of an existing type fails unless
   `if-not-exists`, `drop` of a missing type fails unless `if-exists`. A drop first deletes the type's documents (document/v1
   delete where the selection is true, DOCS `reference/api/document-v1.html#delete-where`) and deploys with a
   `validation-overrides.xml` that allows `schema-removal` until tomorrow (the runtime fills the date; DOCS
   `reference/applications/validation-overrides.html`). When the last schema is dropped the runtime deletes the application
   (`DELETE /application/v2/tenant/default/application/default`, DOCS `reference/api/deploy-v2.html#delete-application`).
4. **Waiting for a deployment.** After activation the runtime polls `serviceconverge` until `converged` is true and
   `currentGeneration` is at least the deployed session id (600 s limit), then `/status.html` and a query of each new document
   type, and a document/v1 GET (300 s limit). Polls run every 2 s; 429 and 503 answers are retried for up to 60 s. Every wait names
   what it waits for and its limit in its error message.

## Data model

5. **Collections are document types; ids are `id:vecdsl:<type>::<key>`.** The key field's value is the user part of the document
   id (DOCS `schemas/documents.html#id-scheme`); the namespace part is the constant `vecdsl`. Logical database `d` prefixes the
   document type: `d_<collection>`. Agrees with ES and OS (index name prefixes).
6. **Fields.** int, bigint, int8, float, double: `int`, `long`, `byte`, `float`, `double` attributes; bool: `bool`; varchar, text,
   uuid and the date types: `string` attributes with `match: cased` (exact, case-sensitive, as on the other targets); arrays:
   `array<...>`; a payload index adds `attribute: fast-search` (DOCS `reference/schemas/schemas.html#field`). A full-text field is an
   `index` field with `index: enable-bm25` plus a synthetic attribute `vecdsl_exact_<f>` (`indexing: input f | attribute`) that serves
   equality, `in` and `like` (DOCS `basics/schemas.html#synthetic-fields`). Agrees with ES and OS (a keyword sub-field).
7. **Vector fields** are `tensor<cell>(x[dim])` attributes with `distance-metric`: cosine `angular` (`prenormalized-angular` for
   normalized vectors), euclidean `euclidean`, dot `dotproduct`, hamming `hamming`; cells float, bfloat16, double, int8 (DOCS
   `reference/schemas/schemas.html#tensor`, `#distance-metric`); sparse, multi-vector and binary fields: note 51. An hnsw or auto index adds `index` to the indexing statement and an
   `index { hnsw { max-links-per-node, neighbors-to-explore-at-insert } }` block when the script sets either value; without an index
   the attribute is searched exactly (DOCS `reference/schemas/schemas.html#index-hnsw`). float16 and uint8 have no Vespa cell type.
8. **Tenants, namespaces and partitions** are hidden `string` attributes `vecdsl_tenant`, `vecdsl_namespace`, `vecdsl_partition` with
   fast-search, written into each document and added to every filter (`vecdsl_tenant contains @p`). A partitioned collection writes
   `_default` when no partition is named. The id namespace (`id:<tenant>:...`) is not used, because a query cannot
   filter on it (only document selections can). Agrees with ES and OS (hidden keyword fields).
9. **TTL.** A collection that any statement gives a ttl gets a hidden `long` attribute `vecdsl_expires` (epoch seconds); every write
   sets it to now plus the ttl, or to 253402300799 without one. The content cluster has `garbage-collection="true"` and the document
   selection `<type>.vecdsl_expires > now()`, which removes expired documents (DOCS `schemas/documents.html#document-expiry`, DOCS
   `reference/applications/services/content.html#documents.garbage-collection`); because collection runs periodically, every query,
   count and get also skips documents with `vecdsl_expires <= now` (the runtime binds `@vecdsl_now`). `alter ... set ttl` updates
   `vecdsl_expires` of every document (update where, DOCS `reference/api/document-v1.html#update-where`). Diverges from ES and OS,
   which have no document TTL.
10. **if-version** adds a hidden `long` attribute `vecdsl_version` to the collection: a put sets 1, every update increments it, and an
    update with `if-version n` carries the test-and-set condition `<type>.vecdsl_version==n` (DOCS
    `reference/schemas/document-json-format.html#test-and-set`); a 412 answer is a version conflict. ES and OS use `if_seq_no`.

## Writes

11. **Insert** reads every id first (document/v1 GET) and fails before writing if one exists; each put then carries
    `"condition": "false", "create": true`, which fails with 412 if a concurrent writer created the document (DOCS
    `reference/api/document-v1.html#condition`, `#create`). `on-conflict ignore` skips 412 answers; `update` and `replace` and upsert
    send a plain put, which replaces the document. Vector sizes are checked before the first request.
12. **Updates** are partial updates: `assign` for set, `add` for array-append, `remove` for array-remove, `assign null` for
    remove-fields and for the fields `mode replace` does not set (DOCS `reference/schemas/document-json-format.html#update-operations`,
    `#clearing-a-field`). Every update has the condition `<type>` (or the version test), so an update of a missing document answers
    412 and is not counted. Agrees with ES and OS on the result shape (`update_count`).
13. **Filtered update and delete** select the keys with a query (`select * from <type> where <filter> order by <key>`, 1000 hits per
    page, `limit` stops after n keys) and then write each document by id. document/v1 update where and delete where are not
    used: their document selection has its own expression language without query parameters, so values would be written into
    the selection text.
14. **Bulk import** reads a local JSON array or JSON Lines file and puts each record. document/v1 takes one document per request,
    so `batch` is listed as ignored; the feed client (`vespa feed`) is a separate tool the programs do not depend on.
15. **Acknowledged writes are visible and durable**: Vespa acknowledges a put after the transaction log has it and the document is
    searchable (DOCS `writing/reads-and-writes.html`). `wait`, `flush`, `load`, `compact` and `await-index` therefore need no request
    beyond an existence check, and `await-index` waits for a converging deployment. ES and OS need `refresh`.

## Queries

16. **Every value is a query parameter.** The YQL text holds field names, document types, operators and numbers the generator
    writes; every value from the script or the caller is a request property `pN` referenced as `@pN`. Vespa substitutes a referenced
    value as a single term and never parses it as query syntax (DOCS `reference/querying/yql.html#parameter-substitution`,
    `SRC/container-search/src/main/java/com/yahoo/search/yql/YqlParser.java`). The runtime checks that each text, number and flag
    parameter has its type before sending. A list (`in`, `contains_any`) becomes `or` of one parameter per item, because a list
    parameter is split without quoting (`SRC/container-search/src/main/java/com/yahoo/search/yql/ParameterListParser.java`).
    ES and OS reach the same safety with JSON query DSL values.
17. **Filters.** Comparisons on numeric attributes (`<`, `<=`, `>`, `>=`, `=`), `between` as two inclusive comparisons, equality and
    `in` on string attributes as `contains` (exact on `match: cased`), `like 'x%'` as `contains ({prefix: true}@p)` on the exact
    attribute, other `like` patterns as `matches` (note 52), text operators as `userInput` over the full-text field, `not x` as `(true and !(x))` because YQL needs a positive
    term next to a negation (DOCS `reference/querying/yql.html#not`). No missing-value test exists in YQL, so `is_null` and
    `is_not_null` are unsupported (ES and OS have `exists`).
18. **Vector search** is `({targetHits: k}nearestNeighbor(<field>, vecdsl_q))` with the rank profile `vecdsl_nn_<field>`, whose
    first phase is `closeness(field,<field>)` and whose match feature is `distance(field,<field>)` (DOCS
    `reference/querying/yql.html#nearestneighbor`, `reference/schemas/schemas.html#match-features`). The query vector is
    `input.query(vecdsl_q)`. `targetHits` is limit plus offset; `candidates`, the index's `search-candidates` or the extension key
    `explore_additional_hits` give `hnsw.exploreAdditionalHits`; `exact` gives `approximate: false`; `filter-strategy` sets
    `ranking.matching.postFilterThreshold` (pre_filter 1, post_filter 0, DOCS `reference/api/query.html#ranking.matching`); a
    timeout sets `timeout` and disables the soft timeout so that a late query fails instead of returning partial hits.
    Without one, Vespa's default of 0.5 seconds holds with the soft timeout, and a late query is answered from a part of the documents.
    Every query therefore reads `root.coverage`: a result that is not full is an error with Vespa's reasons
    (DOCS graceful-degradation.html).
19. **Scores (D3).** The runtime converts the distance match feature: cosine `cos(d)` (d is the angle), euclidean and hamming `-d`,
    dot `-d` (Vespa's dotproduct distance is the negated dot product). The distance of `prenormalized-angular` is `1 - cos`, not the
    angle, so the rank profile of a `normalized` field returns the match feature `vecdsl_similarity`, `1.0 - distance(field,f)`,
    which is the score (DOCS `reference/schemas/schemas.html#prenormalized-angular`). `score native` returns the relevance, `closeness = 1/(1+d)`.
    A `bounds min` becomes `distanceThreshold` (cosine `acos(min)`, or `1 - min` for a normalized field, others `-min`, DOCS
    `reference/querying/yql.html#distancethreshold`) and is checked again on the converted score; `max` is checked in the runtime.
    ES and OS convert their transformed similarities in the same place.
20. **Keyword search** is `({defaultIndex: "<field>", grammar.composite: "and|or|phrase", grammar.tokenization: "linguistics",
    grammar.syntax: "none"}userInput(@p))` per searched field, joined with `or`, ranked by the profile `vecdsl_text`: the first phase is
    the sum of `query(vecdsl_w_<field>) * bm25(<field>)` over the full-text fields, so field boosts are query inputs and a field
    that is not searched weighs 0 (DOCS `reference/querying/yql.html#userinput`, DOCS `ranking/bm25.html`). Analyzer `bm25-k1` and
    `bm25-b` become `rank-properties` `bm25(<field>).k1` and `.b`. Agrees with ES and OS (BM25, boosts); diverges in that Vespa
    stems with its default linguistics (English) and removes no stop words.
21. **Hybrid search is fused in the runtime**, one query per leg, with D3's rrf (`1/(k + rank)`, ranks from 1), weighted and
    relative_score. Vespa's `reciprocal_rank_fusion` global-phase function ranks the union of the first-phase hits by every listed
    score, including documents that a leg did not retrieve, which is not D3's per-leg rank. Agrees with ES and OS (both fuse in
    the runtime).
22. **Recommend** uses Qdrant's average-vector strategy (2 avg(positive) - avg(negative)) computed in the runtime from the stored
    vectors (document/v1 GET), excluding the example ids. Agrees with ES and OS.
23. **count** is the `totalCount` of a query with `hits: 0`; `with-total` adds such a count of the filter. **scroll** sorts by the
    sort clauses and the key (`order by price desc, id asc`), and without a limit reads every page. **sample** uses the rank
    profile `vecdsl_random` (the `random` rank feature, DOCS `reference/ranking/rank-features.html`) or the key order. Names of
    tenants, namespaces and partitions are the groups of their hidden attributes (`all(group(vecdsl_tenant) max(1000)
    each(output(count())))`, DOCS `reference/querying/grouping-language.html`).
24. **get** reads each id with document/v1 GET and checks tenant, namespace, partition and expiry on the returned document.

## Extensions

25. **Rank profiles** (`extension vespa { rank-profile ... }` in a collection) are written into the schema as declared: inputs,
    functions, first, second and global phase, rerank-count, match and summary features, `num-threads-per-search` (DOCS
    `reference/schemas/schemas.html#rank-profile`). The prefix `vecdsl_` is reserved. A query selects one with
    `extension vespa { rank <profile> }` (`ranking.profile`); a vector search needs the profile input `query(vecdsl_q)`, and its
    scores are native.
26. **Query settings** by key on searches: `explore_additional_hits`, `post_filter_threshold`, `approximate_threshold`,
    `filter_first_threshold`, `filter_first_exploration`, `target_hits_max_adjustment_factor` (DOCS
    `reference/api/query.html#ranking.matching`). Other keys and keys on writes are rejected by name.

## Operations and limits

27. **rebuild-index** starts reindexing of the document type (`POST .../reindex?documentType=<type>`) and waits until its status
    is successful (DOCS `reference/api/deploy-v2.html#reindex`, DOCS `operations/reindexing.html`). The reindexing status keeps
    the last run of each type, so the runtime reads the type's `readyMillis` before the trigger and counts a run only once the
    type has left `pending` and its `readyMillis` differs from that value (VDBC D26: a later statement sees the reindexed
    documents).
    The server reports it in
    the `pending` and `ready` members of the reindexing status of Vespa 8.781.11.
28. **Schema changes that need a content node restart** are unsupported: adding or removing an HNSW index on an existing field and
    adding or removing fast-search take effect only after the search node restarts (DOCS
    `reference/schemas/schemas.html#changes-that-require-restart-but-not-re-feed`), and a running application offers no restart
    through its HTTP APIs. Adding and removing fields deploy without a restart or re-feed. Removed fields keep their data on the
    content node until it is compacted away; the generated method says so.
29. **Not there.** Aliases (a schema has no alias), transactions (each document operation is atomic on its own), users and roles
    (Vespa authorizes clients by mTLS certificates, DOCS `reference/security/mtls.html`), release, per-schema storage settings,
    metrics objects, backup schedules. Generation pending (Vespa features exist): snapshots and restore (visit), clone and renames
    (deploy plus visit), embedders, generative search, struct, map, geo and bytes fields,
    sort, group-by, aggregate, highlight, explain, cursor, mmr, boost, prefetch and the fuzzy term type.

## Result shapes, slop and slices

References are the Vespa documentation pages at https://docs.vespa.ai/en/, read on 2026-11-15.

30. **explain** is `ranking.listFeatures: true` in the query body: "Set to true to request all rank-features to be calculated and
    returned"; they arrive in the summary field `rankfeatures` (`reference/api/query.html#ranking.listFeatures`). The runtime puts that
    field into the hit as `explanation`. The same page calls it a feature dump for training and advises against production use; vecDSL's
    explain is a diagnostic clause, so the dump is what it asks for. Hybrid search sets it on every leg and reports the legs' features in
    leg order (null where a leg did not return the hit).
31. **slop** maps to `userInput` with `grammar.composite` near (a match with operator and) or onear (a phrase) and the annotation
    `distance` = slop + 1: the YQL reference gives "distance (for near/oNear)" among the userInput annotations, near "matches if all
    argument terms occur within the specified distance, in any order", onear requires the query order, and distance is the "Maximum
    position difference for terms to match" (default 2) (`reference/querying/yql.html`, sections userInput, near, onear). Adjacent
    terms differ by one position, so slop 0 is distance 1. A match with operator or, the default, has no distance:
    unsupported; write `operator and` or `text-query phrase`.
32. **fuzziness, text-query fuzzy and the fuzzy text operator** are unsupported: the fuzzy operator supports "Only string attribute
    fields in documents ... (single, array or weightedset)" (`reference/querying/yql.html#fuzzy`); a keyword search and the text
    operators address index fields (enable-bm25), whose terms fuzzy cannot reach. The exact companion attribute `vecdsl_exact_<f>`
    holds the whole value, so fuzzy over it would compare the whole title with the query, which is not vecDSL's term fuzziness.
33. **highlight** reads a document summary (`reference/schemas/schemas.html#document-summary`, `querying/document-summaries.html`).
    Every schema with full-text fields gets `document-summary vecdsl_highlight` listing every document field and, per full-text field
    f, `summary vecdsl_hl_<f> { source: f  bolding: on }`. Bolding is to "Highlight matching query terms in the summary", the default
    element is `<hi>`, and it is "only supported for index fields of type string or array<string>"; bolding is "Contained in field or
    summary" (`#bolding`). A highlighted search sends `presentation.summary: vecdsl_highlight`; the hit carries
    `highlight: {f: [text]}` (one fragment per field, the shape of the Elasticsearch and pgvector targets). A separate summary keeps
    the default summary unbolded for every other query. Highlight on a field that is not full-text: unsupported.
34. **sort** orders the hits the search selected by relevance, in the runtime: the keys in order, missing values last, the earlier order
    breaking ties; `sort-by relevance` sorts by the score. YQL `order by` "overrides that ordering" (`yql.html#order-by`), which for a
    keyword search sorts every match and drops the relevance selection; the pgvector generator (sort the selected hits) is the meaning
    vecDSL's targets share. Full-text, vector and array fields: unsupported, as for scroll.
35. **cursor** is the key of the last hit of the previous page. Vespa's paging is `hits` and `offset`
    (`reference/api/query.html#hits`, `#offset`; the query profile raises maxHits to 10000 and maxOffset to 100000). The query reads the
    first 1000 hits of its order (nearestNeighbor targetHits 1000) and the runtime returns the hits after the cursor record, then
    offset and limit; a cursor whose record is not among them returns no hits, as in pgvector (a NULL comparison). A scroll pages in
    its total order (sort keys, then the key) until it passes the cursor record.
36. **group-by** is Vespa grouping in the same query: `| all(group(f) max(groups) each(max(m) each(output(summary()))))` with
    `hits: 0` (`reference/querying/grouping-language.html`); the groups come in the default order "-max(relevance())" (`#order--max`),
    each with its best m hits. Grouping covers the documents the query matches; for nearestNeighbor these are the targetHits nearest,
    and the generator sets targetHits to the window below (Qdrant's groups are drawn from a candidate list the same way).
    A full-text field groups by its exact attribute; array fields are unsupported, because grouping treats "each element ... as if
    they were all individual values in separate documents" (`#multivalue-attributes`). Results are `[{group, hits}]`, offset counts
    groups. A hybrid search groups the fused hits in the runtime (fusion runs there). A cursor or sort with group-by: unsupported.
    The window is 10,000 documents, or the written `candidates`, and the statement reports it as concealed (T32 in
    spec/TARGET-DEFINED.md). A document without the group field is in the group of the value Vespa keeps for a missing one (an
    empty string, or the undefined number of the type), which the report says when the field is nullable (T19).
37. **with-total of a hybrid search** is one count query of the union of the legs: a vector leg matches its filter (nearestNeighbor
    ranks every document that passes it), a keyword leg its text and filter; the totalCount of a query with hits 0 is exact for such
    conditions (`reference/api/query.html#hits`).
38. **scroll slices** are pgvector's (its MAPPING note 35): slice i of n holds the records whose key text's md5, in its
    first 28 bits, is i modulo n. The runtime pages the scroll in key order and keeps the slice's hits, so the slices are disjoint,
    cover the collection and are the same on every target.


## Connection strings

39. **A connection uri is an http or https URL; a uri without a scheme is read as `http://<uri>`** (`https://<uri>` with
    `tls`), the scheme a host and port without one get from `host` and `port` (the URL the generator builds from them).
    The query and document API URL of the program and the config server URL come from that one reading
    (`VespaGenerator.endpoint`): the URL is the uri so read, the config server URL its scheme and host with port 19071.
    A uri that does not parse as a URL with a host, or whose scheme is not http or https (`grpc://`, `mongodb://`), makes
    the connection statement raise "the connection uri ...; Vespa programs take an http or https URL with a host, or
    host:port (read as http://host:port)", and the program keeps the uri as written and the default config server URL.
    Until this note `configUrl` parsed the uri with `java.net.URI.create`, which throws on `127.0.0.1:1521/FREEPDB1`
    (an Oracle Easy Connect string: "Illegal character in scheme name") and on a uri with a space, so `vecdsl gen` ended
    with exit 3; `localhost:8080` parsed with the scheme `localhost` and no host, so the program used the default config
    server URL and the unusable query URL `localhost:8080`. Vespa's APIs are HTTP (DOCS `reference/api/query.html`,
    `reference/api/document-v1.html`, `reference/api/deploy-v2.html`); a uri without a scheme is accepted, so the
    common `host:port` works.

## The shared result-shape module

40. **mmr, boost and aggregate** (concealed) go through the shared result-shape module
    (`generator/common/shapes/README.md`; `vecdsl_shapes.py`, `vecdslShapes.ts`, `Shapes.java` next to the runtime in every
    generated project). A search that writes one of them sends one query (`rt.search`, or `rt.hybrid` with its legs) whose
    hits and nearestNeighbor targetHits are the module's window, ten times limit plus offset (mmr: max(candidates, limit plus
    offset)), from the first hit, with `shaped`: the runtime returns every hit as a candidate `{key, score, fields, vectors}`
    (the unrounded canonical score, the output fields and the fields the spec reads, the vector fields and the diversity
    field read through the summary as short-value tensors, the highlight and explanation) without bounds, cursor, sort,
    grouping and paging, and `rt.shape(candidates, spec)` applies the clauses in the module's order. With with-total or
    aggregate every match is a candidate: hits and targetHits are maxHits (10000, the generated query profile) with
    `approximate: false`, and the runtime runs the search's count query and stops with an error when more documents match than
    it read; total and aggregations then count every match within the score bounds, as the pgvector generator does (decision
    40). A boost and a cursor rank the window, not every match (the module's divergence from pgvector, README section 3).
    Boosts combine and apply with the defaults (multiply, multiply). Not taken: YQL grouping for aggregations
    (the match set of nearestNeighbor is its targetHits nearest documents, and grouping gives no percentiles or histograms of
    the module's kinds), and a rank profile per boosted search (it changes the application package, D39, and computes the
    boost in float in the first phase). The application package is unchanged, so no deployment follows. A search without
    these clauses keeps its request byte for byte (vespa_demo: the same 29 requests in the three languages before and after).
    A hybrid count whose vector leg has no filter is `where true` and binds no leg text. Verified on the
    stub of 14 Nov (spec/conformance/vespa_coverage, 21 statements, the same 59 requests in the three languages)
    and on Vespa 8.781.11.

## The bulk feed, snapshots and file resources

41. **A bulk import keeps 16 documents in flight**. document/v1 takes one
    document per request and "is designed for high concurrency and can easily handle thousands of concurrent requests"
    (`performance/http2.html`); the vendor's own clients feed many operations at once (`clients/vespa-feed-client.html`,
    `reference/clients/vespa-cli/vespa_feed.html`, `--inflight`). The runtimes send the same request per document as before
    (POST of `{"fields": ...}`, with `"condition": "false", "create": true` for the policies error and ignore), FEED_WINDOW = 16
    at a time: Python workers on kept-alive `http.client` connections of the standard library (the runtime pins no SDK,
    so not pyvespa), TypeScript fetch (undici keeps its connections), Java `HttpClient`. The existence check of the policy
    error goes through the same window. The first failure in file order is raised once the requests in flight are answered,
    with the mapping of the sequential path; documents after it that were already in flight may be written (at most the
    window). The call returns only when every document is acknowledged, so the visibility of D26 (a write acknowledged when
    searchable, note 15) is unchanged. An insert keeps one request after the other. The `parallel` clause stays listed as
    ignored.
42. **close() of the runtime client stops a running feed**. D33 abandons a statement at its deadline
    and closes an owned client under it after a grace; Vespa has no request that cancels an in-flight document operation, so
    the stop is the client's: close() sets a flag that no feed sends past (each worker checks it before its next document,
    and the 429 and 503 retries stop waiting), waits until the feeds of the client have ended, at most 20 s (below
    `deadline.closeMs`), and only then returns; the feed's own call ends with "the client was closed while the feed ran".
    In Java the flag and the feed counter are JDK types (`AtomicBoolean`, `AtomicInteger`), so the Client a generated module
    adopts over the session's shares them; the core's interrupt of an abandoned call stops the Java feed as well. A
    wrapped client (not owned) is closed by the application.
43. **Snapshot, Restore, DropSnapshot (and list snapshots) are unsupported**. Restoring from a backup
    "is handled by Vespa Cloud" (`operations/data-management.html`); open-source Vespa has no snapshot request in the
    document, query or deploy APIs. A client may export documents by visiting (`vespa visit`, document/v1 visit), but that is
    a feed of the documents read while the schema may be written, not a point-in-time snapshot, so the generator does not
    present it as one.
44. **File resources are unsupported**. A file in the application package is read only by a component
    configured to read it (a linguistics component's resources, a model; `reference/applications/application-packages.html`).
    The generated packages deploy the default linguistics only (analyzers other than standard English and analyzer resources
    are refused, every model is refused: the Concept Analyzer and model rows of COVERAGE.md), so a file
    resource would be read by nothing.

## Element conditions and quantized fields

45. **Arrays of structs and element conditions**. A field `array element-type
    struct` with sub-fields becomes `field f type array<vecdsl_struct_f>` with a struct `vecdsl_struct_f` declared in the
    document and one `struct-field <member> { indexing: attribute }` per member (numbers, bool, strings with `match: cased`,
    as the other string attributes); the array is a summary field, fed and returned as a JSON array of objects. Struct-field
    attributes hold primitive values only, and arrays of structs "can only be used for matching and filtering"
    (https://docs.vespa.ai/en/reference/schemas/schemas.html#struct-field), so full-text, vector, array and nested members
    are refused. `within F ( c )` and the predicate `any F ( c )` are `F contains sameElement(c)` with the members named
    without a prefix (https://docs.vespa.ai/en/reference/querying/yql.html#sameelement): one element satisfies the whole
    condition, as a filter beside nearestNeighbor, so the score is unchanged. Inside sameElement YQL accepts
    and, or, equiv, near, onear, rank, phrase, and `!` only after `and` (the same page), so a negation (`not`, `neq`,
    `not_in`) is rendered `a and !(b)` beside a positive test of the same conjunction, and a lone negation is refused with
    the rewriting that keeps its meaning. `within` without a condition is refused: YQL has no test for a non-empty array.
    collapse and collapse-k are refused. Values are @parameters, as everywhere. Not yet measured on 8.781.11 (the
    cloud has no Vespa): the sameElement forms with `or` and `!` and parameters inside sameElement.
46. **Quantized fields through a companion field, scores exact**. Vespa has no quantization
    setting of an HNSW index; it indexes the tensor cells as stored. A quantized vector index therefore becomes a companion
    field that carries the index, while the declared field keeps its float values (an attribute without an index) and every
    score is computed from them, so a quantized index never returns a quantized score (the same treatment as for
    LanceDB). binary: a synthetic field `vecdsl_bits_f type tensor<int8>(x[dim/8])` filled by
    `input f | binarize | pack_bits | attribute | index` with distance-metric hamming (binarize replaces values by 0 or 1 with
    threshold 0; pack_bits packs 8 values per int8 cell, big-endian;
    https://docs.vespa.ai/en/reference/writing/indexing-language.html), dimension a multiple of 8. scalar bits 16: a document
    field `vecdsl_half_f type tensor<bfloat16>(x[dim])` that the runtime writes with the vector's values (Vespa converts to
    bfloat16 by truncation, server finding 1). scalar bits 8 (cosine only): `vecdsl_byte_f type tensor<int8>(x[dim])` written
    by the runtime, each vector scaled to 127 over its largest absolute value and rounded half away from zero (angles are kept,
    euclidean and dot distances are not, so other metrics are refused with the way out). The indexing language has no cast
    between cell types, which is why the scalar companions are written by the client. nearestNeighbor runs on the companion
    with the query tensor vecdsl_qb, vecdsl_qh or vecdsl_qi that the runtime derives from query(vecdsl_q) when the YQL names it;
    targetHits is multiplied by a written oversampling. The field's rank profile vecdsl_nn_f declares the function
    vecdsl_distance, the exact distance from attribute(f) and query(vecdsl_q) in the convention of the metric (the angle for
    angular, the euclidean distance, minus the dot product), ranks by it in the first phase and returns it as the match feature
    the runtime converts to the canonical score. A score bound is applied by the runtime on that score (no distanceThreshold,
    which would act on the companion's distance). An exact search runs nearestNeighbor on the declared field. Refused: product
    quantization, truncate-dim, subvectors, bits other than 1, 8 and 16, quantization on a flat index or a hamming field, and
    creating or dropping a quantization on an existing field (it moves the index, which needs a restart).

## Prefetch stages and the copy rows

47. **Prefetch stages with pgvector's semantics**. A stage is a
    nearestNeighbor query of its own: its input (else the search's; an id input reads the stored vector of the stage's field),
    its vector field (else the search's), the field's metric (another one is refused, as for a search), its search parameters
    (candidates become hnsw.exploreAdditionalHits; filter-strategy and timeout as for a search), its filter and the statement's
    tenant, namespace and partitions, with targetHits and hits equal to its limit, ranked by the field's profile
    `vecdsl_nn_<field>`. The records of a stage are those its nested stages return: the runtime runs the stages depth first,
    collects the keys of each level in stage order without repeats, and replaces the marker `{vecdsl_staged_keys}` of the level
    above with `(key = @vecdsl_k0 or ...)` for numeric keys or `(key contains @vecdsl_k0 or ...)` for string keys, the keys bound
    as request parameters (https://docs.vespa.ai/en/reference/querying/yql.html#parameter-substitution); the marker is not YQL,
    so a query sent without the replacement fails instead of matching every document. The search ranks only the records of its
    top-level stages, and its with-total and the module's candidates see the same restriction. A level whose stages return no
    record sends no query and yields no record (with-total 0). This is the meaning of pgvector's note 34 and LanceDB's note 31
    (Qdrant's prefetch): vectorStaged and vectorNested of lancedb_coverage, recorded on LanceDB 0.41.0, are statements of
    vespa_coverage3, whose recordings are compared. A stage weight is refused (under these semantics it has no meaning
    on any target; it is refused rather than listed as ignored), and so is a stage on
    another vector field without a query vector of its own when the search's input is a vector.
48. **Clone, alter rename and rename-field by visiting**. Vespa has no
    clone and no rename. The runtime function `copy` (1) deploys the package with the new document type (clone, rename) or with
    the new field beside the old one (rename-field); an existing target type fails the statement before anything is written, and
    a package Vespa refuses (for example a field type change, validation id field-type-change,
    https://docs.vespa.ai/en/reference/applications/validation-overrides.html) is a refusal that says nothing was copied and names
    the way out; (2) visits the source with document/v1 (`GET /document/v1/vecdsl/<type>/docid?cluster=vecdsl&wantedDocumentCount=100`
    and the continuation token, https://docs.vespa.ai/en/reference/api/document-v1.html#visit) and writes every document of a
    page under the target with the concurrent feed (16 in flight, note 41), or, for rename-field, assigns the new field from the
    old one with one partial update per document that has a value; (3) verifies by count: the target holds as many documents as
    were visited, and the source held the same number before and after; (4) only then deploys the package without the source
    (rename: the source's documents are deleted first, with the schema-removal override) or without the old field. Bounds: one
    page of 100 documents in memory, whatever the collection's size (streamed); time linear in the number of documents (one put
    or update each). Failure rule: a failure before the verification leaves the source
    intact and names the partial target, which a rerun after dropping it repeats. Not atomic: a write to the source during the copy
    may be missed or make the verification fail; the result's details carry the warning "not atomic on Vespa; copies N
    documents" under every policy (the concealed rows are also a VC006 finding under the policies warn and deny). The generator
    keeps the program's view: after a rename the collection's statements use the new type, after rename-field the field's new
    name. Refused with the way out: clone mode snapshot and as-of (a visit is not a point-in-time copy), cloning a deployment,
    renaming the primary key, renaming a quantized field (its companion's name is made from the field's name), a target the
    program already has.

## CSV files, hybrid legs and imports in a transaction

49. **CSV files.** The runtime reads the file. With format csv the first record names the fields, an unknown column or
    a record of another length is an error, an empty cell is null, and each cell is typed by its field (numbers,
    booleans, JSON for vectors, arrays and objects, text otherwise).
50. **Hybrid legs.** A leg's filter and the search's filter both hold for the leg; the bounds of a vector leg are a
    condition on the leg's canonical similarity after the leg's limit, so ranks and normalization count the records
    within them (DuckDB note 45). The runtime applies it before the fusion. With `with-total` or an aggregation the
    bounds of a leg are refused, because those counts are the server's.

## Sparse, multi-vector and binary fields

51. **Vectors that are not dense.** The runtime converts each value between its vecDSL form and the tensor, in the short form of
    the document JSON (DOCS `reference/schemas/document-json-format.html#tensor`); searches and gets return the vecDSL form.
    - **Sparse** (`sparse_float_vector`): `tensor<float>(t{})`, one cell per dimension, written `{"3": 0.5}` and returned as
      `{indices, values}` in the order of the dimensions. The score is the dot product over the dimensions both vectors have, in the
      rank profile: `sum(query(vecdsl_q) * attribute(f))`. The runtime also writes `vecdsl_dims_f`, an `array<long>` attribute with
      fast-search that holds the dimensions, and the search selects `vecdsl_dims_f in (...)` with the dimensions of the query (DOCS
      `reference/querying/yql.html#in`). A record that shares no dimension with the query is therefore no hit, as on Qdrant,
      Elasticsearch and OpenSearch; every hit is scored exactly. The metric is dot. `sparseTensorWand` and `sparseTensorDotProduct`
      match the same records with an index of the engine, but exist since Vespa 8.803.35 and not in the pinned version.
    - **Multi-vector** (`multivector comparator max_sim`): `tensor<cell>(p{},x[dim])` with one block per vector. The score is max_sim,
      the sum over the query vectors of the best similarity to a vector of the record:
      `sum(reduce(<similarity of each pair>, max, p), q)`, where the similarity of a pair is the cosine, the dot product or the
      negated euclidean distance. A search ranks every record that has a vector (`vecdsl_rows_f > 0`, an attribute the runtime writes with
      the number of vectors), so it is exact and its time grows with the collection. An `hnsw` index is refused: Vespa's index over a
      mixed tensor finds the records nearest to one query vector, not those with the best max_sim. One query vector counts as a
      multi-vector of one.
    - **Binary** (`binary_vector`): `tensor<int8>(x[dim/8])` with `distance-metric: hamming` and HNSW when declared. Values are lists of 0
      and 1, packed 8 to a cell with the most significant bit first, as on LanceDB and Oracle; the dimension is a multiple of 8. The score
      is the negated number of differing bits.
    Both attributes that select records are document fields without a summary, and `fast-rank` keeps the mapped tensors ready for the
    rank expression (DOCS `reference/schemas/schemas.html#attribute`). Search parameters that steer an index are listed as concealed on a
    sparse or multi-vector search. Refused with the way out: mmr, recommendations and a distance matrix on these fields (they compare or
    average dense vectors; mmr and the matrix take binary fields), and `with-total` or an aggregation of a hybrid search with a sparse leg.
52. **Words as written.** An index field matches whole words only and has no prefix matching (DOCS
    `querying/text-matching.html#prefix-match`), so the text-query types prefix, phrase_prefix, term and wildcard run as regular
    expressions over the exact attribute `vecdsl_exact_f`: `vecdsl_exact_f matches @p` (DOCS `reference/querying/yql.html#matches`).
    The runtime takes the words of the input (letters, marks and digits, so no sign of the input is read as an
    expression) and binds each expression as a request parameter. A word of the text begins after a sign that belongs to no word and
    letter case is ignored, as in the index; the words are not stemmed and accents count, so `eclair` does not find `Éclair`.
    - **prefix**: each word of the input begins a word of the text; the operator joins the words (`or` by default).
    - **term**: each word of the input is a whole word of the text.
    - **phrase_prefix**: the words stand side by side in the text, and the last one may continue.
    - **wildcard**: the input is one word with `*` for any run of signs and `?` for one, and matches a whole word of the text.
    Several fields are joined with `or`, each field tested with all words. Every hit scores 1, as a term-level query of
    Elasticsearch does, so the page is read in the order of the key; a field boost, `boost`, `mmr`, `group-by` and `highlight` are
    refused. A `like` pattern other than `x%` becomes one expression over the whole value, with `%` for any run of signs and `_` for
    one, and minds letter case.

## Server findings

Behavior observed on the server at the pinned version that the documentation does not state, with the change it led to.

1. **bfloat16 by truncation.** Vespa converts values to bfloat16 by truncating the float, not by IEEE
   round-to-nearest: [0.6, 0.8] is stored as [0.59765625, 0.796875] and scores exactly 0.6 (cosine) against [1, 0].
2. **Empty slice values.** Listing tenants or namespaces groups the hidden slice attribute; documents written without
   the slice hold the empty string there. Change: the three runtimes skip the empty value.

## Generated keys

A collection declared `auto-id` gives its records their keys. An insert returns them in the order of its records
(`generated_keys` in the result of the generated program, `StatementResult.generated_keys()` in VDBC); a bulk import only
counts them. Running an insert again stores its records again, under new keys. An upsert, an `on-conflict` other than error
and a record that brings a key are refused, because each of them needs a key that the writer chose.

- A varchar, text or uuid key gets a random UUID (version 4) of 36 characters. The program makes the key,
  because the writer of a Vespa document gives it its id.
- A whole-number key is refused: the engine has no sequence, and a counter kept by the programs could give two writers the same number.
- Every record has its key before the first request. A
  request that the runtime repeats on a busy node meets the document it wrote and ends with an error; it stores nothing twice.
- An insert that ends with an error can have stored some of its batches; the error names no keys. Look for the records before
  you run the insert again.
- A clone holds the keys of its source as data.

## Known limitations

- A program replaces the application deployed on the node.
- The first deployment on a fresh node can take more than a minute; the runtime waits up to 600 s for convergence.
- Schema changes that need a restart are unsupported.
- A cursor page reads the first 1000 hits of its order.
- fuzziness is unsupported.
- Text queries of the types prefix, phrase_prefix, term and wildcard, and `like` patterns other than `x%`, test the value of every
  record that the other conditions leave (note 52), so their time grows with the collection.
- Clone, alter rename and rename-field copy the documents and are not atomic (note 48): run them when no program writes the
  source.
- Not generated in 2.0, each refused with its way out in COVERAGE.md: other tokenizers, languages and stop words,
  different analyzers per field (`Analyzer`); synonym, phonetic, length, decompounder (`AnalyzerFilter`); mtls and
  certificates (`AuthConfig`); custom (`Function`); struct, json, geo_point and bytes fields, json and geo indexes
  (`PayloadField`, `PayloadIndex`); a kind other than the field's (`PayloadIndex`);
  ttl-field (`VectorCollection`); cross-ref (`VectorCollection`); geo (filters).
