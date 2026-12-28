"""Programs and cases of the Execute checks that the conformance corpus does not cover.

The programs are inputs: the runner sends their text in a case, and a host adapter may use them in its own checks. The
cases carry the expectations, which stay with the runner (ADAPTER.md). Every program declares what it names (D3) and
begins by dropping what it creates, so a case can run on an instance that earlier cases used.

| program | statements | for |
|---|---|---|
| `tck_exec` | drop, create, two inserts (one with a bound title), a scroll matching the bound title, a vector search, a count | T-SEC-2, T-EXEC-5 (refused: writes), T-CONN-4 |
| `tck_exec_plain` | `tck_exec` with `title` a plain varchar (not full-text), for targets that make a full-text field the record's document, where an equality test with a bound value is refused (Chroma: the generator builds its document pattern from a literal, VC003), and for targets that filter a full-text field by text match only (Pinecone, VC003) | T-SEC-2, T-EXEC-5 on those targets |
| `tck_env` | an insert whose note is `env("VDBC_TCK_NOTE")`, a get by id | T-BIND-6 |
| `tck_literals` | an insert and a scroll whose string literal holds quotes, a backslash, braces, `$1` and `%s` | T-SEC-3 |
| `tck_order` | drop, then a count of the dropped collection (fails at the vendor), then the create | T-EXEC-3, T-ERR-1 |
| `tck_readonly` | three `list` statements (the only read-only statements that name nothing a program must declare) | T-EXEC-5 |
| `tck_readonly_aliases` | the same with `list aliases` for `list databases`, for targets without logical databases (Qdrant and Weaviate refuse `list databases`, VC003) | T-EXEC-5 on those targets |
| `tck_readonly_collections` | three `list collections` statements (one with a prefix), for targets without logical databases or collection aliases (Pinecone refuses both, VC003) | T-EXEC-5 on those targets |
| `tck_slow` | a bulk import of `../big.jsonl` (written by the adapter, 100000 rows) | T-EXEC-4, T-CAP-4 (cancel), T-EXEC-6 |
| `tck_ins` | drop, create, an insert of a bound title and an `env(...)` note, a scroll with a string literal (the sentinels of `INS_SENTINELS`) | T-INS-4 |
| `tck_visibility` | drop, create, an insert without `wait`, a count, a vector search, an update, a get, a delete, a count, a payload index created over the records, a filtered vector search through it | T-EXEC-7 (D26) |
| `tck_null_rule` | drop, create with two nullable fields, an insert of two records with the fields and two without, six filtered scrolls | T-SEM-1 |
| `tck_long_text` | drop, create with a full-text field of max-length 60000, an insert of a bound long text, a short one and none, four filtered scrolls, a keyword search | T-SEM-1 on the targets of `LONG_TEXTS` |
| `tck_auto_id` | drop, create an `auto-id` collection, two equal inserts, a count, a scroll, a vector search | T-SEM-1 on the targets of `AUTO_ID_TARGETS` |
| `tck_legs`, `tck_legs_exact`, `tck_legs_sparse`, `tck_legs_oracledb`, `tck_legs_milvus` | drop, create, an insert of four records, hybrid searches with a filter on the search and on a leg, a bounded leg, and the legs or statements only some targets have | T-SEM-1 on the targets of `LEG_TARGETS` |

T-EXEC-7 (D26) has one case per target, `sequence@<target>`: the program writes no `wait`, so each
statement passes only if the generated runtime makes the effect of the statements before it visible (SPEC 6.4,
"Execution", item 9). The three adapters answer it with the generic steps of an Execute case.

T-EXEC-6 has two cases per target without kit data (`running@<target>`, `not-started@<target>`): cancellation needs a
second thread and a statement that is running, which steps cannot express, so the adapter performs and judges them
(ADAPTER.md, "T-EXEC-6").
"""

from __future__ import annotations

from typing import Any

