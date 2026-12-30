"""Writes generator/redis/COVERAGE.md from model/generated/VecDSL.ecore: one row per concrete Method, Concept,
AlterOperation and ExtensionItem class and per structural feature of each Method class. Fails if a row has no status or a
status outside native, concealed, unsupported and not-applicable.

Usage: python redis_coverage.py <VecDSL.ecore> <COVERAGE.md>
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "coverage"))
import ecore_inventory  # noqa: E402

STATUSES = ("native", "concealed", "unsupported", "not-applicable")

DOCS = "https://redis.io/docs/latest/"
RS = "https://github.com/RediSearch/RediSearch/blob/v8.10.1/"
VS = "https://github.com/RedisAI/VectorSimilarity/blob/dd6879e82d9d0167d5b2403b9356372c10732edd/"
R = "https://github.com/redis/redis/blob/8.10.3/"


def cmd(*names):
    return "; ".join(DOCS + "commands/" + name.lower().replace(".", "-").replace("_", "-") + "/" for name in names)


VECTORS = DOCS + "develop/ai/search-and-query/vectors/ (FLAT, HNSW, SVS-VAMANA; TYPE, DIM, DISTANCE_METRIC; KNN and runtime attributes)"
QUERY = DOCS + "develop/ai/search-and-query/advanced-concepts/query_syntax/"
DIALECTS = DOCS + "develop/ai/search-and-query/advanced-concepts/dialects/ (DIALECT 1 is the default; vectors and PARAMS need 2)"
PARSER = RS + "src/query_parser/v2/parser.y (param_term, param_num, param_size: where $parameters are accepted)"
TOKSEP = RS + "src/toksep.h (separator characters)"
STOPWORDS = RS + "src/stopwords.h (DEFAULT_STOPWORDS)"
SCORERS = RS + "src/ext/default.c (BM25STD, k1 = 1.2, b = 0.75); " + RS + "redisearch_rs/headers/query_types.h (DEFAULT_SCORER_NAME BM25STD)"
DISTANCES = VS + "src/VecSim/spaces/L2/L2.cpp (FP32_L2Sqr: squared distance); " + VS + "src/VecSim/spaces/IP/IP.cpp (1 - dot)"
TIERED = VS + "src/VecSim/algorithms/hnsw/hnsw_tiered.h (queries search the flat buffer and the HNSW graph)"
DB0 = RS + "src/module.c (CreateIndexCommand: \"Cannot create index on db != 0\")"
INFO = RS + "src/info/info_command.c (indexing, percent_indexed)"
NORM = RS + "src/vector_normalization.h (FT.HYBRID LINEAR normalizes L2 1/(1+d), IP (1+x)/2, COSINE (2-d)/2)"
LICENSE = DOCS + "../legal/licenses/ (RSALv2, SSPLv1, AGPLv3 for Redis 8)"
OSS = "https://redis.io/compare/open-source (Redis Open Source versus Redis Software and Redis Cloud)"
FLEX = DOCS + "operate/rs/databases/flash/ (Redis Flex, a Redis Software feature)"
JSONDOC = DOCS + "develop/data-types/json/ (JSON.SET, JSON.MGET, JSONPath)"
INDEXING_JSON = DOCS + "develop/ai/search-and-query/indexing/ (indexing JSON documents, arrays with [*])"
TX = DOCS + "develop/using-commands/transactions/ (MULTI, EXEC, WATCH; no rollback)"
PERSIST = DOCS + "operate/oss_and_stack/management/persistence/ (RDB and AOF)"
ACL = DOCS + "operate/oss_and_stack/management/security/acl/ (ACL SETUSER rules, categories, key patterns)"
SECURITY = DOCS + "operate/oss_and_stack/management/security/ (passwords and ACL; TLS)"
CLUSTER = DOCS + "operate/oss_and_stack/management/scaling/; " + DOCS + "operate/oss_and_stack/management/replication/"
HYBRID = cmd("ft.hybrid") + " (Redis 8.4+: SEARCH and VSIM legs, COMBINE RRF CONSTANT WINDOW, ranks from 1)"
VSETS = R + "modules/vector-sets/README.md (VADD, VSIM; Q8 by default, NOQUANT, BIN; cosine similarity; FILTER expressions)"
CLIENTS = ("redis-py 8.1.0 (Connection.send_command/read_response); node-redis 6.3.1 (sendCommand); Jedis 8.0.2 (sendCommand): "
           "vecdsl_redis_runtime.py, vecdslRedisRuntime.ts, RedisRuntime.java")
MANIFEST = "capabilities/redis.properties (target-recall=absent)"

DEMO = "RedisGeneratorTest#generatesEveryHostLanguage"
DEMO_U = "RedisGeneratorTest (Unsupported cases)"
FULL = "RedisCoverageTest#generatesTheFullSampleInEveryLanguage"
OUTSIDE = "RedisCoverageTest#generatesConstructsOutsideTheRunnableSample"
UNSUP = "RedisCoverageTest#unsupportedConstructsRaiseTheirReason"
PEND = "RedisCoverageTest#notGeneratedConstructsRaiseTheirMessage"
EVERY = "RedisCoverageTest#everyClassHasARedisMapping"
SHAPES = "RedisCoverageTest#generatesTheCoverageSampleInEveryLanguage"
HIGHLIGHTING = DOCS + "develop/ai/search-and-query/advanced-concepts/highlight/ (JSON indexes: Redis Open Source 8.10.2 or later, RETURN with attribute names, single-value JSONPaths)"
PGV = "pgvector MAPPING notes 25 to 35 (the shared meaning of the result shapes)"

NO_MODELS = "; Redis Open Source runs no embedding models (the Query Engine indexes the vectors a client writes), so generated programs supply their own vectors"
NO_SNAPSHOTS = ("snapshots; SAVE and BGSAVE write one RDB file of the whole server under a fixed name (dir and dbfilename are protected "
                "configuration), and a restore needs a server restart")
SINGLE = "the program targets one Redis Open Source server; replication (REPLICAOF) and Redis Cluster are configured on the servers, not by a client"
EXTERNAL = "collections derived from external sources; Redis holds the documents it is given and reads no external files or tables"


def row(status, py="", ts="", java="", ref="", test=FULL, notes=""):
    return {"status": status, "py": py, "ts": ts, "java": java, "ref": ref, "test": test, "notes": notes}


def rt(status, op, what, ref, test=FULL, notes=""):
    """A runtime call carrying generated commands: the same call in the three runtimes (camelCase in TypeScript and Java)."""
    camel = op.split("_")[0] + "".join(part.title() for part in op.split("_")[1:])
    text = f" ({what})" if what else ""
    return row(status, f"`rt.{op}`{text}", f"`rt.{camel}`{text}", f"`{camel}`{text}", ref, test, notes)


def unsupported(message, ref, test=UNSUP, notes=""):
    return row("unsupported", ref=ref, test=test, notes="message: " + message + (". " + notes if notes else ""))


CLASSES = {
    # ---------------------------------------------------------------- methods
    "Method Alter": row("concealed", "`rt.command` (FT.ALTER SCHEMA ADD, FT.ALIASADD), `rt.rewrite` + `rt.recreate`, `rt.copy_collection`, `rt.expire`",
                        "same in camelCase", "same in camelCase", cmd("ft.alter", "ft.aliasadd", "ft.dropindex", "rename"), FULL,
                        "FT.ALTER only adds attributes: a dropped or renamed field rewrites every document under WATCH and creates the index again "
                        "(FT.DROPINDEX without DD keeps the documents); an index cannot be renamed, so a rename RENAMEs each key to the new prefix and "
                        "creates the new index; alias rename: FT.ALIASADD new, FT.ALIASDEL old"),
    "Method AwaitIndex": rt("native", "await_index", "FT.INFO until indexing is 0, with a timeout", INFO + "; " + cmd("ft.info"), FULL,
                            "FT.CREATE and FT.ALTER index existing keys in the background; new writes are indexed when they happen"),
    "Method BatchQuery": row("concealed", "one helper method per query", "same", "same", cmd("ft.search"), OUTSIDE, "each query sent on its own"),
    "Method BulkImport": rt("concealed", "import_file", "JSON.SET of each record, WATCH/MULTI/EXEC per batch", JSONDOC + "; " + TX, FULL,
                            "the runtime reads a local JSON or JSON Lines file and writes it in atomic batches (500 by default)"),
    "Method Clone": rt("concealed", "copy_collection", "COPY of every key to the target prefix, then FT.CREATE", cmd("copy", "scan", "ft.create"), FULL,
                       "the target index scans the copied keys; shallow and as-of clones: unsupported"),
    "Method Compact": rt("concealed", "command", "FT.INFO", RS + "src/fork_gc.c (the fork garbage collector compacts indexes on its own)", FULL,
                         "nothing to request: the index exists check only"),
    "Method Count": rt("native", "count", "FT.SEARCH ... NOCONTENT LIMIT 0 0", cmd("ft.search"), DEMO, "the total of the matching documents"),
    "Method Create": row("native", "per concept, see the Concept rows", "same", "same", cmd("ft.create"), DEMO),
    "Method Delete": rt("native", "delete", "DEL by key; FT.AGGREGATE keys of a filter, then DEL", cmd("del", "ft.aggregate"), DEMO,
                        "limit: the first n matching keys in key order"),
    "Method Describe": rt("native", "describe", "FT.INFO", cmd("ft.info"), FULL, "name, prefix and attributes; stats adds num_docs, index-progress indexing and percent_indexed"),
    "Method DistanceMatrix": rt("concealed", "distance_matrix", "a random sample, pairs computed in the runtime", QUERY, FULL,
                                "Qdrant's definition (each sampled record with its nearest neighbours among the sample), D3 similarity; random, so runs differ"),
    "Method Drop": row("native", "`rt.drop_collection` (FT.DROPINDEX, then DEL of every key under the prefix), `rt.command`", "same in camelCase", "same in camelCase",
                       cmd("ft.dropindex", "scan", "del"), FULL, "see the Concept rows; DD is not used, because it deletes only the documents the index holds"),
    "Method DropSnapshot": unsupported(NO_SNAPSHOTS, cmd("bgsave", "config-set") + "; " + PERSIST),
    "Method EmbeddingMigration": unsupported("embedding migration" + NO_MODELS, OSS),
    "Method Flush": rt("native", "durable", "WAITAOF 1 0 10000", cmd("waitaof") + "; " + PERSIST, FULL,
                       "returns when the append-only file (appendonly yes in the compose file) has fsynced every write so far"),
    "Method GenerativeSearch": unsupported("generative search; Redis Open Source runs no generative models", OSS),
    "Method GetById": rt("native", "get", "JSON.MGET keys $", cmd("json.mget"), DEMO, "documents in the order of the ids; missing keys skipped"),
    "Method HybridSearch": rt("native", "search", "FT.HYBRID ... COMBINE RRF", HYBRID, DEMO,
                              "one keyword and one vector leg with one window: server-side RRF, which is D3's rrf (sum of 1/(k + rank), ranks from 1); other leg "
                              "combinations, weighted and relative_score: `rt.hybrid` searches each leg and fuses in the runtime (concealed), because FT.HYBRID's LINEAR "
                              "normalizes scores differently from D3 (" + NORM + ")"),
    "Method Insert": rt("native", "write", "JSON.SET of each record under WATCH, MULTI/EXEC", JSONDOC + "; " + TX, DEMO,
                        "on-conflict error (the keys are read under WATCH; any existing key fails the write), ignore (existing keys skipped), update and replace (JSON.SET $ replaces the document); vector dimensions checked before writing"),
    "Method KeywordSearch": rt("native", "search", "FT.SEARCH ... WITHSCORES NOCONTENT SCORER BM25STD", cmd("ft.search") + "; " + SCORERS, DEMO,
                               "BM25 over the TEXT attributes; the terms of the text become one PARAMS entry each (the runtime splits at the separators of " + TOKSEP + " and drops the index's stop words)"),
    "Method ListObjects": rt("native", "names", "FT._LIST, FT.ALIASLIST, FT.TAGVALS", cmd("ft._list", "ft.aliaslist", "ft.tagvals"), FULL,
                             "collections and databases from the index names, aliases of an index, tenants, namespaces and partitions as the values of their hidden tags; snapshots: unsupported"),
    "Method Load": rt("concealed", "command", "FT.INFO", OSS, FULL, "Redis keeps every document and index in memory: an existence check"),
    "Method RebuildIndex": rt("concealed", "recreate", "FT.ALIASLIST, FT.DROPINDEX without DD, FT.CREATE, FT.ALIASADD of the aliases", cmd("ft.aliaslist", "ft.dropindex", "ft.create", "ft.aliasadd"), OUTSIDE,
                              "the new index scans the keys in the background; aliases are added again (whether FT.DROPINDEX keeps them is not documented); concurrently is listed as ignored (the index serves queries while it scans)"),
    "Method RecommendSearch": rt("concealed", "search", "the average vector of the examples, then FT.SEARCH KNN", cmd("ft.search") + "; " + VECTORS, DEMO,
                                 "Qdrant's average_vector strategy (2 avg(positive) - avg(negative)) in the runtime; example records excluded by key; examples are ids or vectors"),
    "Method RefreshExternal": unsupported(EXTERNAL, OSS),
    "Method Release": unsupported("release; Redis keeps every document and index in memory and has no command that evicts one index", OSS, DEMO_U),
    "Method Restore": unsupported(NO_SNAPSHOTS, PERSIST),
    "Method Sample": rt("concealed", "sample", "SCAN or FT.AGGREGATE keys, sampled in the runtime", cmd("scan", "ft.aggregate"), FULL,
                        "random: a uniform sample (runs differ); first: the first records in key order"),
    "Method Scroll": rt("native", "scroll", "FT.AGGREGATE ... LOAD 1 @__key SORTBY ... LIMIT, then JSON.MGET", cmd("ft.aggregate"), DEMO,
                        "sorted by the sort clauses and the key (a total order); without a limit every page"),
    "Method Snapshot": unsupported(NO_SNAPSHOTS, PERSIST + "; " + cmd("bgsave"), DEMO_U),
    "Method SwapAlias": rt("native", "command", "FT.ALIASUPDATE", cmd("ft.aliasupdate"), FULL, "moves the alias to the new collection's index"),
    "Method Transaction": rt("native", "transaction", "WATCH, MULTI, JSON.SET/DEL, EXEC", TX, FULL,
                             "every step by key, planned before MULTI so that a failing step writes nothing; each step sees the documents earlier steps wrote; Redis runs the queued commands without interleaving and has no rollback of executed commands; every isolation level is met"),
    "Method Truncate": rt("native", "truncate", "SCAN MATCH prefix*, DEL", cmd("scan", "del"), FULL, "the index stays; namespace: the namespace's documents"),
    "Method Update": rt("native", "update", "documents read under WATCH, changed, JSON.SET in MULTI/EXEC", JSONDOC + "; " + TX, DEMO,
                        "set, remove-fields, array-append, array-remove, mode replace (payload fields not given removed; key, vectors and slices kept), records as source; the remaining ttl kept (PEXPIRE); if-version: unsupported"),
    "Method Upsert": rt("native", "write", "JSON.SET of each record, MULTI/EXEC", JSONDOC, FULL, "replaces existing documents"),
    "Method VectorSearch": rt("native", "search", "FT.SEARCH '<filter>=>[KNN k @field $vec AS vecdsl_score]' ... DIALECT 2", VECTORS + "; " + cmd("ft.search"), DEMO,
                              "the vector as a little-endian blob PARAMS entry of the attribute's TYPE; the distance converted to D3's similarity in the runtime"),
    # ---------------------------------------------------------------- concepts
    "Concept Alias": rt("native", "command", "FT.ALIASADD", cmd("ft.aliasadd"), FULL, "if-not-exists ignores an existing alias"),
    "Concept Analyzer": row("concealed", "LANGUAGE, STOPWORDS and NOSTEM of the index", "same", "same", cmd("ft.create") + "; " + STOPWORDS, DEMO,
                            "an index has one language (stemmer) and one stop-word list; standard and language tokenizers only (fixed separators); BM25 k1 and b: unsupported (constants); resources: unsupported (the Query Engine reads no dictionary files)"),
    "Concept AnalyzerFilter": row("concealed", "lowercase always; stop and stemmer through the index", "same", "same", cmd("ft.create"), OUTSIDE,
                                  "phonetic and synonym: not generated in 2.0 (PHONETIC, FT.SYNUPDATE), use text-query fuzzy, or operator or with the synonyms in the query text; length, ascii_folding, decompounder: unsupported"),
    "Concept AuthConfig": row("concealed", "username_password: the connection's user and password variables; roles: RoleBinding", "same", "same", SECURITY, FULL,
                              "mtls and certificates: not generated in 2.0 (rediss:// with client certificates), connect through a TLS proxy that holds the client certificate; api_key, token, sso, customer-managed keys, field encryption, audit log: unsupported"),
    "Concept BackupSchedule": unsupported("backup schedules; RDB save points (the save configuration) snapshot the whole server under one file name, not named backups", PERSIST),
    "Concept Cluster": row("concealed", "its collections", "same", "same", cmd("ft.create"), EVERY, "replication, sharding and limits: unsupported (" + SINGLE + ")"),
    "Concept ClusterLimit": unsupported("cluster limits; Redis has no setting that limits the number of indexes", cmd("ft.create")),
    "Concept CollectionLimit": unsupported("collection limits (x); the Query Engine has fixed limits (1024 attributes per index, 128 of them TEXT) and no per-index limit settings", cmd("ft.create"), EVERY),
    "Concept Connection": row("native", "`rt.connect` (redis.Connection, RESP2)", "`rt.connect` (createClient, RESP 2)", "`connect` (new Jedis, RESP2)", CLIENTS, DEMO,
                              "VECDSL_REDIS_URL, VECDSL_REDIS_USER and the password variable; 10 s connect and 30 s command timeouts; database 0 only (" + DB0 + "); embedded, api keys, a written password: unsupported"),
    "Concept Database": row("concealed", "a name prefix of its collections' indexes and keys", "same", "same", DB0, FULL,
                            "the Query Engine creates indexes in database 0 only, so a logical-db is <db>:<collection> for the index and <db>:<collection>: for the keys"),
    "Concept EmbeddingModel": unsupported("embedding models" + NO_MODELS, OSS),
    "Concept FieldLimit": unsupported("field limits; Redis does not validate document values (JSON documents have no constraints)", JSONDOC, EVERY),
    "Concept FileResource": unsupported("file resources; the Query Engine reads no dictionary or model files", cmd("ft.synupdate")),
    "Concept Function": unsupported("bm25 functions; the Query Engine indexes TEXT attributes for BM25 itself and has no function that produces sparse vectors", SCORERS, EVERY,
                                    "text_embedding, sparse_encoding and rerank functions: no models; custom: no derived fields"),
    "Concept GenerativeModel": unsupported("generative models; Redis Open Source runs no generative models", OSS),
    "Concept MetricsConfig": unsupported("metrics configuration; Redis reports statistics through INFO and the server configuration, not through objects a client creates", cmd("info")),
    "Concept Namespace": rt("concealed", "command", "FT.INFO", cmd("ft.info"), FULL, "a value of the hidden vecdsl_namespace tag (or the partition-key field); it exists through its documents"),
    "Concept Partition": rt("concealed", "command", "FT.INFO", cmd("ft.info"), FULL,
                            "a value of the hidden vecdsl_partition tag; writes without a partition go to the default one; keyed, ranged and sub-partitions: unsupported"),
    "Concept PayloadField": rt("native", "command", "FT.ALTER ... SCHEMA ADD", cmd("ft.alter"), FULL,
                               "numbers NUMERIC, strings, uuids, dates and booleans TAG (case-sensitive), full-text TEXT plus an exact TAG, arrays $.f[*], json sub-fields their own attributes; geo and geometry: not generated in 2.0 (GEO and GEOSHAPE attributes), store latitude and longitude as two float fields and filter by range; bytes and media: unsupported"),
    "Concept PayloadIndex": rt("concealed", "command", "FT.INFO", cmd("ft.create"), DEMO,
                               "every declared field is already an attribute of the kind the payload index names; another kind on the same field: not generated in 2.0 (a second attribute on the path), declare the field with the type the index needs; json: unsupported"),
    "Concept Quantization": row("concealed", "COMPRESSION LVQ8 of an SVS-VAMANA attribute", "same", "same", VECTORS, OUTSIDE,
                                "8-bit scalar quantization (Redis Open Source falls back from LVQ to scalar quantization); HNSW and FLAT, binary and product: unsupported"),
    "Concept ReplicationConfig": unsupported("replication; " + SINGLE, CLUSTER),
    "Concept Reranker": unsupported("rerankers; Redis Open Source runs no reranking models", OSS),
    "Concept RoleBinding": rt("native", "command", "ACL SETUSER name off resetkeys resetchannels -@all +@category ~prefix*", ACL, FULL,
                              "a user that cannot log in, with the categories read, write, search or all, limited to the collection's key prefix; if-not-exists: ACL GETUSER first"),
    "Concept ShardConfig": unsupported("sharding; " + SINGLE, CLUSTER),
    "Concept StorageConfig": unsupported("storage settings; Redis Open Source keeps data in memory and persists it with RDB and AOF files configured on the server", PERSIST + "; " + FLEX),
    "Concept Tenant": rt("concealed", "command", "FT.INFO", cmd("ft.info"), FULL, "a value of the hidden vecdsl_tenant tag (or the partition-key field)"),
    "Concept VectorCollection": rt("native", "command", "FT.CREATE ... ON JSON PREFIX 1 <collection>: ... SCHEMA", cmd("ft.create") + "; " + INDEXING_JSON, DEMO,
                                   "JSON documents under the key prefix, one attribute per field; ttl: EXPIRE on every write; auto-id: a varchar, text or uuid key gets a random UUID, and an insert returns the keys; a whole-number key: unsupported (MAPPING.md, Generated keys); not generated in 2.0: ttl-field (give the collection a ttl in seconds, or a ttl per write); deletion-protection, storage, tags, cross-ref: unsupported"),
    "Concept VectorDatabase": row("concealed", "its connection, clusters, logical databases and authentication", "same", "same", cmd("ft.create"), FULL, "metrics: unsupported"),
    "Concept VectorField": rt("native", "command", "FT.ALTER ... SCHEMA ADD $.f AS f VECTOR", cmd("ft.alter") + "; " + VECTORS, OUTSIDE,
                              "FLOAT32, FLOAT64, FLOAT16, BFLOAT16, INT8, UINT8; sparse and binary vectors, multi-vector fields and server-side embedding: unsupported"),
    "Concept VectorIndex": rt("native", "command", "VECTOR FLAT, HNSW (M, EF_CONSTRUCTION, EF_RUNTIME) or SVS-VAMANA (GRAPH_MAX_DEGREE, CONSTRUCTION_WINDOW_SIZE, SEARCH_WINDOW_SIZE)", VECTORS, DEMO,
                              "declared with the collection; on an existing collection `rt.recreate` creates the index again; no index: FLAT (exact); auto: HNSW; ivf, gpu and on-disk: unsupported"),
    "AlterOperation AddAliasOp": rt("native", "command", "FT.ALIASADD", cmd("ft.aliasadd"), FULL),
    "AlterOperation AddFieldOp": rt("native", "command", "FT.ALTER ... SCHEMA ADD", cmd("ft.alter"), FULL, "see the PayloadField and VectorField rows"),
    "AlterOperation AddFunctionOp": unsupported("bm25 functions; the Query Engine indexes TEXT attributes for BM25 itself and has no function that produces sparse vectors", SCORERS, EVERY),
    "AlterOperation DropFieldOp": rt("concealed", "rewrite", "the field deleted from every document, then `rt.recreate`", cmd("ft.alter", "ft.dropindex"), FULL,
                                     "FT.ALTER cannot remove an attribute; the primary key: unsupported"),
    "AlterOperation DropFunctionOp": unsupported("bm25 functions; the Query Engine indexes TEXT attributes for BM25 itself and has no function that produces sparse vectors", SCORERS, EVERY),
    "AlterOperation RenameFieldOp": rt("concealed", "rewrite", "the field renamed in every document, then `rt.recreate`", cmd("ft.alter", "ft.dropindex"), FULL,
                                       "later statements address the new name; the primary key: unsupported"),
    "AlterOperation SetPropertyOp": rt("concealed", "expire", "EXPIRE on every key under the prefix", cmd("expire"), FULL,
                                       "ttl: the existing keys and every later write of the program; consistency and dynamic hold already (one server, JSON documents take any field): an existence check; description: listed as ignored; tags and deletion-protection: unsupported"),
    "ExtensionItem ContextSearch": row("not-applicable", test=EVERY, notes="a Qdrant extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem ExtParam": row("native", "KNN query attributes of `rt.search`", "same", "same", VECTORS + " (EF_RUNTIME, EPSILON, HYBRID_POLICY, BATCH_SIZE, SEARCH_WINDOW_SIZE)", OUTSIDE,
                                  "extension redis keys on vector searches are KNN attributes; other keys and keys on writes and operations rejected by name; other vendors' blocks ignored"),
    "ExtensionItem InvertedIndexSettings": row("not-applicable", test=EVERY, notes="a Weaviate extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem ModelDeployment": row("not-applicable", test=EVERY, notes="a Vespa extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem PhasedRankProfile": row("not-applicable", test=EVERY, notes="a Vespa extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem RankProfileUse": row("not-applicable", test=EVERY, notes="a Vespa extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem RelevanceFeedback": row("not-applicable", test=EVERY, notes="a Qdrant extension item; the Redis generator reads only \"extension redis\""),
    "ExtensionItem SegmentOptimizers": row("not-applicable", test=EVERY, notes="a Qdrant extension item; the Redis generator reads only \"extension redis\""),
}


def clause(message, ref, test=EVERY):
    return row("unsupported", ref=ref, test=test, notes="message: " + message)


LABEL = row("not-applicable", test=EVERY, notes="statement label; names the generated method")
EXT = row("native", ref=VECTORS, test=OUTSIDE, notes="extension redis keys are KNN query attributes (ef_runtime, epsilon, hybrid_policy, batch_size, search_window_size, search_buffer_capacity, use_search_history); other keys rejected by name")
EXT_WRITE = row("unsupported", ref=VECTORS, test=EVERY, notes="extension redis keys are rejected by name on writes and operations (Redis's settings here are query attributes)")
COLL = row("native", ref=cmd("ft.create"), test=DEMO, notes="the index and key prefix of every statement")
CONSISTENCY = row("concealed", ref=TIERED, test=EVERY, notes="every level is met: a write is visible to the next command on the server (the tiered HNSW index also searches its flat buffer)")
AS_OF = clause("the 'as-of' clause; Redis keeps only the current value of each key", OSS, UNSUP)
NAMESPACE = row("concealed", ref=QUERY, test=FULL, notes="a TAG condition on vecdsl_namespace (or the partition-key field)")
TENANT = row("concealed", ref=QUERY, test=FULL, notes="a TAG condition on vecdsl_tenant (or the partition-key field)")
PARTITIONS = row("concealed", ref=QUERY, test=FULL, notes="a TAG condition on vecdsl_partition")
FILTER = row("native", ref=QUERY + "; " + DIALECTS + "; " + PARSER, test=DEMO,
             notes="a query string whose values are PARAMS ($p0, ...): NUMERIC ranges with exclusive bounds, TAG sets (case-sensitive) with prefix, infix and wildcard, TEXT terms, phrase ($slop 0, $inorder), fuzzy (%), ismissing() for null tests, {\"\"} on an INDEXEMPTY attribute for is_empty of a text field (of an array: refused, an empty array looks like a missing one); a negation (-) matches documents without the field; regex, length and element predicates: unsupported; not generated in 2.0: geo (store latitude and longitude as two float fields and filter by range); see MAPPING.md")
OUTPUT = row("native", ref=cmd("json.mget"), test=DEMO, notes="the documents read with JSON.MGET, projected to id, score, output fields and vectors in the runtime")
CURSOR = row("concealed", ref=cmd("ft.search") + " (LIMIT); " + PGV, test=SHAPES,
             notes="the key of the last hit of the previous page: the search ranks every match (KNN k and LIMIT set to the count of the matches), "
                   "the runtime keeps the hits after that record, then offset and limit; a cursor whose record is not among them returns no hits; "
                   "FT.AGGREGATE WITHCURSOR is a server cursor, not a record key (MAPPING note 33); with group-by or mmr: unsupported")
WITH_TOTAL = row("native", ref=cmd("ft.search"), test=FULL, notes="the result becomes {hits, total}: FT.SEARCH LIMIT 0 0 of the filter (and the text of a keyword search), independent of limit and offset")
EXPLAIN = row("concealed", ref=cmd("ft.search") + " (EXPLAINSCORE); " + VECTORS, test=SHAPES,
              notes="vector search: each hit carries explanation {metric, distance, score}, the server's distance and its D3 conversion (EXPLAINSCORE explains text scorers only); MAPPING note 34")
KEYWORD_EXPLAIN = row("native", ref=cmd("ft.search") + " (WITHSCORES EXPLAINSCORE); " + RS + "tests/pytests/test_scorers.py (reply: key, [score, explanation])", test=SHAPES,
                      notes="WITHSCORES EXPLAINSCORE: each hit carries the server's explanation of its BM25STD score (MAPPING note 34)")
HYBRID_EXPLAIN = row("concealed", ref=cmd("ft.search") + " (EXPLAINSCORE); " + HYBRID, test=SHAPES,
                     notes="the legs run on their own (fused in the runtime), keyword legs WITH EXPLAINSCORE; each hit carries explanation {fusion, legs: [{rank, score, explanation} or null per leg]} (MAPPING note 34)")
HIGHLIGHT = row("native", ref=cmd("ft.search") + " (INKEYS, RETURN, HIGHLIGHT FIELDS ... TAGS); " + HIGHLIGHTING, test=SHAPES,
                notes="FT.SEARCH of the search's text (the union of the keyword legs of a hybrid search) with INKEYS of the hits, RETURN and HIGHLIGHT FIELDS of single-value TEXT attributes, TAGS <b> </b>; "
                      "the hit carries highlight {field: [text]}; a hit the text does not match carries its text unmarked (pgvector note 31); other fields: unsupported (MAPPING note 37)")
HIGHLIGHT_NO_TEXT = unsupported("the 'highlight' clause on a search without text; HIGHLIGHT marks the terms of a text query", cmd("ft.search"))
RERANK = clause("the 'rerank' clause; Redis Open Source runs no reranking models", OSS)
AGG = row("concealed", ref=cmd("ft.search") + "; " + PGV, test=SHAPES,
          notes="over every match (score bounds applied), from the documents in the runtime: count, sum, avg, min, max, distinct_count and cardinality (exact), stats, terms and facet "
                "(by count, then the value; size 10 by default), histogram (numeric interval), percentiles 1, 5, 25, 50, 75, 95, 99 (percentile_cont); the result becomes {hits, aggregations}; "
                "range: unsupported (no bounds); date_histogram: unsupported (dates are TAG text); MAPPING note 36")
SORT = row("concealed", ref=cmd("ft.search") + "; " + PGV, test=SHAPES,
           notes="the hits the search selects by relevance, ordered by the sort keys in the runtime (missing values last, the relevance order breaking ties; sort-by relevance: the score); "
                 "FT.SEARCH SORTBY orders every match and drops the relevance selection (MAPPING note 35); with group-by: unsupported")
BOOST = row("concealed", ref=cmd("ft.search", "ft.aggregate") + "; " + PGV, test=SHAPES,
            notes="D8 in the runtime over every match: field_value, decay (gauss, exp, linear over numeric fields; rate 0.5 and offset 0 by default) and condition (the keys of its FT.AGGREGATE); "
                  "combine and apply multiply by default; the boosted score re-ranks; score native: unsupported (MAPPING note 38)")
SCORE_FORM = row("concealed", ref=DISTANCES + "; " + VECTORS, test=FULL,
                 notes="similarity: cosine 1 - d, dot 1 - d (d is 1 - dot), euclidean -sqrt(d) (d is the squared distance) (D3); native: the distance as the server returns it")
BOUNDS = row("concealed", ref=VECTORS, test=DEMO, notes="a condition on the converted score in the runtime, after the KNN candidates")
EXCLUDE = row("native", ref=cmd("json.mget"), test=EVERY, notes="left out of the projection")
WITH_VECTORS = row("native", ref=JSONDOC, test=FULL, notes="the vector fields of the documents (JSON arrays)")
PARAMS = row("native", ref=VECTORS, test=FULL,
             notes="candidates: EF_RUNTIME (HNSW) or SEARCH_WINDOW_SIZE (SVS-VAMANA); filter-strategy pre_filter: HYBRID_POLICY ADHOC_BF, post_filter and iterative: BATCHES; exhaustive: ADHOC_BF with a filter; timeout: TIMEOUT; probes and scan-budget: unsupported (no IVF, no visit bound); target-recall: unsupported (manifest absent); oversampling and rescore: listed as ignored")
OFFSET = row("native", ref=cmd("ft.search"), test=FULL, notes="KNN k is limit + offset, LIMIT offset limit")
TOPK = row("native", ref=cmd("ft.search"), test=DEMO, notes="KNN k and LIMIT")
INPUT = row("native", ref=VECTORS, test=DEMO, notes="vector: a blob parameter; id: the stored vector read with JSON.MGET first; text and image: unsupported (no models); sparse_vector and multi_vector: unsupported")
KEYWORD_INPUT = row("native", ref=CLASSES["Method KeywordSearch"]["ref"], test=DEMO,
                    notes="Takes text only. The inputs vector, id, sparse_vector, multi_vector and image are refused.")
HYBRID_INPUT = row("native", ref=VECTORS, test=DEMO,
                   notes="The vector leg takes vector or id; the keyword leg takes text. A leg without input takes the shared one. "
                         "The vector leg refuses text, sparse_vector, multi_vector and image.")
GROUP = row("concealed", ref=cmd("ft.search") + "; " + PGV, test=SHAPES,
            notes="every match grouped in the runtime by the field's value, groups in the order of their best hit, limit and offset counting groups; rows {group, hits}; "
                  "FT.AGGREGATE TOLIST returns the members unordered (MAPPING note 39); with cursor, sort or mmr: unsupported")
GROUP_SIZE = row("concealed", ref=cmd("ft.search") + "; " + PGV, test=SHAPES, notes="the best hits of each group, 1 by default")
MMR = row("concealed", ref=VECTORS + "; Carbonell and Goldstein, SIGIR 1998 (maximal marginal relevance)", test=SHAPES,
          notes="greedy MMR in the runtime over the first candidates (candidates, else ten times limit plus offset) with the D3 similarity of the diversity field (named, searched or the only vector field); "
                "hits keep their scores, in pick order (MAPPING note 40)")
WAIT = row("native", ref=cmd("waitaof") + "; " + TIERED, test=DEMO, notes="WAITAOF 1 0 after the write: the append-only file has fsynced it (writes are visible to the next command without waiting)")
WRITE_CONSISTENCY = row("concealed", ref=TX, test=EVERY, notes="listed as ignored: one server applies every write")
RECORD_HINT = row("concealed", ref=JSONDOC, test=EVERY, notes="listed as ignored (a size hint)")
SOURCE = row("native", ref=JSONDOC, test=DEMO, notes="inline records, parameters and files (`read_records`); each record one JSON document")
WRITE_NAMESPACE = row("concealed", ref=JSONDOC, test=FULL, notes="the namespace written into the hidden vecdsl_namespace field of each document")
WRITE_TENANT = row("concealed", ref=JSONDOC, test=FULL, notes="the tenant written into the hidden vecdsl_tenant field of each document")
WRITE_PARTITION = row("concealed", ref=JSONDOC, test=FULL, notes="the partition written into the hidden vecdsl_partition field of each document (the default partition when none is given)")
TTL = row("native", ref=cmd("expire"), test=FULL, notes="EXPIRE of each written key in the same MULTI/EXEC")
VECTOR_FIELD = row("native", ref=VECTORS, test=FULL, notes="the searched vector attribute; several vector fields per collection")
SLICE = row("concealed", ref=cmd("ft.aggregate") + "; " + PGV, test=SHAPES,
            notes="the keys whose key text's md5, in its first 28 bits, is the slice index modulo the slice count (pgvector note 35), kept from every page in sort order; "
                  "FT.AGGREGATE has no hash function over the key (MAPPING note 41)")

FEATURES = {
    "name": LABEL, "extensions": EXT, "collection": COLL, "consistency": CONSISTENCY, "asOf": AS_OF, "namespace": NAMESPACE,
    "tenant": TENANT, "partitions": PARTITIONS, "partition": WRITE_PARTITION, "filter": FILTER, "output": OUTPUT, "cursor": CURSOR,
    "withTotal": WITH_TOTAL, "explain": EXPLAIN, "highlighted": HIGHLIGHT, "reranker": RERANK, "aggregations": AGG, "sortClauses": SORT,
    "boost": BOOST, "scoreForm": SCORE_FORM, "bounds": BOUNDS, "excluded": EXCLUDE, "withVectors": WITH_VECTORS, "params": PARAMS,
    "offset": OFFSET, "topK": TOPK, "input": INPUT, "groupBy": GROUP, "groupSize": GROUP_SIZE, "mmr": MMR,
    "waitForPersistence": WAIT, "writeConsistency": WRITE_CONSISTENCY, "recordCountHint": RECORD_HINT, "source": SOURCE, "ttlSeconds": TTL,
    "vectorField": VECTOR_FIELD,
}

WRITE_SCOPE = {"namespace": WRITE_NAMESPACE, "tenant": WRITE_TENANT, "partition": WRITE_PARTITION}
WRITES = {"Insert", "Upsert", "Update", "Delete", "BulkImport", "Load", "Release", "Flush", "Compact", "Clone", "RebuildIndex", "Snapshot", "Restore"}
UNSUPPORTED_METHODS = {"DropSnapshot", "EmbeddingMigration", "GenerativeSearch", "RefreshExternal", "Restore", "Snapshot", "Release"}

KEYWORD = {
    "textQueryType": row("native", ref=QUERY + "; " + PARSER, test=FULL,
                         notes="match (all terms, or any with or), phrase ($slop 0; $inorder), term (VERBATIM), prefix (term*), phrase_prefix (the last term a prefix), fuzzy (%term%), wildcard (w'...'); query_string: unsupported (the generator never passes a value as query syntax); regexp: unsupported (no regular expressions)"),
    "searchFields": row("native", ref=QUERY, test=DEMO, notes="TEXT attributes; boosts as $weight per field group; without fields every TEXT attribute"),
    "matchOperator": row("native", ref=QUERY, test=FULL, notes="and: intersection of the terms; or: union"),
    "minShouldMatch": clause("the 'min-should-match' clause; the query syntax combines terms with intersection, union and optional (~) terms and has no minimum number of matching terms", QUERY),
    "fuzziness": row("native", ref=QUERY + " (fuzzy matching: %, %%, %%%)", test=FULL,
                     notes="Levenshtein distance 1 to 3 per term (the number of % around the term); AUTO: unsupported (the query syntax sets the "
                           "distance only by the number of %, up to 3, and has no distance chosen by term length; unsupportedConstructsRaiseTheirReason "
                           "asserts the message); the status covers the numeric values only"),
    "slop": row("native", ref=QUERY + " (query attributes $slop, $inorder)", test=FULL, notes="the slop of a phrase"),
}

OVERRIDES = {
    "Alter": {"target": row("native", ref=cmd("ft.alter"), test=FULL, notes="collections and aliases; other concepts: unsupported"),
              "newName": row("concealed", ref=cmd("rename", "ft.create"), test=FULL, notes="RENAME of every key to the new prefix, a new index, the old index dropped"),
              "operations": row("native", ref=cmd("ft.alter"), test=FULL, notes="see the AlterOperation rows")},
    "AwaitIndex": {"index": row("native", ref=cmd("ft.info"), test=FULL, notes="the collection's index"),
                   "state": row("concealed", ref=INFO, test=FULL, notes="listed as ignored: ready is awaited"),
                   "timeoutSeconds": row("native", ref=INFO, test=FULL, notes="the polling deadline (60 s by default)")},
    "BatchQuery": {"queries": row("concealed", ref=cmd("ft.search"), test=OUTSIDE, notes="one helper method per query")},
    "BulkImport": {**WRITE_SCOPE, "location": row("concealed", ref=JSONDOC, test=FULL, notes="file:// and paths read by the runtime; other schemes: unsupported"),
                   "format": row("concealed", ref=JSONDOC, test=FULL, notes="json (arrays and JSON Lines) and csv (the header row names the fields, each cell is typed by its field); parquet, numpy, lance, iceberg, vortex: unsupported"),
                   "batchSize": row("native", ref=TX, test=OUTSIDE, notes="records per MULTI/EXEC"),
                   "parallelism": row("concealed", ref=TX, test=EVERY, notes="listed as ignored; batches run one after another"),
                   "continuous": clause("continuous import; Redis has no ingestion pipeline (clients write the documents)", OSS, UNSUP),
                   "onConflict": row("native", ref=JSONDOC, test=OUTSIDE, notes="as for insert"),
                   "async": row("concealed", ref=TX, test=EVERY, notes="listed as ignored; the import finishes before the call returns")},
    "Clone": {"sourceDatabase": clause("cloning a deployment; " + SINGLE, CLUSTER),
              "sourceCollection": row("concealed", ref=cmd("copy"), test=FULL, notes="the copied keys"),
              "targetName": row("concealed", ref=cmd("ft.create"), test=FULL, notes="the new index and key prefix"),
              "mode": row("concealed", ref=cmd("copy"), test=UNSUP, notes="snapshot: a full copy; shallow: unsupported (no copy-on-write keys)"),
              "asOf": clause("the 'as-of' clause; Redis keeps only the current value of each key", OSS, UNSUP)},
    "Compact": {"targetSegments": row("concealed", ref=RS + "src/fork_gc.c", test=EVERY, notes="listed as ignored"),
                "async": row("concealed", ref=RS + "src/fork_gc.c", test=EVERY, notes="listed as ignored")},
    "Count": {"exact": row("native", ref=cmd("ft.search"), test=EVERY, notes="the total of FT.SEARCH is exact")},
    "Create": {"target": row("native", ref=cmd("ft.create"), test=FULL, notes="a declared concept, created"),
               "definition": row("native", ref=cmd("ft.create"), test=DEMO, notes="see the Concept rows"),
               "ifNotExists": row("native", ref=cmd("ft.create", "acl-getuser"), test=DEMO, notes="FT.CREATE and FT.ALIASADD ignore 'already exists'; roles: ACL GETUSER first"),
               "nested": row("native", ref=cmd("ft.create"), test=FULL, notes="statements after the concept")},
    "Delete": {**WRITE_SCOPE, "ids": row("native", ref=cmd("del"), test=DEMO, notes="DEL of the keys"),
               "deleteAll": row("native", ref=cmd("scan", "del"), test=FULL, notes="DEL of every key under the prefix (tenant and namespace still apply)"),
               "deleteLimit": row("native", ref=cmd("ft.aggregate"), test=FULL, notes="the first n matching keys in key order")},
    "Describe": {"includeStats": row("native", ref=cmd("ft.info"), test=FULL, notes="num_docs"),
                 "includeIndexProgress": row("native", ref=INFO, test=FULL, notes="indexing and percent_indexed")},
    "DistanceMatrix": {"sampleSize": row("concealed", ref=cmd("scan"), test=FULL, notes="records sampled in the runtime (10 by default)"),
                       "matrixLimit": row("concealed", ref=VECTORS, test=FULL, notes="neighbours per sampled record (3 by default)")},
    "Drop": {"target": row("native", ref=cmd("ft.dropindex"), test=FULL, notes="see the Concept rows"),
             "ifExists": row("native", ref=cmd("ft._list"), test=DEMO, notes="FT._LIST first for collections; FT.ALIASDEL ignores a missing alias")},
    "GetById": {"ids": row("native", ref=cmd("json.mget"), test=DEMO, notes="in the order given"),
                "namespace": row("concealed", "`slices={\"vecdsl_namespace\": [...]}`", "`slices: { vecdsl_namespace: [...] }`",
                                 "`\"slices\", args(\"vecdsl_namespace\", list(...))`", cmd("json.mget") + "; " + JSONDOC, FULL,
                                 "the runtime keeps the documents of the ids whose namespace attribute holds the namespace (the attribute every write stores)"),
                "tenant": row("concealed", "`slices={\"vecdsl_tenant\": [...]}`", "`slices: { vecdsl_tenant: [...] }`",
                              "`\"slices\", args(\"vecdsl_tenant\", list(...))`", cmd("json.mget") + "; " + JSONDOC, FULL,
                              "the runtime keeps the documents of the ids whose tenant attribute (vecdsl_tenant or the partition key) holds the tenant"),
                "partitions": row("concealed", "`slices={\"vecdsl_partition\": [...]}`", "`slices: { vecdsl_partition: [...] }`",
                                  "`\"slices\", args(\"vecdsl_partition\", list(...))`", cmd("json.mget") + "; " + JSONDOC, FULL,
                                  "the runtime keeps the documents of the ids whose partition attribute is one of the partitions")},
    "HybridSearch": {"input": HYBRID_INPUT,
                     "fusion": row("native", ref=HYBRID + "; " + NORM, test=DEMO, notes="rrf on the server (one keyword and one vector leg); weighted and relative_score fused in the runtime as D3 defines them"),
                     "fusionConstant": row("native", ref=HYBRID, test=DEMO, notes="CONSTANT of COMBINE RRF (60 by default)"),
                     "alpha": row("concealed", ref=HYBRID, test=FULL, notes="weights alpha and 1 - alpha of one vector leg and one other leg, fused in the runtime"),
                     "params": row("native", ref=cmd("ft.hybrid"), test=EVERY, notes="timeout: TIMEOUT; vector settings come from each vector leg's params"),
                     "scoreForm": row("concealed", ref=HYBRID, test=EVERY, notes="native is listed as ignored: the fused score has one form"),
                     "withTotal": row("concealed", ref=HYBRID + "; " + PGV, test=SHAPES,
                                      notes="the number of fused candidates (the union of the leg windows, score bounds applied), the pgvector target's count; the legs run on their own (MAPPING note 34)"),
                     "explain": HYBRID_EXPLAIN,
                     "legs": row("concealed", ref=HYBRID, test=DEMO, notes="vector legs (several vector fields allowed) and keyword legs; leg limits (limit + offset by default) and leg filters; a leg's filter and the search's filter both hold for the leg; bounds of a vector leg as a condition on the leg's similarity after its limit, before the fusion")},
    "Insert": {**WRITE_SCOPE, "onConflict": row("native", ref=JSONDOC + "; " + TX, test=FULL, notes="error, ignore, update and replace (replace the document)")},
    "KeywordSearch": {**KEYWORD, "input": KEYWORD_INPUT, "explain": KEYWORD_EXPLAIN, "params": row("concealed", ref=cmd("ft.search"), test=EVERY, notes="timeout: TIMEOUT; the vector settings are listed as ignored (a text search uses no vector index)"),
                      "scoreForm": row("concealed", ref=SCORERS, test=EVERY, notes="the BM25 score has one form")},
    "ListObjects": {"kind": row("native", ref=cmd("ft._list"), test=FULL, notes="see the method row"),
                    "scope": row("native", ref=cmd("ft._list"), test=FULL, notes="a logical-db for collections, a collection for indexes, aliases, tenants, namespaces and partitions"),
                    "prefix": row("native", ref=cmd("ft._list"), test=FULL, notes="names starting with the prefix"),
                    "listLimit": row("native", ref=cmd("ft._list"), test=FULL, notes="the first n names after sorting")},
    "Load": {"partitions": row("concealed", ref=OSS, test=OUTSIDE, notes="every partition is in memory")},
    "Release": {"partitions": clause("release; Redis keeps every document and index in memory and has no command that evicts one index", OSS)},
    "RebuildIndex": {"index": row("concealed", ref=cmd("ft.create"), test=OUTSIDE, notes="the collection's index"),
                     "concurrently": row("concealed", ref=cmd("ft.create"), test=OUTSIDE, notes="listed as ignored: the new index serves queries while it scans")},
    "RecommendSearch": {"highlighted": HIGHLIGHT_NO_TEXT,
                        "positives": row("concealed", ref=VECTORS, test=DEMO, notes="ids (stored vectors) or vectors"),
                        "negatives": row("concealed", ref=VECTORS, test=DEMO, notes="ids (stored vectors) or vectors"),
                        "lookupCollection": row("concealed", ref=cmd("json.mget"), test=EVERY, notes="examples read under that collection's prefix")},
    "Sample": {"sampleSize": row("concealed", ref=cmd("scan"), test=FULL, notes="n records"),
               "method": row("native", ref=cmd("ft.aggregate"), test=FULL, notes="random or first")},
    "Scroll": {"scrollLimit": row("native", ref=cmd("ft.aggregate"), test=DEMO, notes="LIMIT; without it every page of 1000"),
               "sliceIndex": SLICE, "sliceTotal": SLICE,
               "sortClauses": row("native", ref=cmd("ft.aggregate"), test=FULL, notes="SORTBY @field ASC|DESC over NUMERIC and TAG attributes, the key last; relevance: unsupported")},
    "SwapAlias": {"alias": row("native", ref=cmd("ft.aliasupdate"), test=FULL, notes="the alias"),
                  "oldCollection": row("native", ref=cmd("ft.aliasupdate"), test=FULL, notes="not checked: the alias moves"),
                  "newCollection": row("native", ref=cmd("ft.aliasupdate"), test=FULL, notes="the index the alias names")},
    "Transaction": {"isolationLevel": row("concealed", ref=TX, test=FULL, notes="every level is met: queued commands run without interleaving after WATCH confirmed the read documents"),
                    "methods": row("native", ref=TX, test=FULL, notes="insert, upsert, update and delete by key; filtered steps: unsupported (queued commands answer only at EXEC); bulk-import: the records of the file are one write step")},
    "Truncate": {"namespace": row("concealed", ref=cmd("ft.aggregate", "del"), test=FULL, notes="deletes the namespace's documents")},
    "Update": {**WRITE_SCOPE, "values": row("native", ref=JSONDOC, test=DEMO, notes="the fields set in the document"),
               "mode": row("concealed", ref=JSONDOC, test=FULL, notes="replace: payload fields the update does not set are removed (field defaults are listed as ignored on Redis); key, vectors and slices kept"),
               "ids": row("native", ref=JSONDOC, test=DEMO, notes="the documents of the keys"),
               "removedFields": row("native", ref=JSONDOC, test=FULL, notes="the fields removed from the document"),
               "appendFields": row("native", ref=JSONDOC, test=FULL, notes="items appended (an absent array starts empty)"),
               "arrayRemoveFields": row("native", ref=JSONDOC, test=FULL, notes="every item equal to a given one removed, order kept"),
               "source": row("native", ref=JSONDOC, test=FULL, notes="each record sets the fields it carries on the document of its key; records without a document change nothing; with set or the array clauses: unsupported"),
               "ifVersion": clause("if-version; Redis keys carry no version number, and the generator adds no version field (WATCH protects a write only within one client's read-modify-write)", TX, DEMO_U)},
    "Upsert": {**WRITE_SCOPE, "batchSize": row("native", ref=TX, test=OUTSIDE, notes="records per MULTI/EXEC")},
    "VectorSearch": {"metric": row("native", ref=VECTORS, test=EVERY, notes="the attribute's DISTANCE_METRIC; another metric: unsupported (fixed when the index is created)"),
                     "queryModel": clause("the 'model' clause; generated Redis programs embed no query text" + NO_MODELS, OSS),
                     "exact": row("concealed", ref=VECTORS + " (HYBRID_POLICY ADHOC_BF)", test=FULL, notes="FLAT searches exactly; HNSW and SVS-VAMANA with a filter: ADHOC_BF; without a filter: unsupported"),
                     "elementScope": clause("the 'within' clause; a multi-value vector attribute scores a document by its nearest vector and does not report which element matched", VECTORS),
                     "prefetches": row("concealed", ref=VECTORS + "; " + cmd("ft.search") + " (INKEYS)", test=SHAPES,
                                       notes="each stage a KNN query of its own input, field and filter keeping its stage limit, nested stages restricting it with INKEYS; the search ranks every match "
                                             "restricted with INKEYS to the stages' keys (Qdrant's prefetch, pgvector note 34); stage weight and params listed as ignored (MAPPING note 40)"),
                     "highlighted": HIGHLIGHT_NO_TEXT},
}



def cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def kwarg(name, value="..."):
    """A keyword argument of a runtime call as each printer writes it."""
    return f"`{name}={value}`", f"`{name}: {value}`", f"`\"{name}\", {value}`"


def same(text):
    """Command words or query text the generator builds once, identical in the three programs."""
    return (f"`{text}`",) * 3


def ignored(feature, method):
    note = f"Ignored on Redis: {feature} on {method}."
    return f"`\"\"\"{note}\"\"\"`", f"`// {note}`", f"`/** {note} */`"


QUERIES = {"VectorSearch", "KeywordSearch", "HybridSearch", "RecommendSearch", "Scroll", "Sample", "Count", "DistanceMatrix"}

# The arguments or command words the generator emits for an option of a statement: (Python, TypeScript, Java), by feature name.
FRAGMENTS = {
    "alias": lambda m: same("FT.ALIASUPDATE <alias> <index>"),
    "alpha": lambda m: kwarg("weights", "[alpha, 1 - alpha]"),
    "appendFields": lambda m: kwarg("append", "{field: [...]}"),
    "arrayRemoveFields": lambda m: kwarg("remove", "{field: [...]}"),
    "async": lambda m: ignored("async", m),
    "batchSize": lambda m: kwarg("batch_size", "n"),
    "bounds": lambda m: tuple(a + ", " + b for a, b in zip(kwarg("low"), kwarg("high"))),
    "collection": lambda m: same("FT.SEARCH <index> ...") if m in QUERIES else kwarg("prefix", "\"<collection>:\""),
    "concurrently": lambda m: ignored("concurrently", m),
    "consistency": lambda m: ignored("consistency", m),
    "definition": lambda m: same("FT.CREATE <index> ON JSON PREFIX 1 <collection>: ..."),
    "deleteAll": lambda m: kwarg("all", "True"),
    "deleteLimit": lambda m: kwarg("limit", "n"),
    "exact": lambda m: same("KNN ... (FLAT scan)") if m == "VectorSearch" else same("FT.SEARCH ... LIMIT 0 0"),
    "excluded": lambda m: kwarg("output", "[...]"),
    "extensions": lambda m: same("<option> <value>"),
    "filter": lambda m: same("@field:{$p0} ... PARAMS ... DIALECT 2"),
    "format": lambda m: kwarg("location", "\"file://...\""),
    "fusion": lambda m: kwarg("fusion", "\"rrf\""),
    "fusionConstant": lambda m: kwarg("k", "n"),
    "fuzziness": lambda m: same("%term% (distance 1), %%term%% (2), %%%term%%% (3)"),
    "ids": lambda m: kwarg("ids", "[...]"),
    "ifExists": lambda m: kwarg("if_exists", "True"),
    "ifNotExists": lambda m: same("FT.INFO <index> first"),
    "includeIndexProgress": lambda m: kwarg("progress", "True"),
    "includeStats": lambda m: kwarg("stats", "True"),
    "index": lambda m: kwarg("index", "\"<index>\""),
    "input": lambda m: kwarg("blobs", "{\"vec\": ...}") if m != "KeywordSearch" else kwarg("texts", "{...}"),
    "isolationLevel": lambda m: ignored("isolationLevel", m),
    "kind": lambda m: kwarg("kind", "\"collections\""),
    "legs": lambda m: kwarg("legs", "[{\"command\": ...}, ...]"),
    "listLimit": lambda m: kwarg("limit", "n"),
    "location": lambda m: kwarg("location", "\"file://...\""),
    "lookupCollection": lambda m: kwarg("lookup", "{...}"),
    "matchOperator": lambda m: same("(a b) or (a | b)"),
    "matrixLimit": lambda m: kwarg("limit", "n"),
    "method": lambda m: kwarg("first", "True"),
    "methods": lambda m: kwarg("steps", "[...]"),
    "metric": lambda m: kwarg("metric", "\"cosine\""),
    "mode": lambda m: kwarg("set", "{...}"),
    "namespace": lambda m: same("@vecdsl_namespace:{$p0}") if m in QUERIES else kwarg("slices", "{\"vecdsl_namespace\": ...}"),
    "newName": lambda m: kwarg("target", "\"<new name>:\""),
    "sourceCollection": lambda m: kwarg("prefix", "\"<collection>:\""),
    "targetName": lambda m: kwarg("target", "\"<name>:\""),
    "negatives": lambda m: kwarg("lookup", "{..., \"negative_ids\": [...]}"),
    "nested": lambda m: same("FT.CREATE ..."),
    "newCollection": lambda m: same("FT.ALIASUPDATE <alias> <index>"),
    "oldCollection": lambda m: same("FT.ALIASUPDATE <alias> <index>"),
    "offset": lambda m: same("LIMIT <offset> <limit>"),
    "onConflict": lambda m: kwarg("policy", "\"error\""),
    "operations": lambda m: same("FT.DROPINDEX and FT.CREATE"),
    "output": lambda m: kwarg("output", "[...]"),
    "parallelism": lambda m: ignored("parallelism", m),
    "params": lambda m: same("EF_RUNTIME n, TIMEOUT ms"),
    "partition": lambda m: kwarg("slices", "{\"vecdsl_partition\": ...}"),
    "partitions": lambda m: same("@vecdsl_partition:{$p0 | $p1}"),
    "positives": lambda m: kwarg("lookup", "{..., \"positive_ids\": [...]}"),
    "prefix": lambda m: kwarg("prefix", "\"...\""),
    "queries": lambda m: ("`[self.<name>_query_0(), ...]`", "`[await this.<name>Query0(), ...]`", "`list(<name>Query0(), ...)`"),
    "recordCountHint": lambda m: ignored("recordCountHint", m),
    "removedFields": lambda m: kwarg("delete", "[...]"),
    "sampleSize": lambda m: kwarg("size", "n"),
    "scope": lambda m: kwarg("database", "\"...\""),
    "scoreForm": lambda m: kwarg("native", "True"),
    "scrollLimit": lambda m: same("LIMIT 0 n"),
    "searchFields": lambda m: same("@field:(...) => {$weight: w}"),
    "slop": lambda m: same("=> {$slop: n; $inorder: true}"),
    "sortClauses": lambda m: same("SORTBY 2 @field DESC") if m == "Scroll" else kwarg("shape", "{\"sort\": [...]}"),
    "cursor": lambda m: kwarg("shape", "{\"cursor\": ...}"),
    "explain": lambda m: same("WITHSCORES EXPLAINSCORE") if m == "KeywordSearch" else kwarg("shape", "{\"explain\": ...}"),
    "highlighted": lambda m: kwarg("shape", "{\"highlight\": {\"command\": [\"FT.SEARCH\", ..., \"HIGHLIGHT\", ...]}}"),
    "aggregations": lambda m: kwarg("shape", "{\"aggregations\": [...]}"),
    "boost": lambda m: kwarg("shape", "{\"boost\": {...}}"),
    "groupBy": lambda m: kwarg("shape", "{\"group\": {...}}"),
    "groupSize": lambda m: kwarg("shape", "{\"group\": {\"size\": n}}"),
    "mmr": lambda m: kwarg("shape", "{\"mmr\": {...}}"),
    "prefetches": lambda m: kwarg("shape", "{\"stages\": [...]}"),
    "sliceIndex": lambda m: kwarg("shape", "{\"slice\": [i, n]}"),
    "sliceTotal": lambda m: kwarg("shape", "{\"slice\": [i, n]}"),
    "source": lambda m: kwarg("records", "[...]"),
    "state": lambda m: ignored("state", m),
    "target": lambda m: same("FT.CREATE, FT.DROPINDEX or FT.ALTER"),
    "targetSegments": lambda m: ignored("targetSegments", m),
    "tenant": lambda m: same("@vecdsl_tenant:{$p0}") if m in QUERIES else kwarg("slices", "{\"vecdsl_tenant\": ...}"),
    "textQueryType": lambda m: same("\"a b\" (phrase), a* (prefix), %a% (fuzzy)"),
    "timeoutSeconds": lambda m: kwarg("timeout", "n"),
    "topK": lambda m: same("KNN n ... LIMIT 0 n") if m != "KeywordSearch" else same("LIMIT 0 n"),
    "ttlSeconds": lambda m: kwarg("ttl", "n"),
    "values": lambda m: kwarg("set", "{...}"),
    "vectorField": lambda m: same("@<field> $vec"),
    "waitForPersistence": lambda m: kwarg("wait", "True"),
    "withTotal": lambda m: kwarg("shape", "{\"total\": True}") if m == "HybridSearch" else kwarg("total", "{\"command\": [\"FT.SEARCH\", ..., \"LIMIT\", \"0\", \"0\"]}"),
    "withVectors": lambda m: kwarg("vectors", "[...]"),
    "writeConsistency": lambda m: ignored("writeConsistency", m),
}


def with_calls(method, feature, entry):
    """The row with the fragment the generator emits in the call columns, for native and concealed rows that have none."""
    if entry is None or entry["status"] not in ("native", "concealed") or entry["py"] \
            or entry["notes"].startswith("the statement is"):
        return entry
    fragment = FRAGMENTS.get(feature)
    if fragment is None:
        return entry
    py, ts, java = fragment(method)
    return dict(entry, py=py, ts=ts, java=java)


def feature_row(method, feature):
    return with_calls(method, feature, plain_feature_row(method, feature))


def plain_feature_row(method, feature):
    if method in UNSUPPORTED_METHODS and feature != "name":
        return row("unsupported", ref=CLASSES["Method " + method]["ref"], test=EVERY, notes="the statement is unsupported")
    entry = OVERRIDES.get(method, {}).get(feature)
    if entry is not None:
        return entry
    if feature == "extensions" and method in WRITES:
        return EXT_WRITE
    return FEATURES.get(feature)


def shapes_exercised(workspace):
    """The constructs the statements of samples/redis_coverage.vecDSL exercise, by the keyword scan of the other samples."""
    import sample_scan
    grammar = sample_scan.Grammar(workspace / "org.ftn.vecDSL/src/org/ftn/vecDSL/VecDSL.xtext")
    methods = [name for name in grammar.info if grammar.opening(name)]
    return sample_scan.scan(grammar, workspace / "org.ftn.vecDSL.tests/samples/redis_coverage.vecDSL", methods, [], [])


def main(ecore, target):
    workspace = Path(ecore).resolve().parents[3]
    import test_columns
    found = test_columns.exercising(workspace, "redis", "RedisCoverageTest", FULL, DEMO, OUTSIDE)
    found[SHAPES] = shapes_exercised(workspace)
    classes, rows, features = ecore_inventory.inventory(ecore)
    parents = {s for c in classes.values() for s in c["supers"]}
    lines, missing = [], []
    counts = {s: [0, 0] for s in STATUSES}
    pending_rows = []
    for root in ecore_inventory.ROOTS:
        for name in rows[root]:
            if name in parents:
                continue
            key = f"{root} {name}"
            entry = CLASSES.get(key)
            if entry is None:
                missing.append(key)
                continue
            lines.append((key, name, entry))
    for method in rows["Method"]:
        if method in parents:
            continue
        for feature, *_ in features[method]:
            entry = feature_row(method, feature)
            key = f"{method}.{feature}"
            if entry is None:
                missing.append(key)
                continue
            if not entry["notes"].startswith("the statement is"):
                entry = test_columns.honest(key, entry, found, (FULL, DEMO, OUTSIDE, SHAPES), (FULL, DEMO, OUTSIDE, EVERY, SHAPES))
            lines.append((key, method, entry))
    if missing:
        sys.exit("rows without a status: " + ", ".join(missing))
    for key, rule, entry in lines:
        if entry["status"] not in STATUSES:
            sys.exit(f"row {key} has status {entry['status']}")
        counts[entry["status"]][0 if " " in key else 1] += 1
        if "generation pending" in entry["notes"]:
            pending_rows.append(key)
    out = [HEADER, "| construct | grammar rule | status | Python call | TypeScript call | Java call | reference | test name | notes |",
           "|---|---|---|---|---|---|---|---|---|"]
    for key, rule, e in lines:
        out.append("| " + " | ".join(cell(x) for x in (key, rule, e["status"], e["py"], e["ts"], e["java"], e["ref"], e["test"], e["notes"])) + " |")
    total = {s: counts[s][0] + counts[s][1] for s in STATUSES}
    out.append("")
    out.append(f"{len(lines)} rows. Counts (rows): " + ", ".join(f"{s} {total[s]}" for s in STATUSES) + ", not mapped 0; classes alone: "
               + ", ".join(f"{s} {counts[s][0]}" for s in STATUSES) + "; method features: " + ", ".join(f"{s} {counts[s][1]}" for s in STATUSES)
               + f". Rows marked \"generation pending\": {len(pending_rows)} ({', '.join(pending_rows)}).")
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(out) + "\n")
    print(out[-1])


HEADER = """# vecDSL coverage: Redis

