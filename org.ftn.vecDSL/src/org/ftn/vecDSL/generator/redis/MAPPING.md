# vecDSL to Redis: mapping notes

Redis Open Source 8.10.3 with the bundled Query Engine (RediSearch v8.10.1) and JSON (v8.10.0), image `redis:8.10.3-trixie`.
Each note names the construct, the commands the generator builds and the reference that fixes the behavior. COVERAGE.md has one
row per grammar construct; this file explains the choices behind the rows. Abbreviations: `DOCS` = https://redis.io/docs/latest/,
`RS` = https://github.com/RediSearch/RediSearch/blob/v8.10.1/, `VS` = https://github.com/RedisAI/VectorSimilarity/blob/dd6879e82d9d0167d5b2403b9356372c10732edd/.

## Data model

1. **Collections are Query Engine indexes over JSON documents.** `create collection c` is `FT.CREATE c ON JSON PREFIX 1 c: SCHEMA ...`
   and every record is the JSON document at key `c:<id>`. The alternative vector model, vector sets (`VADD`, `VSIM`), keeps one
   vector per element, has no BM25 text search, no hybrid search and no typed numeric or array attributes
   (https://github.com/redis/redis/blob/8.10.3/modules/vector-sets/README.md), so it cannot carry most of the grammar; it is
   not used. References: DOCS `commands/ft.create/`, DOCS `develop/ai/search-and-query/indexing/`.
2. **JSON rather than HASH.** JSON keeps numbers, booleans, nulls, arrays (`$.tags[*]`) and nested objects (`$.details.pageCount`), so
   array, struct, `is_null` and typed update operations map directly. A HASH stores flat strings and vectors only as blobs.
   Vectors are JSON arrays of numbers; the index reads them as the declared `TYPE` (DOCS `develop/ai/search-and-query/vectors/`).
3. **Logical databases are name prefixes.** The Query Engine indexes database 0 only, so `logical-db catalog { collection notes }`
   becomes the index `catalog:notes` over keys `catalog:notes:<id>`. Listing databases reads the index names (`FT._LIST`).
4. **Attributes.** int, bigint, int8, float, double: `NUMERIC INDEXMISSING SORTABLE`; varchar, text, uuid, dates: `TAG CASESENSITIVE
   INDEXMISSING SORTABLE`; a full-text field: `TEXT` (with `WEIGHT`, `NOSTEM` when its analyzer has no language, `INDEXMISSING`) plus a
   hidden `TAG` `vecdsl_exact_<field>` on the same path for equality, prefix and like; arrays: the element type on `$.f[*]`; struct
   sub-fields: `f_sub` on `$.f.sub`. INDEXMISSING makes `is_null` (`ismissing(@f)`) answerable (DOCS `commands/ft.create/`).
   A text field that a statement of the script tests with `is_empty` also gets `INDEXEMPTY`, and the test is `@f:{""}`. The Query Engine
   refuses that query on an index another program created without the option; create the index with a program that has the test. An
   empty array and a missing one look the same to the index, so `is_empty` on an array is refused.
5. **Tenants, namespaces and partitions** are hidden TAG attributes `vecdsl_tenant`, `vecdsl_namespace`, `vecdsl_partition` written
   into each document and added to every filter. A partitioned collection writes `default` when no partition is named.
6. **Vector attributes.** No index: `FLAT`; `hnsw` and `auto`: `HNSW` with `M`, `EF_CONSTRUCTION`, `EF_RUNTIME`; `vamana`: `SVS-VAMANA`
   with `GRAPH_MAX_DEGREE`, `CONSTRUCTION_WINDOW_SIZE`, `SEARCH_WINDOW_SIZE`. Types FLOAT32, FLOAT16, BFLOAT16, FLOAT64, INT8 and UINT8;
   SVS-VAMANA takes FLOAT16 and FLOAT32 only (DOCS `develop/ai/search-and-query/vectors/`).
7. **Quantization** is `COMPRESSION LVQ8` of an SVS-VAMANA attribute, for `scalar` 8 bits only. The vectors page states that Intel's
   LVQ and LeanVec optimizations are not in Redis Open Source and that COMPRESSION falls back to 8-bit scalar quantization there
   (DOCS `develop/ai/search-and-query/vectors/`, "SVS-VAMANA"). HNSW and FLAT take no compression; binary and product: unsupported.
8. **Analyzers.** One `LANGUAGE` per index (the stemmer of the full-text fields); `STOPWORDS 0` unless the language is English with
   the default list, in which case no STOPWORDS argument is passed and the server's list applies (RS `src/stopwords.h`). The
   tokenizer is fixed (RS `src/toksep.h`); lowercase, stop and stemmer filters are what the engine does anyway; phonetic and synonym
   are pending; other filters and tokenizers are unsupported.

## Values and queries

9. **Values are never part of a query string.** Every filter value is a `PARAMS` entry (`$p0`, `$p1`, ...), queries use `DIALECT 2`
   (DOCS `develop/ai/search-and-query/advanced-concepts/dialects/`). The v2 lexer accepts parameters as terms, prefixes (`$p*`),
   fuzzy terms (`%$p%`) and wildcards (`w'$p'`): `attr = '$'.term`, `prefix = (term.star | number.star | attr.star)`, `wildcard =
   'w' . verbatim` with `QT_PARAM_WILDCARD` (RS `src/query_parser/v2/lexer.rl`, RS `src/query_parser/v2/parser.y`).
10. **Text is split by the runtime.** Keyword input is a value, so the generated query holds markers such as `{{and:t0}}`; the runtime
    splits the text at the engine's separator characters, drops the index's stop words and binds each term as `$t0_0`, `$t0_1`, ...
    The modes are and, or (the default), any-fuzzy1 to any-fuzzy3 and any-prefix (their terms joined with `|`), fuzzy1 to fuzzy3 (`%`, `%%`, `%%%`), prefix, prefixlast (phrase_prefix) and tags (a list parameter in a
    TAG condition). A text with no terms left raises an error in the runtime rather than sending an empty query.
11. **Vector search** is `FT.SEARCH idx "<filter>=>[KNN k @f $vec <attributes> AS vecdsl_score]" SORTBY vecdsl_score ASC LIMIT o n
    RETURN 1 vecdsl_score DIALECT 2`. `candidates` sets `EF_RUNTIME` (HNSW) or `SEARCH_WINDOW_SIZE` (SVS-VAMANA); `exact`, `exhaustive`
    and `filter-strategy pre_filter` set `HYBRID_POLICY ADHOC_BF` on a filtered query, post_filter and iterative `BATCHES`
    (DOCS `develop/ai/search-and-query/vectors/`, "KNN query attributes"). `timeout` is `TIMEOUT` of FT.SEARCH.
12. **Scores (D3).** The engine returns distances: COSINE `1 - cos`, IP `1 - dot`, L2 the squared distance in FLAT and HNSW
    (VS `src/VecSim/spaces/IP/IP.cpp`, VS `src/VecSim/spaces/L2/L2.cpp`). The runtime converts: cosine and dot `1 - d`, euclidean
    `-sqrt(d)`; `score native` keeps `d`. Bounds compare the converted score in the runtime. Results are rounded to 6 digits in all
    three languages.
13. **Keyword search** is `FT.SEARCH ... WITHSCORES NOCONTENT SCORER BM25STD [LANGUAGE l] LIMIT o n DIALECT 2`, `VERBATIM` for
    `text-query term` (no stemming of the query). BM25STD uses k1 = 1.2 and b = 0.75 (RS `src/ext/default.c`). `phrase` and
    `phrase_prefix` add `=>{$slop: s; $inorder: true;}`; field boosts add `$weight`.
14. **Hybrid search.** One vector leg and one keyword leg with one window under `rrf`: `FT.HYBRID ... COMBINE RRF 4 CONSTANT k WINDOW w`,
    which is D3's rrf with ranks from 1 (DOCS `commands/ft.hybrid/`, Redis 8.4 and later). Every other case, and weighted and
    relative_score, runs each leg as its own search and fuses in the runtime, because FT.HYBRID's LINEAR normalizes scores
    differently from D3 (RS `src/vector_normalization.h`). Ties are broken by key.
15. **Recommend** averages the stored vectors of the examples in the runtime (`2 avg(positive) - avg(negative)`), excludes the
    example ids by filter and runs a KNN query.
16. **Scroll, keys of a filter and delete with limit** use `FT.AGGREGATE idx where LOAD 1 @__key SORTBY n ... @id ASC LIMIT o n`,
    so the order is total and repeatable (DOCS `commands/ft.aggregate/`).
17. **Counts** are `FT.SEARCH ... NOCONTENT LIMIT 0 0`; `with-total` adds such a count with its own parameters.

## Writes

18. **Every write is a plan under WATCH.** The runtime WATCHes the keys, reads them with `JSON.MGET` and `PTTL`, computes the new
    documents in memory and commits `JSON.SET $`, `DEL`, `EXPIRE` or `PEXPIRE` in one `MULTI`/`EXEC`; a nil `EXEC` (a watched key
    changed) raises a conflict error. Redis has no rollback, so nothing is queued until every step was planned
    (DOCS `develop/using-commands/transactions/`). Update keeps a key's remaining time to live.
19. **Visibility and `wait`.** A write is visible to the next command; the tiered HNSW index also searches its flat buffer
    (VS `src/VecSim/algorithms/hnsw/hnsw_tiered.h`). `wait` and `flush` therefore ask for durability: `WAITAOF 1 0 10000` returns
    when the local append-only file has fsynced every write (DOCS `commands/waitaof/`), which needs `appendonly yes` (set in the
    compose file). An insert or upsert of several batches waits once, after its last batch, which covers every batch before it.
20. **Transactions** hold writes by id: each step is planned against the documents the steps before it wrote, and all commit in one
    EXEC. Filtered steps are unsupported, because the replies of queued commands arrive only at EXEC.
21. **TTL.** `ttl` on a write is `EXPIRE` per key; `set ttl` on a collection expires every key under the prefix and is applied to
    later writes.

## Schema changes and operations

22. **FT.ALTER only adds attributes.** Dropping or renaming a field rewrites every document under the prefix in WATCH batches and
    creates the index again (`FT.DROPINDEX` without `DD` keeps the documents); renaming a collection `RENAME`s each key to the new
    prefix, drops the old index and creates the new one; a clone `COPY`s the keys instead (DOCS `commands/ft.alter/`,
    `commands/ft.dropindex/`, `commands/rename/`, `commands/copy/`).
23. **Recreating an index keeps its aliases.** `rt.recreate` reads `FT.ALIASLIST` (Redis Open Source 8.10.0 and later, DOCS
    `commands/ft.aliaslist/`), drops and creates the index, and adds each alias again, ignoring "alias already exists". The command
    pages do not say whether FT.DROPINDEX removes the aliases of an index, so the runtime works either way.
24. **Aliases** are `FT.ALIASADD`, `FT.ALIASUPDATE` (swap) and `FT.ALIASDEL`; an alias rename adds the new name and deletes the old.
25. **Roles** are ACL users that cannot log in (`ACL SETUSER name off resetkeys resetchannels -@all +@read ... ~prefix*`); `if-not-exists`
    checks `ACL GETUSER` first. Privileges map to the categories read, write, search and all (DOCS
    `operate/oss_and_stack/management/security/acl/`).
26. **Connections** read `VECDSL_REDIS_URL`, `VECDSL_REDIS_USER` and `VECDSL_REDIS_PASSWORD`; the URL never holds credentials, and a
    password written in the script is unsupported. All clients use RESP2 and send the generated argument arrays unchanged
    (redis-py `Connection.send_command`, node-redis `sendCommand`, Jedis `sendCommand`), with connect and command timeouts.
27. **Load, compact, release.** Everything is in memory: load and compact check that the index exists (the fork garbage collector
    compacts on its own, RS `src/fork_gc.c`); release has no command and is unsupported.
28. **Await-index** polls `FT.INFO` until `indexing` is 0, with a timeout (RS `src/info/info_command.c`).
29. **Snapshots, backups, replication, sharding, metrics, models** are server configuration or absent from Redis Open Source;
    each raises its message (COVERAGE.md has the references).

## Slices and fuzziness

30. **get by ids within a tenant, namespace or partition** reads the documents of the ids with JSON.MGET, as a plain get does
    (https://redis.io/docs/latest/commands/json.mget/), and keeps those whose slice attribute holds a named value: every write
    stores the tenant, namespace and partition in the document (`vecdsl_tenant`, or the declared partition key, `vecdsl_namespace`,
    `vecdsl_partition`), which is what the slice conditions of the searches query as TAG fields. A document outside the slice is
    skipped like a missing key.
31. **fuzziness "AUTO" stays unsupported**: the query syntax sets the Levenshtein distance only by the
    number of `%` around a term, one to three ("Use multiple pairs of '%' brackets, up to three deep, to increase the Levenshtein
    distance"; "The maximum LD for fuzzy matching is 3"), and has no distance chosen by the length of the term
    (https://redis.io/docs/latest/develop/ai/search-and-query/advanced-concepts/query_syntax/, "Fuzzy matching"). Elasticsearch's AUTO
    picks the distance per term from its length; reproducing it would mean the runtime rewriting each term with its own number of `%`,
    a different query than the one written. The status column says native because the numeric values are native; the value AUTO is a
    value-level divergence the column cannot express (a candidate validator rule).

## Result shapes

The result shapes keep the meaning the pgvector target fixed first (pgvector MAPPING notes 25 to 35; Vespa notes 33 to 38
follow the same reading), so a vecDSL program means the same on every target that maps them. References: the FT.SEARCH page
(https://redis.io/docs/latest/commands/ft.search/), the highlighting page
(https://redis.io/docs/latest/develop/ai/search-and-query/advanced-concepts/highlight/), the vectors page (VECTORS in
COVERAGE.md) and RediSearch v8.10.1 `tests/pytests/test_scorers.py`, all read on 2026-12-09.

32. **One pipeline for result shapes.** A vector, keyword, hybrid or recommend search with any of cursor, boost, mmr, group-by,
    sort, aggregate, highlight, explain or prefetch (and a hybrid search with with-total) carries a `shape` argument that
    `RedisShape.java` builds; the runtime applies it to the scored candidates in a fixed order: boost, cursor, then group-by,
    MMR or limit and offset select the page, score bounds filter it, sort keys order it, highlights and explanations are
    added; total and aggregations count the matching candidates (score bounds applied). The candidates are every match when
    a cursor, boost, group-by or aggregation needs them all (the KNN count and LIMIT of the generated command are set to the
    count of the matches, FT.SEARCH LIMIT 0 0 of the same condition), the MMR pool for mmr, else limit plus offset; the
    generated command then reads from offset 0 and the runtime pages. Candidates rank by canonical relevance (D3), the key
    breaking ties (pgvector's `ord, key`). A hybrid search with a shape always fuses in the runtime, over the union of its
    leg windows (pgvector's fused candidates). A search without these clauses keeps its command byte for byte (the full and
    demo samples generate unchanged). FT.AGGREGATE was the triage's plan for several rows (Continuation, 15 Nov): its
    GROUPBY REDUCE TOLIST returns group members unordered, its SORTBY orders every match, WITHCURSOR is a server cursor and
    APPLY has no decay or set-membership function, so none of them gives the shared meaning on its own: those rows are
    concealed.
33. **Cursor.** vecDSL's cursor is the key of the last hit of the previous page (pgvector note 26, Elasticsearch's
    `search_after` convention): the runtime keeps the candidates after the record whose key text equals the cursor, then
    offset and limit. A cursor whose record is not a match returns no hits, as pgvector's NULL comparison does. A scroll
    reads every page of its FT.AGGREGATE order (sort keys, then the key) and continues after the record `<prefix><cursor>`.
    With group-by or mmr: unsupported (pgvector's restriction).
34. **Explain and hybrid with-total.** A keyword search sends `WITHSCORES EXPLAINSCORE`: the reply holds, per key,
    `[score, explanation]` (EXPLAINSCORE "requires WITHSCORES"; with NOCONTENT two slots per document, test_scorers.py
    `testOptionalAndWildcardScoring`), and the hit carries `explanation` as the server wrote it. EXPLAINSCORE explains the
    text scorers only, so a vector search's hit carries `explanation` `{metric, distance, score}`: the server's distance and
    its D3 conversion. A hybrid search runs its legs on their own (keyword legs with EXPLAINSCORE) and the hit carries
    `{fusion, legs}` with `{rank, score, explanation}` per leg or null where a leg did not return it (Vespa note 30's form).
    A hybrid with-total counts the fused candidates (pgvector's `count(*)` of the matched rows).
35. **Sort** orders the hits the search selected by relevance, in the runtime: the keys in order, missing values last,
    numbers before text, the relevance order breaking ties; `sort-by relevance` sorts by the score (pgvector note 28). FT.SEARCH
    SORTBY "orders the results by the value of this attribute" over every match, which drops the relevance selection of a
    keyword search. With group-by: unsupported.
36. **Aggregations** run in the runtime over the documents of every match: count (non-null values, array items counted),
    sum, avg, min, max, distinct_count and cardinality (exact), stats `{count, min, max, avg, sum}`, terms and facet
    `[{key, count}]` (by count, then the value, `size` 10 by default), histogram `[{key, count}]` with key
    `floor(v / interval) * interval`, percentiles at 1, 5, 25, 50, 75, 95 and 99 by linear interpolation (percentile_cont, the
    keys pgvector and Elasticsearch use). Names are the alias or `kind_field`. Range: unsupported (no bounds in the grammar);
    date_histogram and decay over dates: unsupported, because dates are TAG text in this mapping (note 4). A native
    FT.AGGREGATE GROUPBY 0 REDUCE plan for the numeric kinds is left as an optimization (Continuation).
37. **Highlight** is a second FT.SEARCH of the search's text (for a hybrid search, the union of its keyword legs' texts)
    with `INKEYS <the keys of the hits>` ("limits the results to documents with the specified keys"), `RETURN` of the
    highlighted attributes and `HIGHLIGHT FIELDS ... TAGS <b> </b>` (pgvector's markers). On a JSON index HIGHLIGHT needs
    Redis Open Source 8.10.2 or later (the pin is 8.10.3), RETURN with explicit attribute names and single-value JSONPaths
    (`$.tags[*]` fails), so only single-value TEXT attributes are highlighted; another field is unsupported. The hit carries
    `highlight: {field: [text]}`; a hit the text does not match carries its own text unmarked, as `ts_headline` does.
38. **Boosts (D8)** run in the runtime over every match: field_value (`weight * value`), decay (gauss
    `rate^((d/scale)^2)`, exp `rate^(d/scale)`, linear `max(0, 1 - d(1 - rate)/scale)` with
    `d = max(|v - origin| - offset, 0)`; rate 0.5, offset 0 by default; numbers only) and condition (`weight` where the
    condition holds: the keys of an FT.AGGREGATE of the condition's query string, its values in PARAMS); a function is null
    where its field is missing or its condition fails; combine and apply default to multiply (D8,    Elasticsearch's `score_mode` and `boost_mode`); the boosted score replaces the score and re-ranks. With score native:
    unsupported.
39. **Group-by** groups every match by the field's value in the runtime (null is a group), groups in the order of their
    best hit, limit and offset counting groups, at most `size` hits each (1 by default); rows `[{group, hits}]` (the Qdrant,
    Elasticsearch and pgvector shape). With sort or mmr: unsupported.
40. **MMR and prefetch.** MMR picks greedily from the first candidates with a vector (`candidates`, else ten times limit
    plus offset, at least the fetch): `lambda * relevance - (1 - lambda) * max similarity to the picks` with the D3
    similarity of the diversity field (named, searched, or the collection's only vector field), ties in candidate order;
    `1 - lambda` is computed by the generator in decimal. Prefetch stages are KNN queries of their own input, field and
    filter, each keeping its stage limit; a stage with nested stages ranks every match restricted with INKEYS to their keys;
    the search ranks every match restricted with INKEYS to its stages' keys. KNN k is at least the number of matches there,
    so the INKEYS restriction keeps every stage key whichever way the server applies it. Stage weight and params are
    listed as ignored (pgvector note 34); a stage metric other than the field's is unsupported.
41. **Scroll slices** are pgvector's (note 35): slice i of n holds the keys whose key text's md5, in its first 28 bits, is
    i modulo n; the runtime reads every page in the scroll order and keeps the slice's keys, so the slices are disjoint,
    cover the collection and are the same on every target. FT.AGGREGATE has no hash function over the key.

## CSV files, hybrid legs and imports in a transaction

42. **CSV files.** The runtime reads the file. With format csv the first record names the fields, an unknown column or
    a record of another length is an error, an empty cell is null, and each cell is typed by its field (numbers,
    booleans, JSON for vectors, arrays and objects, text otherwise).
43. **Hybrid legs.** A leg's filter and the search's filter both hold for the leg; the bounds of a vector leg are a
    condition on the leg's canonical similarity after the leg's limit, so ranks and normalization count the records
    within them (DuckDB note 45). The runtime applies it before the fusion.
44. **Bulk import in a transaction.** The records of the file are read before the step and written as one write step
    of the transaction; `batch` is listed as ignored there.

## Server findings

Behavior observed on the server at the pinned version that the documentation does not state, with the change it led to.

1. **EF_RUNTIME with ADHOC_BF.** `candidates 200` with `filter-strategy pre_filter` produced `EF_RUNTIME 200
   HYBRID_POLICY ADHOC_BF`, which the server rejects (`SEARCH_ADHOC_EF_RUNTIME_IRRELEVANT`): the brute-force policy takes
   no index effort setting. Change: under ADHOC_BF neither EF_RUNTIME nor SEARCH_WINDOW_SIZE is sent, and the
   candidate pool is noted.
2. **FT.DROPINDEX removes the aliases of an index** (FT.INFO on the alias answers "Index not found" after the drop and
   after the index is created again), so `rt.recreate` adds the aliases back.
3. **Parameters in TAG wildcards and prefixes work:** `@t:{w'$p'}` with `p = Gr*` and `@x:($p*)` with `p = datab` match
   like their literal forms (DIALECT 2), so `like` keeps every value in PARAMS.
4. **A backslash in a TAG parameter is an escape.** `@vecdsl_exact_title:{$p0}` with a stored value that holds `\ `
   (backslash, space) found nothing in DIALECT 2 and 4: the Query Engine reads the backslash of the parameter value as an
   escape of the space. With the backslash doubled the value matches, and a backslash before a letter matches either
   way (TCK T-SEC-2 `bound-text` and T-SEC-3 `literal`
   failed on 24 Nov). Change: the runtimes double every backslash of a parameter that a TAG group (`@attr:{...}`) names,
   before PARAMS is sent; TEXT parameters are sent as they are.
5. **FT.CREATE and FT.ALTER over existing keys index them in a background scan.** A statement right after them saw
   some, none or all of the records (`redis_full` `shelfCount` gave 0, 0 and 6 in three recordings on one server;
   `hotNearest`, `similar` and `info` failed in some runs). Change: `rt.copy_collection` and `rt.recreate` (rename,
   copy, clone, drop or rename of a field, a vector index changed or dropped, `rebuild-index`) wait for the new index
   with `await_index`, and `FT.ALTER ... SCHEMA ADD` is followed by `await_index`, so the next statement sees every
   record, as on the other targets. `rebuild-index ... concurrently` keeps its meaning: queries are served during the
   scan; the statement still returns after it. `create collection` waits as well: a scan that is still running indexes the documents
   written meanwhile a second time, and BM25STD counts the replaced entries (in the number of documents of each term) until
   the garbage collector removes them, so the scores of `redis_coverage` `shelfKeyword` changed once from 0.499358 to 0.359798.

## Generated keys

A collection declared `auto-id` gives its records their keys. An insert returns them in the order of its records
(`generated_keys` in the result of the generated program, `StatementResult.generated_keys()` in VDBC); a bulk import only
counts them. Running an insert again stores its records again, under new keys. An upsert, an `on-conflict` other than error
and a record that brings a key are refused, because each of them needs a key that the writer chose.

- A varchar, text or uuid key gets a random UUID (version 4) of 36 characters. The program makes the key,
  because Redis has no function for it outside of scripts.
- A whole-number key is refused: an INCR counter would not follow the clones, snapshots and restores of the documents.
- Every record has its key before the first request. A repeated
  request meets the documents it wrote and stores nothing twice.
- An insert that ends with an error can have stored some of its batches; the error names no keys. Look for the records before
  you run the insert again.
- A clone holds the keys of its source as data.

## Known limitations

- The Query Engine indexes database 0 only; logical databases are name prefixes.
- An exact search on an HNSW or SVS-VAMANA field without a filter is unsupported.
- Filtered steps inside a transaction are unsupported.
- Intel's LVQ and LeanVec optimizations are not in Redis Open Source; quantization of HNSW indexes is unsupported.
- Scores of FLOAT16, BFLOAT16 and compressed vectors are float32 distances rounded to six digits.
- Not generated in 2.0, each refused with its way out in COVERAGE.md: phonetic, synonym (`AnalyzerFilter`); mtls and
  certificates (`AuthConfig`); geo and geometry fields, indexes and predicates (`PayloadField`, `PayloadIndex`,
  filters); another kind on the same field (`PayloadIndex`);
  ttl-field (`VectorCollection`).