PROGRAMS: dict[str, str] = {
    "tck_exec": r"""script tckExec
param title : text = "plain"
param queryVector : vector = [1.0, 0.0, 0.0, 0.0]

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar full-text
    field note type varchar
    vector-field embedding type float_vector dim 4 metric cosine {
        vector-index embeddingIndex family hnsw
    }
} if-not-exists

seed: insert into items values [
    { id: 1, title: "alpha", note: "n1", embedding: [1.0, 0.0, 0.0, 0.0] },
    { id: 2, title: "beta", note: "n2", embedding: [0.0, 1.0, 0.0, 0.0] }
] wait

addBound: insert into items values [ { id: 3, title: $title, note: "bound", embedding: [0.0, 0.0, 1.0, 0.0] } ] wait

findBound: scroll in items limit 10 output [title, note] where title eq $title

nearest: vector-search in items top 2 query vector $queryVector using embedding output [title, note]

total: count in items
""",
    "tck_exec_plain": r"""script tckExecPlain
param title : text = "plain"
param queryVector : vector = [1.0, 0.0, 0.0, 0.0]

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar
    field note type varchar
    vector-field embedding type float_vector dim 4 metric cosine {
        vector-index embeddingIndex family hnsw
    }
} if-not-exists

seed: insert into items values [
    { id: 1, title: "alpha", note: "n1", embedding: [1.0, 0.0, 0.0, 0.0] },
    { id: 2, title: "beta", note: "n2", embedding: [0.0, 1.0, 0.0, 0.0] }
] wait

addBound: insert into items values [ { id: 3, title: $title, note: "bound", embedding: [0.0, 0.0, 1.0, 0.0] } ] wait

findBound: scroll in items limit 10 output [title, note] where title eq $title

nearest: vector-search in items top 2 query vector $queryVector using embedding output [title, note]

total: count in items
""",
    "tck_env": r"""script tckEnv

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar
    field note type varchar
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists

addEnv: insert into items values [ { id: 1, title: "env", note: env("VDBC_TCK_NOTE"), embedding: [1.0, 0.0] } ] wait

readBack: get from items ids [1] output [title, note]
""",
    # T-SEC-3 has a collection of its own: after T-SEC-2's items (title full-text), Vespa cannot add the
    # attribute aspect of a plain string field to the same document type without a restart.
    "tck_literals": r"""script tckLiterals

dropItems: drop literals if-exists

createItems: create collection literals {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists

seed: insert into literals values [
    { id: 1, title: "it's \"quoted\" \\ back {x} $1 %s '' \" OR \"1\"=\"1", embedding: [1.0, 0.0] },
    { id: 2, title: "plain", embedding: [0.0, 1.0] }
] wait

findLiteral: scroll in literals limit 10 output [title] where title eq "it's \"quoted\" \\ back {x} $1 %s '' \" OR \"1\"=\"1"

everything: scroll in literals limit 10 output [title]
""",
    "tck_order": r"""script tckOrder

dropItems: drop items if-exists

countMissing: count in items

createItems: create collection items {
    primary id
    field id type int
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists
""",
    "tck_order_alter": r"""script tckOrder

dropItems: drop items if-exists

countMissing: alter items { set description = "tck" }

createItems: create collection items {
    primary id
    field id type int
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists
""",
    "tck_order_describe": r"""script tckOrder

dropItems: drop items if-exists

countMissing: describe items

createItems: create collection items {
    primary id
    field id type int
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists
""",
    "tck_readonly": r"""script tckReadOnly

collectionNames: list collections

databaseNames: list databases

moreNames: list collections limit 5
""",
    "tck_readonly_aliases": r"""script tckReadOnlyAliases

collectionNames: list collections

aliasNames: list aliases

moreNames: list collections limit 5
""",
    "tck_readonly_collections": r"""script tckReadOnlyCollections

collectionNames: list collections

prefixNames: list collections prefix "tck"

moreNames: list collections limit 5
""",
    "tck_slow": r"""script tckSlow

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists

bulkLoad: bulk-import into items from "file://../big.jsonl"

total: count in items
""",
    "tck_visibility": r"""script tckVisibility

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar
    field tag type varchar
    vector-field embedding type float_vector dim 4 metric cosine {
        vector-index embeddingIndex family hnsw
    }
} if-not-exists

seed: insert into items values [
    { id: 1, title: "alpha", tag: "a", embedding: [1.0, 0.0, 0.0, 0.0] },
    { id: 2, title: "beta", tag: "b", embedding: [0.0, 1.0, 0.0, 0.0] },
    { id: 3, title: "gamma", tag: "b", embedding: [0.0, 0.0, 1.0, 0.0] }
]

afterSeed: count in items

nearest: vector-search in items top 2 query vector [1.0, 0.5, 0.0, 0.0] using embedding output [title]

retitle: update items set { title: "delta" } ids [3]

readBack: get from items ids [3] output [title]

removeOne: delete from items ids [1]

afterDelete: count in items

addTagIndex: create items if-not-exists with {
    create payload-index tagIndex on tag kind keyword
}

tagged: vector-search in items top 2 query vector [0.0, 1.0, 0.5, 0.0] using embedding output [title] where tag eq "b"
""",
    "tck_ins": r"""script tckIns
param title : text = "plain"

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field title type varchar
    field note type varchar
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists

seed: insert into items values [ { id: 1, title: $title, note: env("VDBC_TCK_INS_SECRET"), embedding: [1.0, 0.0] } ]

findLiteral: scroll in items limit 5 output [title] where title eq "tck-ins-literal-9c2b"
""",
}

