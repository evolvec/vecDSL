# Milvus mapping notes

Facts behind mappings closed after the full-coverage pass, numbered so that COVERAGE.md can cite them.
Each fact was read in the pinned SDK or server source, never taken from memory. Pins: server 3.0.4, pymilvus 3.0.2,
@zilliz/milvus2-sdk-node 3.0.6, milvus-sdk-java 3.0.12.

1. **Consistency on get and on queries.** pymilvus `MilvusClient.get` sends `conn.query(...)` with the caller's keyword
   arguments, and `Prepare.query_request` sets `consistency_level` from them (a name such as "Strong" becomes the enum value;
   checked by building the request with pymilvus 3.0.2). The Node SDK's `GetReq` and `QueryReq` have `consistency_level`
   (dist/milvus/types/Data.d.ts). The Java SDK's `GetReq` has no consistency level; `VectorService.get` turns it into a
   `QueryReq` by primary keys (`toQueryReq`), and `QueryReq.builder().ids(...)` builds the same primary key expression.
   So the Java runtime sends a get with a consistency level as `QueryReq.ids(...).consistencyLevel(...)`: the same
   QueryRequest as pymilvus and Node.
   Sources: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/milvus_client/milvus_client.py (get);
   https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/client/prepare.py (query_request);
   https://unpkg.com/@zilliz/milvus2-sdk-node@3.0.6/dist/milvus/types/Data.d.ts (GetReq, QueryReq);
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/VectorService.java
   (get, buildQueryRequest); https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/request/QueryReq.java.

2. **Offset on scroll.** pymilvus `query_iterator` passes its keyword arguments to `QueryIterator` as `rpc_options`, and the
   iterator seeks `offset` rows by primary key before the first page (`__seek_to_offset`). milvus-sdk-java
   `QueryIteratorReq.offset(long)` is read by `QueryIterator`, which seeks the same way. The Node SDK's `queryIterator` has no
   offset, starts above the key -9223372036854775807 and so never returns the two smallest INT64 keys. The TypeScript runtime
   therefore pages itself, as the iterator does (a query with a limit and the condition that the key is above the last one),
   reads offset + limit rows and drops the first offset rows. Concealed in TypeScript, native in
   Python and Java; the rows are the same because every host pages in primary key order.
   Sources: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/client/iterator/query_iterator.py;
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/orm/iterator/QueryIterator.java;
   https://unpkg.com/@zilliz/milvus2-sdk-node@3.0.6/dist/milvus/types/Data.d.ts (QueryIteratorReq);
   https://unpkg.com/@zilliz/milvus2-sdk-node@3.0.6/dist/milvus/grpc/Data.js (queryIterator).

3. **Consistency on scroll differs in Java.** pymilvus copies `consistency_level` into every query of the iterator (the
   first one fixes the snapshot timestamp). The TypeScript runtime sends it with each page query (note 2). milvus-sdk-java 3.0.12 `QueryIterator.executeQuery` copies
   the level into the request and then calls `setUseDefaultConsistency(true)`; with that flag the proxy takes the
   collection's level and ignores the request's (`QueryTask.PreExecute`, task_query.go). The Java generator therefore
   raises "the 'consistency' clause on scroll in Java; milvus-sdk-java 3.0.12 query iterators send use_default_consistency,
   so Milvus applies the collection's level" (`MilvusJava.SCROLL_CONSISTENCY`) instead of emitting a clause the server
   would drop. Worth reporting to milvus-sdk-java, like the flush-state defect under "Known limitations".
   Sources: https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/orm/iterator/QueryIterator.java
   (executeQuery); https://github.com/milvus-io/milvus/blob/v3.0.4/internal/proxy/dql/task_query.go (useDefaultConsistency);
   https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/client/iterator/query_iterator.py.

4. **Offset on hybrid search.** pymilvus `Prepare.hybrid_search_request_with_ranker` writes `offset` (default 0) into the
   rank params beside `limit`, so the offset applies to the fused list. The Node SDK's `HybridSearchReq` keeps `offset`
   from `SearchSimpleReq`; milvus-sdk-java has `HybridSearchReq.offset(long)`. Checked by building the request with
   pymilvus 3.0.2: rank params `limit 2`, `offset 1`.
   Sources: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/client/prepare.py;
   https://unpkg.com/@zilliz/milvus2-sdk-node@3.0.6/dist/milvus/types/Search.d.ts (HybridSearchReq);
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/request/HybridSearchReq.java.

