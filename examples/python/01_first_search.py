"""Create a collection, store three books and find the ones closest to a query vector."""

from vecdsl import vdbc

PROGRAM = """
script bookshop
param q : vector

create collection books {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 3 metric cosine
}

insert into books values [
    { id: 1, title: "Vector search in practice", embedding: [0.9, 0.1, 0.0] },
    { id: 2, title: "Graph databases",           embedding: [0.6, 0.7, 0.1] },
    { id: 3, title: "Baking bread at home",      embedding: [0.0, 0.1, 0.9] }
] wait

// "nearest" is a label: the results are read under this name.
nearest: vector-search in books top 2 query vector $q using embedding output [title]
"""

# DuckDB runs inside this process, so there is no server to start.
with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(PROGRAM)   # parses the program and checks it for DuckDB
    statement.bind("q", [1.0, 0.0, 0.0])      # the value of $q
    results = statement.execute()

    for hit in results["nearest"].rows():
        print(f"{hit.score:.3f}  {hit.fields['title']}")