LITERAL = 'it\'s "quoted" \\ back {x} $1 %s \'\' " OR "1"="1'
"""The value of the string literal of `tck_literals` (the program writes it with vecDSL's escapes)."""

TRICKY = "O'Brien \"q\" \\ back ' OR '1'='1 -- %_* $1 {x} ``"
"""A bound text with quotes, a backslash and the query syntax of SQL, LanceDB filters and format strings."""

INS_SENTINELS = {"bound": "tck-ins-bound-5e1d", "literal": "tck-ins-literal-9c2b", "url": "tck-ins-host-7a40",
                 "credential": "tck-ins-secret-31f8", "variable": "VDBC_TCK_INS_SECRET"}
"""The sentinel strings of T-INS-4 (SPEC 13, item 5): a bound value, the string literal of `tck_ins`, a host name in a
URL and the value of a credential variable; none may appear in a recorded line, the literal only as program text
with the recorder's flag."""

PROGRAMS["tck_null_rule"] = r"""script tckNullRule

dropItems: drop items if-exists

createItems: create collection items {
    primary id
    field id type int
    field tag type varchar nullable
    field level type int nullable
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists

seed: insert into items values [
    { id: 1, tag: "a", level: 1, embedding: [1.0, 0.0, 0.0, 0.0] },
    { id: 2, tag: "b", level: 2, embedding: [0.0, 1.0, 0.0, 0.0] },
    { id: 3, embedding: [0.0, 0.0, 1.0, 0.0] },
    { id: 4, embedding: [0.0, 0.0, 0.0, 1.0] }
] wait

tagA: scroll in items limit 10 output [tag] where tag eq "a"

tagNotA: scroll in items limit 10 output [tag] where tag neq "a"

tagNotIn: scroll in items limit 10 output [tag] where tag not_in ["a"]

levelAbove: scroll in items limit 10 output [tag] where level gt 1

notLevelAbove: scroll in items limit 10 output [tag] where not level gt 1

notEither: scroll in items limit 10 output [tag] where not (tag eq "a" or level eq 2)
"""
"""T-SEM-1: two records hold tag and level, two lack both; Definition 7.20 decides every
filter (SEMANTICS.md section 5, items (a), (c) and (g)). The expected keys are computed by hand from the definition."""

def _pool_program(name: str, candidates: bool) -> str:
    records = ",\n".join(f'    {{ id: {i}, tag: "{"a" if i % 2 else "b"}", embedding: [{1.0 + i / 1000:.3f}, {i % 7 / 10:.1f}, '
                          f'{i % 5 / 10:.1f}, 0.5] }}' for i in range(1, 121))
    pool = " params { candidates 100 }" if candidates else ""
    return (f"script {name}\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {{\n    primary id\n"
            "    field id type int\n    field tag type varchar\n    vector-field embedding type float_vector dim 4 metric cosine {\n"
            "        vector-index embeddingIndex family hnsw\n    }\n} if-not-exists\n\n"
            f"seed: insert into items values [\n{records}\n] wait\n\ntotal: count in items\n\n"
            'totalA: count in items where tag eq "a"\n\n'
            f"top100: vector-search in items top 100 query vector [1.0, 0.1, 0.1, 0.5] using embedding{pool} output [tag]\n")