5. **Group-by on hybrid search.** pymilvus appends `group_by_field` and `group_size` to the rank params of a hybrid search;
   the Node SDK's `HybridSearchReq` has `group_by_field` and `group_size`; milvus-sdk-java has
   `HybridSearchReq.groupByFieldName(String)` and `groupSize(Integer)`. The proxy copies the group field and size into every
   sub-request (`GroupByFieldId` and `GroupSize` in task_search.go), so each leg groups before fusion; the expected values of
   `hybridGroups` follow that order. A hybrid group-by forces a requery.
   Sources: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/client/prepare.py;
   https://unpkg.com/@zilliz/milvus2-sdk-node@3.0.6/dist/milvus/types/Search.d.ts;
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/request/HybridSearchReq.java;
   https://github.com/milvus-io/milvus/blob/v3.0.4/internal/proxy/dql/task_search.go.

6. **Result shapes through the shared module.** mmr, sort and aggregate on the vector, keyword, hybrid and
   recommend searches, sort on scroll, every boost of a hybrid or recommend search, and every boost of a vector or keyword
   search that a Milvus function score does not express with the vecDSL meaning (field_value and condition functions,
   weights, several functions, combine and apply, a boost together with group-by) go through the shared result-shape
   module (generator/common/shapes/README.md; `MilvusShapes`, `ShapeSpec`). The search requests the module's window
   (10 times limit plus offset, or the mmr candidates) with the statement's filter, partitions, consistency and search
   parameters, the output fields plus the fields the module reads, and the diversity vector field of mmr; offset, native
   group-by, score bounds and the function score are left to the module. `rt.hits(..., exact=True)` hands the module
   unrounded scores and values, and the module rounds once at the end. A scroll that sorts reads every
   matching record (`query_iterator` in key order), then the module sorts and pages. The meaning is pgvector's (decisions
   36 to 52, D8: combine and apply multiply by default, decay rate 0.5); the divergences of section 4 of the module's
   README hold: totals, aggregations, groups and boosts are computed over the window, not over every match. A statement
   without these clauses keeps its native mapping byte for byte, including the single decay function score and the native
   group-by. Why not the native stages: pymilvus 3.0.2 and the Node and Java SDKs expose no MMR stage (no `mmr` anywhere in
   the three SDKs; the function chains of SearchRequest offer map, sort and limit with decay, num_combine, round_decimal,
   xgboost and rerank_model, pymilvus/function_chain/fn.py), a Milvus function score takes one function
   (schema.proto FunctionScore), and the null ordering and window semantics of `order_by_fields` and
   `SearchAggregationSpec` could not be checked against a server; the module gives the meaning the other
   vendors already have. milvus-lite 3.2.2 (pymilvus's embedded server) returns BM25 scores with the opposite sign
, so the keyword values of the new sample were checked on the real server only.
   Sources: generator/common/shapes/README.md; https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/function_chain/fn.py;
   https://github.com/milvus-io/milvus-proto/blob/v3.0.4/proto/schema.proto (FunctionScore, FunctionChain);
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/request/SearchReq.java.

7. **Models are a blocker (bucket E).** Milvus embeds text (text_embedding function fields) and reranks hits (model
   rankers) through external model providers configured on the server; pymilvus 3.0.2 documents `fn.rerank_model` as a
   rerank "with an external rerank model" that takes the provider and model as parameters (its example uses voyageai)
   and requires a non-empty list of query strings. A generated program deploys no models, so embedding migration (a
   text_embedding function field that the server backfills, `add_function_field`) and the rerank clause of keyword and
   hybrid search are unsupported with the message `MilvusStatements.NO_MODELS`, as Vespa, Oracle, OpenSearch, Qdrant and
   MongoDB treat models (TRIAGE.md rule 3). The rerank clause of a vector or recommend search is unsupported for a second
   reason: the model ranker scores each hit against query text, which those searches do not have
   (`RERANK_WITHOUT_TEXT`, as Weaviate note 25).
   Sources: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/milvus_client/milvus_client.py (add_function_field);
   https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/function_chain/fn.py (rerank_model).

8. **Array append and remove.** `update ... set { f: [items] } array-append [f]` keeps the stored elements and adds the
   items (a null array starts empty); `array-remove [f]` drops every stored element equal to an item, order kept; a
   single value is one item. The runtime's `update_rows` already reads, merges and upserts; it applies both operations
   in the merge (Python, TypeScript and Java the same; whole numbers are compared by value, whatever type the SDK reads
   them as). This is the meaning of the vendors that map the rows (DuckDB,
   Oracle, Elasticsearch, Qdrant); the server's partial-update `field_ops` (ARRAY_APPEND, ARRAY_REMOVE, schema.proto
   FieldPartialUpdateOp) are not used because their treatment of duplicates and of a null array could not be checked
   against a server here. The status is concealed.
   Sources: https://github.com/milvus-io/milvus-proto/blob/v3.0.4/proto/schema.proto (FieldPartialUpdateOp);
   https://github.com/milvus-io/milvus-sdk-java/blob/v3.0.12/sdk-core/src/main/java/io/milvus/v2/service/vector/request/UpsertReq.java.

