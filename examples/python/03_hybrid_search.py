"""Search by meaning and by words at the same time, and merge the two rankings."""

from vecdsl import vdbc

PROGRAM = """
script articles
param q : vector
param words : text

create collection articles {
    primary id
    field id type int
    field title type varchar full-text
    vector-field embedding type float_vector dim 3 metric cosine
}

insert into articles values [
    { id: 1, title: "How to reset a router",          embedding: [0.9, 0.1, 0.0] },
    { id: 2, title: "Error E42 on the coffee maker",  embedding: [0.2, 0.9, 0.1] },
    { id: 3, title: "Slow internet at home",          embedding: [0.8, 0.2, 0.1] }
] wait

byMeaning: vector-search in articles top 2 query vector $q using embedding output [title]

byWords: search in articles top 2 query text $words fields [title] output [title]

// Reciprocal rank fusion (rrf) merges by position, so the two kinds of score need not be comparable.
both: hybrid-search in articles top 3 fusion rrf {
    vector { query vector $q using embedding }
    keyword { query text $words fields [title] }
} output [title]
"""

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(PROGRAM)
    statement.bind("q", [1.0, 0.1, 0.0])
    statement.bind("words", "E42 router")
    results = statement.execute()

    for label in ("byMeaning", "byWords", "both"):
        print(label)
        for hit in results[label].rows():
            print(f"  {hit.fields['title']}")