PROGRAMS["tck_pool"] = _pool_program("tckPool", False)
PROGRAMS["tck_pool_candidates"] = _pool_program("tckPoolCandidates", True)
"""T-SEM-1: 120 records under an HNSW index; a count without `exact` is the number of matching records
 and a search with top 100 returns 100 records, with and without a written pool of 100 (rule R-C)."""

POOL_UNMAPPED = ("weaviate", "pinecone")
"""Targets that refuse a written `candidates` (Weaviate sets ef on the index, Pinecone exposes no query-time effort):
their T-SEM-1 has no case with the written pool."""

PROGRAMS["tck_long_text"] = r"""script tckLongText
param body : text

dropArticles: drop articles if-exists

createArticles: create collection articles {
    primary id
    field id type int
    field body type varchar max-length 60000 full-text
    vector-field embedding type float_vector dim 2 metric cosine
}

seed: insert into articles values [
    { id: 1, body: $body, embedding: [1.0, 0.0] },
    { id: 2, body: "a short text", embedding: [0.0, 1.0] },
    { id: 3, embedding: [0.5, 0.5] }
] wait

same: scroll in articles limit 10 output [body] where body eq $body

different: scroll in articles limit 10 output [id] where body neq $body

long: scroll in articles limit 10 output [id] where body length gt 4000

starts: scroll in articles limit 10 output [id] where body prefix "opening"

found: search in articles top 3 query text "zanzibar" fields [body] output [body]
"""


def long_text(length: int) -> str:
    """A text of the length whose first word is opening and whose last is zanzibar."""
    return "opening " + ("storage engine " * length)[:length - 17] + " zanzibar"


_LEGS = """script tckLegs

dropBooks: drop books if-exists

createBooks: create collection books {
    primary id
    field id type int
    field title type varchar max-length 64 full-text
    field tag type varchar
    field level type int
    vector-field embedding type float_vector dim 4 metric cosine {
        vector-index embeddingIndex family hnsw
    }
%(members)s}

seed: insert into books values [
    { id: 1, title: "alpha database", tag: "a", level: 1, embedding: [1.0, 0.0, 0.0, 0.0]%(first)s },
    { id: 2, title: "alpha two", tag: "a", level: 2, embedding: [0.8, 0.6, 0.0, 0.0]%(second)s },
    { id: 3, title: "beta three", tag: "b", level: 1, embedding: [0.6, 0.8, 0.0, 0.0]%(third)s },
    { id: 4, title: "beta four", tag: "a", level: 3, embedding: [0.0, 1.0, 0.0, 0.0]%(fourth)s }
] wait

twoFilters: hybrid-search in books top 10 fusion rrf {
    vector { query vector [1.0, 0.0, 0.0, 0.0] using embedding where level lt 3 }
    keyword { query text "beta" fields [title] }
} output [tag] where tag eq "a"

boundedLeg: hybrid-search in books top 10 fusion rrf {
    vector { query vector [1.0, 0.0, 0.0, 0.0] using embedding bounds min 0.7 }
    keyword { query text "four" fields [title] }
} output [tag]
%(more)s"""