9. **Storage per collection.** A collection's `storage <name> type disk|memory [mmap]` clause sets the collection
   property `mmap.enabled` (`common.MmapEnabledKey`, pkg/common/common.go line 446): disk maps the collection from local
   disk (`true`), memory keeps it in memory (`false`); memory with mmap, the object_storage and embedded types, a
   location and tiered storage (a server setting, `queryNode.segcore.tieredStorage`) are unsupported with their reasons.
   A storage concept created on its own stays unsupported (Milvus has no storage objects).
   Source: https://github.com/milvus-io/milvus/blob/v3.0.4/pkg/common/common.go.

10. **Snapshot locations.** Milvus 3.0.4 exports a snapshot to external storage and restores it from there
    (ExportSnapshot, GetExportSnapshotState, RestoreExternalSnapshot; REST `/v2/vectordb/jobs/snapshot/export` and
    `.../restore_external`; none of the three pinned SDKs has a call for them). The restore takes the
    `snapshotMetadataURI` that the export job reports, whose path holds the collection id and the snapshot id
    (`snapshotstorage.GetSnapshotPaths(targetRoot, collectionID, snapshotID)`, snapshot_exporter.go); a vecDSL
    `restore ... from <name> location <path>` carries neither, and a generated program has no object storage client to
    list the location, so `Restore.location` is unsupported (`RESTORE_LOCATION`). No server call removes an exported copy,
    so `DropSnapshot.location` is unsupported (`DROP_LOCATION`). `Snapshot.location` (export) stays pending: the export
    passes `ValidateForeignStorageRequest` (snapshot_export_manager.go), whose rules for the target bucket were not read
    and cannot be tried without a server.
    Sources: https://github.com/milvus-io/milvus/blob/v3.0.4/internal/datacoord/snapshot_exporter.go;
    https://github.com/milvus-io/milvus/blob/v3.0.4/internal/datacoord/snapshot_export_manager.go;
    https://github.com/milvus-io/milvus/blob/v3.0.4/internal/distributed/proxy/httpserver/handler_v2.go;
    https://github.com/milvus-io/milvus/blob/v3.0.4/internal/distributed/proxy/httpserver/request_v2.go.