Redis Open Source 8.10.3 (`redis:8.10.3-trixie`, the official image with the bundled Query Engine RediSearch v8.10.1 and JSON v8.10.0, port 6379 on 127.0.0.1, append-only persistence in the named volume on `/data`), Python `redis` 8.1.0 to <8.2, TypeScript `redis` (node-redis) 6.3.1, Java Jedis 8.0.2 with Gson 2.14.0 (versions checked on 2026-11-12). Rows are generated from `model/generated/VecDSL.ecore` by `tools/redis_coverage.py`: every concrete Method, Concept, AlterOperation and ExtensionItem class, then every structural feature of each Method class. Status: native (one Redis command or a fixed command sequence Redis offers for the construct), concealed (commands that compose Redis features into the exact vecDSL semantics, or runtime work over their replies), unsupported (Redis Open Source, its license or this deployment lack it; the generator raises the message), not-applicable (cannot occur for Redis). A part whose note says \"not generated in 2.0\" is something Redis offers and vecDSL 2.0 does not generate: the generator refuses it, and the note names the way out. Every command argument array is built by the generator (`RedisIndex.java`, `RedisQuery.java`, `RedisStatements.xtend`) and sent by `vecdsl_redis_runtime.py`, `vecdslRedisRuntime.ts` or `RedisRuntime.java`, so the three programs send identical commands; values are PARAMS or separate arguments, never part of a query string. Collections are FT indexes over JSON documents (Query Engine model); vector sets are recorded in CAPABILITY-PROPOSAL.md.

"""

if __name__ == "__main__":
    import legacy_check  # The old ECORE TARGET form, --check and --workspace
    sys.exit(legacy_check.run(main, __file__, sys.argv[1:]))