_LEG = """
%s: hybrid-search in books top 10 fusion rrf {
    vector { %s }
    keyword { query text "four" fields [title]%s }
} output [tag]
"""
_NEAREST = "query vector [1.0, 0.0, 0.0, 0.0] using embedding"
_EXACT = _LEG % ("exactLeg", _NEAREST + " limit 2 exact", "") + _LEG % ("otherMetric", "query vector [1.0, 0.0, 0.0, 0.0] using copy metric euclidean limit 2", "")
_SPARSE = _LEG % ("sparseLeg", "query sparse_vector sparse { 7: 1.0 } using words", "")
_ORACLE = """
fuzzyWords: search in books top 10 query text "databse" text-query fuzzy fields [title] output [tag]

rebuild: rebuild-index embeddingIndex

nearest: vector-search in books top 2 query vector [1.0, 0.0, 0.0, 0.0] using embedding output [tag]
"""
_MILVUS = _LEG.replace('"four"', '"beta four" text-query phrase') % ("phraseLeg", _NEAREST + " limit 2", "") \
    + _LEG.replace("four", "beta four") % ("allWordsLeg", _NEAREST + " limit 2", " operator and")

LEG_KEYS = {"twoFilters": [1, 2, 4], "boundedLeg": [1, 2, 4]}
"""The keys of the hybrid searches of tck_legs. twoFilters: the vector leg holds level lt 3 and tag a (1, 2), the keyword
leg beta and tag a (4). boundedLeg: the similarities to the query are 1, 0.8, 0.6 and 0, so the bound keeps 1 and 2; four
adds 4."""
LEG_TARGETS: dict[str, tuple[str, dict[str, list[int]]]] = {
    "duckdb": ("", {}), "pgvector": ("", {}), "redis": ("", {}), "vespa": ("", {}),
    "oracledb": (_ORACLE, {"fuzzyWords": [1], "nearest": [1, 2]}),
    "elasticsearch": (_EXACT + _SPARSE, {"exactLeg": [1, 2, 4], "otherMetric": [1, 2, 4], "sparseLeg": [1, 4]}),
    "opensearch": (_EXACT + _SPARSE, {"exactLeg": [1, 2, 4], "otherMetric": [1, 2, 4], "sparseLeg": [1, 4]}),
    "milvus": (_MILVUS, {"phraseLeg": [1, 2, 4], "allWordsLeg": [1, 2, 4]}),
    "mongodb": (_EXACT, {"exactLeg": [1, 2, 4], "otherMetric": [1, 2, 4]}),
}
"""T-SEM-1: the targets whose hybrid search filters, bounds or scores a leg in generated SQL, commands or the runtime, the
statements only they have, and the keys of these. An exact leg and a leg with another metric keep their two nearest
records (1, 2); the sparse leg finds the records whose sparse vector has dimension 7 (1, 4). Only record 4 holds both words
of "beta four", as a phrase and in any order."""


def legs_program(target: str) -> str:
    """The name of the target's tck_legs program, which holds the statements the target has."""
    more, _ = LEG_TARGETS[target]
    copy, sparse = _EXACT in more, _SPARSE in more
    name = "tck_legs" + ("_oracledb" if more == _ORACLE else "_sparse" if sparse else "_exact" if copy else "_milvus" if more == _MILVUS else "")
    vectors = {"first": "[1.0, 0.0, 0.0, 0.0]", "second": "[0.8, 0.6, 0.0, 0.0]", "third": "[0.6, 0.8, 0.0, 0.0]",
               "fourth": "[0.0, 1.0, 0.0, 0.0]"}
    values = {record: (f", copy: {vector}" if copy else "")
              + (f", words: sparse {{ {7 if record in ('first', 'fourth') else 9}: 1.0 }}" if sparse else "")
              for record, vector in vectors.items()}
    members = ("    vector-field copy type float_vector dim 4\n" if copy else "") \
        + ("    vector-field words type sparse_float_vector\n" if sparse else "")
    if more == _MILVUS:  # a keyword search reads the sparse field that a bm25 function fills
        members = ("    vector-field words type sparse_float_vector {\n        vector-index wordsIndex family sparse_inverted\n"
                   "    }\n    function textWords type bm25 input [title] output [words]\n")
    PROGRAMS[name] = _LEGS % {"more": more, "members": members, **values}
    return name


for _target in LEG_TARGETS:
    legs_program(_target)