11. **64-bit integers in the TypeScript runtime.** The Node SDK loads its protobuf with `longs: String`
    (dist/milvus/grpc/GrpcClient.js of @zilliz/milvus2-sdk-node 3.0.11, line 24), so every INT64 value, and every element of
    an array of INT64, arrives as text; pymilvus and the Java SDK give numbers. A statement that goes through the
    result-shape module (note 6) names the collection's INT64 fields and arrays of INT64 in the spec entry `integers` (the
    primary key under the candidates' key name, MilvusShapes.integers); the TypeScript runtime turns each value that is a
    safe integer into a number before the module sorts, sums or boosts it, and keeps a larger one as text, as the driver's
    adapt does with Int64 keys. Python and Java leave the entry unread. Found by the TCK on Milvus 3.0.4 (
    keywordSorted gave stock "5", hybridBoosted raised VE000). On the native path (no module clause), `hits`, `scroll`,
    `get_rows` and `sample_rows` take the same names (without the key, which the drivers adapt) in the argument
    `integers`, which only the TypeScript printer prints (MilvusPrinter.withoutIntegers). A key or INT64 value the TypeScript runtime writes into a filter expression itself (the
    hybrid highlight pass, a get on an external collection) is bound by the field's type from describeCollection, an
    INT64 as BigInt, since Milvus refuses `pk in ["1"]` for an INT64 field (runtime test).

    **Whole numbers beyond 2^53 - 1.** Milvus stores 64 bits, and the keys that it generates are larger than 2^53. Such a number in
    the program text is written with all its digits as a key, as the value of a bigint field or of an item of an array of
    bigint, as the default of such a field, and in a filter on one: a Python int, a TypeScript BigInt, a Java long
    (MilvusNumbers). The Node SDK cannot serialize a BigInt, so the TypeScript runtime sends an INT64 value as text, which the SDK
    takes; a BigInt for a field of another type is an error. The number is refused where a 64-bit floating point number would
    round it: in a json field or path (the Node SDK reads JSON with JSON.parse), in an int8, int16 or int32 field, in a boost,
    and as the default of a parameter; so is a number that does not fit 64 bits.
    The result-shape module (note 6) compares numbers as binary64, which takes two neighbouring keys for one. Each runtime
    therefore gives it ranks in place of the key, and of an integer field that a sort, a group or an aggregation reads, when one
    of the values is beyond 2^53 - 1, and puts the values back into the result. A sum, an average, a histogram, percentiles,
    statistics or a boost over such a field is an error, because it needs the value itself.
    In a TypeScript result a key or value beyond 2^53 - 1 is text; `BigInt(key)` binds it to an int parameter.
12. **Highlight.** Milvus 3.0.4 highlights in a plain search only: `SearchRequest.highlighter`
    (milvus-proto v3.0.4 milvus.proto, field 21; common.proto `Highlighter`, `HighlightType.Lexical`) builds a
    LexicalHighlighter (internal/proxy/dql/highlighter.go) whose `highlight_query` items `{type: "TextMatch", field, text}`
    mark the terms of `text` in `field` with the field's analyzer (default tags `<em>`, `</em>`, at most 5 fragments of 100
    characters); `HybridSearchRequest` has no highlighter field and `initAdvancedSearchRequest` (task_search.go) adds no
    highlight task. The server adds the highlighted fields to the output fields (task_search.go, RequiredFieldIDs) and returns
    `highlight_results` per field; pymilvus puts them on each hit as `hit["highlight"][field]["fragments"]`
    (client/search_result.py), the Node SDK as `hit.highlight[field].fragments` (types/Search.d.ts), the Java SDK as
    `SearchResult.getHighlightResults()`. Mapping: a keyword search sends one TextMatch query per highlighted field and
    query text (`rt.lexical_highlighter`); `rt.hits` puts `{field: [fragments]}` under `highlight` and drops a highlighted
    field that the output does not name. A hybrid search marks the texts of its keyword legs in the fused hits with one
    more search (`rt.highlight_hits`): the dense field and vector of its first dense leg, the filter `<key> in [fused
    keys]` and the limit equal to their number, so the server returns exactly those records whatever their distance, with
    the highlighter; a hit the pass does not return gets empty lists. A highlighted field must be VARCHAR; the schema gives
    it enable_analyzer and enable_match (MilvusSchema.textMatched). Vector and recommend searches: unsupported (no text). milvus-lite 3.2.2 ignores the highlighter (no `highlight` on its hits), so the values are proven on the
    server only.
13. **Snapshot export.** `ExportSnapshotRequest {name, collection_name, target_s3_path, external_spec}`
    (milvus-proto v3.0.4 milvus.proto) starts a job; `GetExportSnapshotState` reports `ExportSnapshotPending`,
    `Executing`, `Completed` or `Failed`. No pinned SDK exposes it in its client (pymilvus 3.0.2 MilvusClient, Node 3.0.6,
    Java 3.0.12 MilvusClientV2 have only the generated gRPC types), so the runtimes call REST:
    `POST /v2/vectordb/jobs/snapshot/export` `{collectionName, snapshotName, targetS3Path}` answers `{jobId}` (an int64
    number: the TypeScript runtime reads it as text) and `POST /v2/vectordb/jobs/snapshot/export/describe` `{jobId}`
    answers the state (internal/distributed/proxy/httpserver/handler_v2.go, request_v2.go). Without `external_spec` the
    export writes with the instance's storage credentials (internal/snapshotio/storage/validator.go,
    applySnapshotExternalSpecToConfig: no spec, no override); the target is an object key in the instance bucket, a
    bucket-hosted URI (`s3://bucket/key`) or an endpoint-style URI (`minio://host/bucket/key`) (path.go, ParseForeignURI).
    The snapshot itself stays in Milvus, so Restore and DropSnapshot name it as before. The server releases the export's pin on
    the snapshot a moment after the job reports `Completed`, and refuses to drop a pinned snapshot ("active pins exist", code
    2601), so the runtimes repeat a drop that is refused for this reason, for up to 30 seconds.
14. **Arrays of structs.** Milvus 3.0.4 keeps an array of structs as a struct array field
    (`CollectionSchema.struct_array_fields`); its sub-fields are scalar (bool, integers, float, double, varchar) or vector
    (internal/proxy/util.go validateFieldType: the sub-fields are stored as Array or ArrayOfVector; no primary key, auto id,
    default value or per-sub-field nullability; pymilvus StructFieldSchema). The planner's `MATCH_ANY(field, expr)` is true
    when one element satisfies `expr`, whose operands are the element's sub-fields `$[name]` (internal/parser/planparserv2
    Plan.g4 MatchSimple and StructSubFieldIdentifier; parser_visitor.go parseMatchExpr requires every operand to be element
    level and refuses nesting). Mapping: `field ... type array element-type struct nested { ... }` creates the struct array
    field (pymilvus `StructFieldSchema` passed as `struct_schema`; Node `fields` of an Array field with element type
    Struct; Java `AddFieldReq.addStructField`), capacity from `array_len` (default 4096); `within F ( condition )` and the
    predicate `any F ( condition )` give `MATCH_ANY(F, condition)` with comparisons, ranges and lists on sub-fields, and
    without a condition `array_length(F) > 0`; text, length and null tests on sub-fields and
    `collapse`/`collapse-k` are unsupported. milvus-lite 3.2.2 does not describe struct array fields (its
    insert refuses `passages` as an unknown field), so the rows are proven on the server only.
15. **External collections.** Milvus 3.0.4 serves a collection from files in object storage
    (docs/design-docs/design_docs/20260105-external_table.md): `CollectionSchema.external_source` (a URI with a scheme of
    pkg/util/externalspec allowedExternalSourceSchemes: s3, s3a, aws, minio, oss, cos, obs, gs, gcs, azure) and
    `external_spec` (JSON: `format` parquet, lance-table, iceberg-table, vortex or milvus-table, and `extfs`, the storage
    settings), and every source-backed field names its column in `external_field`. NormalizeAndValidateExternalCollectionSchema
    (pkg/util/typeutil/schema.go) refuses a user primary key unless the format is milvus-table and injects
    `__virtual_pk__`, and refuses auto id, dynamic fields, partition keys, clustering keys and struct array fields; the
    collection is read-only (no insert, upsert, delete or import) and compaction is off. ValidateExtfsComplete
    (pkg/util/externalspec/external_spec.go) wants exactly one credential mode in extfs (access_key_id with
    access_key_value, role_arn, use_iam, gcp_target_service_account, an Azure broker, or anonymous), extfs.cloud_provider
    unless the scheme is minio, and a region for s3, s3a and aws, and inherits nothing from the server's own storage
    configuration ("No inheritance from Milvus fs.* config"), so the first choice (the instance's own
    credentials) does not exist. A refresh is a job: `refresh_external_collection` returns its id,
    `get_refresh_external_collection_progress` its state (RefreshPending, RefreshInProgress, RefreshCompleted,
    RefreshFailed with a reason), and one job runs per collection. Mapping: `derived-from "<uri>" format f` creates the
    collection with external_source, the external_spec the runtime builds (`rt.external_spec`: the format, cloud_provider
    from the scheme, and the credentials from VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID and VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE, or
    VECDSL_MILVUS_EXTFS_ANONYMOUS=true, or VECDSL_MILVUS_EXTFS_USE_IAM=true, and VECDSL_MILVUS_EXTFS_REGION for s3 sources;
    a missing variable is an error before any call; never written in the program or the generated code), external_field
    on every field but a function output, and no primary key: the declared key is a source-backed field. The create then
    refreshes and waits, so that the collection holds the source's records when the statement ends (the derived
    collection of DuckDB is filled the same way). `refresh c` waits for a job of c that is still running, submits one, and
    unless `async` waits for it and loads a loaded collection again, so that the next statement reads the refreshed
    records (SEMANTICS.md, Sequence); `async` returns once the job is accepted. Reads: hits take the key from the
    source-backed field (`key_field`), get queries `key in [...]` and keeps the order of the keys asked for, scroll leaves
    `__virtual_pk__` out; count and filters need nothing. Writes, compaction and added fields are refused with the way out
    (change the files, then refresh); a recommend search, a sample, a distance matrix and the highlight pass of a hybrid
    search look records up by Milvus's primary key and are refused on such a collection with the way out (get, or a filter
    on the key). Redaction: the runtimes replace the extfs secret keys (secretExtfsKeys) and the values
    of the two credential variables by *** in describe results and in the messages they raise; the server redacts its own
    answers and logs (RedactExternalSpec, RedactExternalSpecForLog).