PROGRAMS["tck_auto_id"] = r"""script tckAutoId

dropNotes: drop notes if-exists

createNotes: create collection notes auto-id {
    primary id
    field id type varchar max-length 36
    field title type varchar
    vector-field embedding type float_vector dim 2 metric cosine
}

seed: insert into notes values [
    { title: "alpha", embedding: [1.0, 0.0] },
    { title: "beta", embedding: [0.0, 1.0] }
] wait

again: insert into notes values [
    { title: "alpha", embedding: [1.0, 0.0] },
    { title: "beta", embedding: [0.0, 1.0] }
] wait

total: count in notes

everything: scroll in notes limit 10 output [title]

nearest: vector-search in notes top 2 query vector [1.0, 0.1] using embedding output [title]
"""
AUTO_ID_TARGETS = ("duckdb", "pgvector", "oracledb", "elasticsearch", "opensearch", "mongodb", "weaviate", "redis", "vespa", "milvus")
"""T-SEM-1: the targets that generate the keys of an `auto-id` collection. Four inserted records have four different keys,
and the key an insert returns at a position is the key of the record at that position (SEMANTICS.md section 3, Insert)."""

LONG_TEXTS = {"oracledb": {"long-text": 5000, "longer-text": 40000}}
"""Targets that store a text field above a size in another column type, and the lengths written and read back: Oracle keeps
text above 4000 bytes in a CLOB, and its drivers bind text above 32767 bytes as one."""

NULL_RULE_KEYS = {"tagA": [1], "tagNotA": [2, 3, 4], "tagNotIn": [2, 3, 4], "levelAbove": [2], "notLevelAbove": [1, 3, 4],
                  "notEither": [3, 4]}
"""The keys each statement of tck_null_rule returns under Definition 7.20, compared as sets (scroll order is
target-defined)."""


NULL_RULE_REFUSED = {"chroma": "VC003"}
"""Targets that refuse tck_null_rule before execution: Chroma has no exact form for a negated range
on a field some records lack (`not level gt 1`)."""


CHECKS = ("T-SEC-2", "T-SEC-3", "T-EXEC-3", "T-EXEC-5", "T-CONN-5", "T-REG-2", "T-EXEC-6", "T-EXEC-7")
CHECKS += ("T-SEM-1",)  # The null rule of Definition 7.20 on every target

NO_DATABASES = ("qdrant", "weaviate")
"""Targets that refuse `list databases` (no logical databases; Weaviate's multi-tenancy is per collection): their
read-only program lists aliases instead."""
NO_DATABASES_NOR_ALIASES = ("pinecone",)
"""Targets that refuse both `list databases` and `list aliases` (Pinecone: an API key reaches one project, and its
aliases name namespaces inside an index): their read-only program lists collections three ways."""
FULL_TEXT_BY_MATCH_ONLY = ("pinecone", "weaviate")  # weaviate: refused comparison on full-text
"""Targets that refuse a comparison on a full-text field (Pinecone filters full-text fields by text match only, VC003):
their T-SEC-2 and T-EXEC-5 cases take `tck_exec_plain`."""


DOCUMENT_TARGETS = ("chroma",)
"""Targets that make a full-text field the record's document and refuse an equality test on it with a bound value:
their T-SEC-2 and T-EXEC-5 cases take `tck_exec_plain`."""


def exec_program(target: str | None) -> str:
    """The program of T-SEC-2 and of T-EXEC-5's refused write for a target."""
    return "tck_exec_plain" if target in DOCUMENT_TARGETS + FULL_TEXT_BY_MATCH_ONLY else "tck_exec"


def readonly_program(target: str | None) -> str:
    """The read-only program of T-EXEC-5 for a target."""
    if target in NO_DATABASES_NOR_ALIASES:
        return "tck_readonly_collections"
    return "tck_readonly_aliases" if target in NO_DATABASES else "tck_readonly"


READ_OF_MISSING_IS_EMPTY = ("mongodb",)
"""Targets that answer a read of a missing collection with no records instead of an error (MongoDB: an aggregation on a
missing collection returns no documents, so `count in items` after `drop items` is 0)."""
READ_WITHOUT_APPLICATION_IS_UNREACHABLE = ("vespa",)
"""Targets whose query endpoint does not listen while no application is deployed (Vespa: after the drop of the last
collection a count is a refused connection, VN000, not a vendor error)."""