16. **Roles.** `create_role(role_name)`, then `grant_privilege_v2(role_name, privilege, collection_name,
    db_name)` per privilege, where a privilege is a Milvus privilege or a built-in privilege group (pkg/util/constant.go:
    CollectionReadOnlyPrivileges, CollectionReadWritePrivileges, CollectionAdminPrivileges and their members), and the
    collection `*` stands for every collection of the database (pymilvus 3.0.2 MilvusClient.grant_privilege_v2; Node
    grantPrivilegeV2; Java GrantPrivilegeReqV2). The portable names map to what the runtime's calls need: read to
    CollectionReadOnly, select and query to Query, search to Search, insert to Insert and Query, update to Upsert and
    Query, delete to Delete and Query, write to Insert, Upsert, Delete and Query, admin and all to CollectionAdmin (a write
    reads: the runtime looks up existing keys before an insert, reads the records an update merges and the keys a filtered
    delete selects); a Milvus name is accepted as written. A role without a collection is granted on `*` of the default
    database. `drop` drops the role with its grants: DropRoleRequest.force_drop, since without it the server refuses a
    role that holds privileges (internal/rootcoord/meta_table.go CheckIfDropRole); the Node SDK's dropRole sends no
    force_drop, so the TypeScript runtime sends the same DropRole request through the SDK's gRPC pool (`promisify`). The
    proxy accepts the RBAC calls whether or not authorization is on; Milvus enforces a role only with
    common.security.authorizationEnabled (internal/proxy/privilege_interceptor.go), which the generated compose file takes
    from VECDSL_MILVUS_AUTHORIZATION (default false).
17. **Authentication.** Milvus authenticates users by name and password (a `user:password` token; root's
    default password is Milvus) and has no API keys outside Zilliz Cloud. An AuthConfig creates its roles (note 16);
    `username_password` inside a deployment whose connection names a user creates that user with the password its
    `password env(...)` variable holds (`create_user`) and grants it every role of the AuthConfig (`grant_role`); with
    `if-not-exists` an existing user is kept. Otherwise (none, token, or no user named) the client authenticates with the
    program connection's credentials and nothing more is created; the program connects with the script's first
    connection, so it is not the user it creates. Dropping the AuthConfig drops its user, then its roles. api_key, mtls,
    sso, certificates, customer-managed keys, field encryption and audit logs are refused with their reasons (server
    configuration in milvus.yaml, or Zilliz Cloud), and a password written in the script is refused.

18. **Groups, late indexes and deletion of all records.** Milvus returns the hits of a grouping search in one list; the
    runtime groups them by the group field, which it requests and then drops when the output does not name it. A vector field
    without a declared index gets an automatic one named after the field, and Milvus keeps one vector index per field
    (internal/datacoord/index_meta.go, canCreateIndex: "creating multiple indexes on same field is not supported"), so a
    `create ... with { create vector-index ... }` releases the collection, drops the automatic index, creates the declared
    one and loads the collection. A truncation reports no number, so `delete ... all` counts the records first.
    A Milvus server v3.0.4 iterates its index scan until it has the wanted groups, so a group can hold fewer hits than its size
    asks for; Milvus Lite forms the groups from a fixed number of nearest records. Every statement with a group-by reports it as
    concealed (T32 in spec/TARGET-DEFINED.md).
19. **One text field per keyword search.** A `bm25` function reads one text field and writes one sparse field, and a BM25 search
   ranks one sparse field. A keyword search or leg that names several fields is refused; a hybrid search with one keyword leg
   per field fuses their rankings.
   Source: https://github.com/milvus-io/pymilvus/blob/v3.0.2/pymilvus/orm/schema.py (Function._check_bm25_function).