def order_program(target: str | None) -> str:
    """The program of T-EXEC-3 and T-ERR-1 for a target: its second statement fails at the vendor. On a target where a
    read of a missing collection is empty, that statement is a `collMod` of the missing collection (`tck_order_alter`);
    where the query endpoint is down without an application, a `describe` of the missing collection, which the config
    server answers with 404 (`tck_order_describe`). The label stays `countMissing`, which the expectations
    name."""
    if target in READ_OF_MISSING_IS_EMPTY:
        return "tck_order_alter"
    return "tck_order_describe" if target in READ_WITHOUT_APPLICATION_IS_UNREACHABLE else "tck_order"


def _case(check: str, case: str, program: str | None, steps: list[dict[str, Any]], expect: dict[str, Any],
          target: str | None) -> Any:
    from tcklib.cases import Case

    source = {"text": PROGRAMS[program], "name": program} if program else None
    inputs = {"program": source, "target": target, "connection": "core", "steps": steps}
    return Case(check, case, inputs, ["execution"], {"kind": "execute", "expect": expect})


def build(check: str, targets: list[str]) -> list[Any]:
    """The cases of an Execute check of this module for the targets (each case runs on the runner's --url)."""
    cases = []
    for target in targets:
        cases.extend(_build(check, target))
    return cases


def _adapter_case(check: str, case: str, program: str, target: str) -> Any:
    """A case the adapter performs and judges itself (no kit data, ADAPTER.md)."""
    from tcklib.cases import Case

    inputs = {"program": {"text": PROGRAMS[program], "name": program}, "target": target, "connection": "core",
              "steps": []}
    return Case(check, case, inputs, [], {"kind": "adapter"}, kit_data=False)


def _build(check: str, target: str) -> list[Any]:
    at = f"@{target}"
    if check == "T-EXEC-6":
        return [_adapter_case(check, "running" + at, "tck_slow", target),
                _adapter_case(check, "not-started" + at, "tck_slow", target)]
    if check == "T-SEC-2":
        return [_case(check, "bound-text" + at, exec_program(target),
                      [{"op": "prepare"}, {"op": "bind", "name": "title", "value": TRICKY}, {"op": "execute"}],
                      {"steps": [{"step": 2, "ok": True}],
                       "rows": {"findBound": [{"key": 3, "fields": {"title": TRICKY, "note": "bound"}}]},
                       "values": {"total": 3}}, target),
                _case(check, "injection" + at, exec_program(target),
                      [{"op": "prepare"}, {"op": "bind", "name": "title", "value": "' OR '1'='1"},
                       {"op": "execute"}],
                      {"steps": [{"step": 2, "ok": True}],
                       "rows": {"findBound": [{"key": 3, "fields": {"title": "' OR '1'='1", "note": "bound"}}]}},
                      target)]
    if check == "T-SEC-3":
        return [_case(check, "literal" + at, "tck_literals", [{"op": "prepare"}, {"op": "execute"}],
                      {"steps": [{"step": 1, "ok": True}],
                       "rows": {"findLiteral": [{"key": 1, "fields": {"title": LITERAL}}],
                                "everything": [{"key": 1, "fields": {"title": LITERAL}},
                                               {"key": 2, "fields": {"title": "plain"}}]}}, target)]
    if check == "T-EXEC-3":
        return [_case(check, "stop" + at, order_program(target), [{"op": "prepare"}, {"op": "execute"}],
                      {"failure": {"step": 1, "class": "ExecutionError", "codePrefix": "VE", "failedIndex": 1,
                                   "failedLabel": "countMissing", "completed": ["dropItems"]}}, target)]
    if check == "T-EXEC-5":
        return [_case(check, "refused-write" + at, exec_program(target),
                      [{"op": "prepare"}, {"op": "execute", "options": {"onError": "continue"}}],
                      {"steps": [{"step": 1, "raises": "VC007"}]}, target),
                _case(check, "read-only" + at, readonly_program(target),
                      [{"op": "prepare"}, {"op": "execute", "options": {"onError": "continue"}}],
                      {"steps": [{"step": 1, "ok": True}],
                       "kinds": {"collectionNames": "VALUE",
                                 ("prefixNames" if target in NO_DATABASES_NOR_ALIASES else
                                  "aliasNames" if target in NO_DATABASES else "databaseNames"): "VALUE",
                                 "moreNames": "VALUE"}},
                      target)]
    if check == "T-EXEC-7":
        return [_case(check, "sequence" + at, "tck_visibility", [{"op": "prepare"}, {"op": "execute"}],
                      {"steps": [{"step": 1, "ok": True}],
                       "values": {"afterSeed": 3, "afterDelete": 2},
                       "rows": {"nearest": [{"key": 1, "fields": {"title": "alpha"}},
                                            {"key": 2, "fields": {"title": "beta"}}],
                                "readBack": [{"key": 3, "fields": {"title": "delta"}}],
                                "tagged": [{"key": 2, "fields": {"title": "beta"}},
                                           {"key": 3, "fields": {"title": "delta"}}]}}, target)]
    if check == "T-SEM-1":
        pool = {"steps": [{"step": 1, "ok": True}], "values": {"total": 120, "totalA": 60}, "rowCounts": {"top100": 100}}
        null_expect: dict[str, Any] = {"steps": [{"step": 1, "ok": True}], "keys": NULL_RULE_KEYS}
        if target in NULL_RULE_REFUSED:  # a loud refusal with the reason
            null_expect = {"steps": [{"step": 1, "raises": NULL_RULE_REFUSED[target]}]}
        cases = [_case(check, "null" + at, "tck_null_rule", [{"op": "prepare"}, {"op": "execute"}],
                       null_expect, target),
                 _case(check, "pool" + at, "tck_pool", [{"op": "prepare"}, {"op": "execute"}], pool, target)]
        if target not in POOL_UNMAPPED:
            cases.append(_case(check, "written-pool" + at, "tck_pool_candidates", [{"op": "prepare"}, {"op": "execute"}],
                               pool, target))
        if target in LEG_TARGETS:
            cases.append(_case(check, "legs" + at, legs_program(target), [{"op": "prepare"}, {"op": "execute"}],
                               {"steps": [{"step": 1, "ok": True}], "keys": LEG_KEYS | LEG_TARGETS[target][1]}, target))
        if target in AUTO_ID_TARGETS:
            cases.append(_case(check, "auto-id" + at, "tck_auto_id", [{"op": "prepare"}, {"op": "execute"}],
                               {"steps": [{"step": 1, "ok": True}], "values": {"total": 4},
                                "rowCounts": {"everything": 4, "nearest": 2},
                                "generatedKeys": {"inserts": {"seed": ["alpha", "beta"], "again": ["alpha", "beta"]},
                                                  "readBy": "everything", "field": "title"}}, target))
        for name, length in LONG_TEXTS.get(target, {}).items():
            text = long_text(length)
            cases.append(_case(check, name + at, "tck_long_text",
                               [{"op": "prepare"}, {"op": "bind", "name": "body", "value": text}, {"op": "execute"}],
                               {"steps": [{"step": 2, "ok": True}],
                                "keys": {"same": [1], "different": [2, 3], "long": [1], "starts": [1], "found": [1]},
                                "rows": {"same": [{"key": 1, "fields": {"body": text}}]}}, target))
        return cases
    if check == "T-CONN-5":
        return [_case(check, "autocommit" + at, None, [{"op": "commit"}, {"op": "rollback"}],
                      {"steps": [{"step": 0, "ok": True}, {"step": 1, "raises": "VC007"}]}, target)]
    if check == "T-REG-2":
        return [_case(check, "userinfo" + at, None, [{"op": "connect", "url": f"vecdsl:{target}:s3://user:secret@b/x"}],
                      {"steps": [{"step": 0, "raises": "VN002"}]}, target),
                _case(check, "option" + at, None,
                      [{"op": "connect", "url": "{connection}", "options": {"password": "secret"}}],
                      {"steps": [{"step": 0, "raises": "VN002"}]}, target)]
    return []