20. **Score bounds, pages and legs.** A Milvus range search applies both bounds to its candidates before it takes `limit` and
   `offset`, so a bound that cuts the best hits moved later records into the page. Offset and top take the page first, and the
   bounds then drop hits of it (SEMANTICS.md, ScoreBounds). The search therefore sends only the bound that cuts the end of the
   ranking (`min` of a similarity, `max` of a native distance) as `radius`, which cannot change the page, and the runtime applies
   the other one to the page. `radius` is exclusive and compares binary32 scores, so it is sent one binary32 step wider and the
   runtime decides about a score that equals the bound. An upper bound on a leg of a hybrid search is refused: the server ranks and
   fuses the legs, and no request drops the best hits of a leg.
   A leg without a written limit reads top plus offset records; the server skips `offset` only after the fusion.
   Legs without written weights weigh 1. Weights or `alpha` with rrf, and weights on some legs only, are refused.
   `relative_score` is the weighted ranker with `norm_score`, which normalizes a leg score by its arctangent, not by the least and
   the greatest score of the leg, so the statement reports `fusion` as concealed.
21. **Lengths of text.** A VARCHAR column of Milvus limits UTF-8 bytes, not characters. `max-length n` counts characters
   (SEMANTICS.md), so the column takes 4n bytes, at most 65535, and the runtime counts the characters (code points) of every record
   and value before it writes one; a longer text is an error of the program in every host. `max_size` is the number of bytes of
   the column itself. The same holds for the sub-fields of an array of structs. A collection created by an earlier version
   keeps its narrower columns until it is created again: the server refuses a text whose bytes do not fit.
   `describe` reports the bytes of the column.
   Source: https://milvus.io/docs/string.md (max_length, bytes).

## Generated keys

A collection declared `auto-id` gives its records their keys. An insert returns them in the order of its records
(`generated_keys` in the result of the generated program, `StatementResult.generated_keys()` in VDBC); a bulk import only
counts them. Running an insert again stores its records again, under new keys. An upsert, an `on-conflict` other than error
and a record that brings a key are refused, because each of them needs a key that the writer chose.

- Milvus gives the keys itself (`auto_id=True` on the primary field): whole numbers for a bigint key, whole numbers as text for a
  varchar key. The answer of the insert lists them in the order of the records.
- The server draws the keys after the request arrives. An SDK that repeats an insert whose answer was lost can therefore
  store the records twice under different keys: `pymilvus` repeats a request while the server is unavailable. After
  such an interruption compare the count of the collection with the number of records.
- An upsert is refused, because Milvus gives a record whose key it does not know a new key instead of the one in the record.
- Sources: https://milvus.io/docs/primary-field.md, and `internal/proxy/task_insert.go` and `task_upsert.go` of Milvus 3.0.4.

## Known limitations

- `distance_matrix` reads the first `sample` rows the server returns, which Milvus does not order; the values are exact
  for those rows, but the rows can differ between runs.
- The TypeScript runtime's `count` and `sampleRows` do not pass `consistency_level` to the SDK.
- Standard-tokenizer analyzers with a language ignore the language.
- A snapshot holds the writes older than the channel checkpoint. The runtimes flush and wait for the flush state with
  the collection name before they snapshot (the Java SDK's own wait omits the collection name, so the Java runtime
  polls `GetFlushState` itself).
- A rebuilt scalar index was seen reporting rows pending for minutes; `await-index` after a rebuild waits for them.
- A text match on rows that are still in a growing segment sees them only after the segment's text-match index commits
  (at most every 200 ms, Milvus 3.0.4). A statement with TEXT_MATCH or PHRASE_MATCH first waits through the runtime's
  `await_text_match` when the same process inserted or upserted into the collection (DECISIONS.md 29).
- The Java SDK's query iterators use the collection's consistency level, so a scroll with a level raises Unsupported
  in Java.
- Not generated in 2.0, each refused with its way out in COVERAGE.md: a logical database (`Clone`,
  `Clone.sourceDatabase`); clustering, L0 and target size (`Compact`); ttl-field, and a ttl per write on such a
  collection (`VectorCollection`, `Insert.ttlSeconds`, `Upsert.ttlSeconds`).
