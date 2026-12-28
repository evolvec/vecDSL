"""Run one program on two engines. Only the address changes."""

import tempfile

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
    { id: 2, title: "Graph databases",           embedding: [0.6, 0.7, 0.1] }
] wait

nearest: vector-search in books top 2 query vector $q using embedding output [title]
"""

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    addresses = [
        "vecdsl:duckdb::memory:",
        f"vecdsl:lancedb:{folder}",
        # A server works the same way: add its address, for Qdrant vecdsl:qdrant:http://localhost:6333
    ]
    for address in addresses:
        with vdbc.connect(address) as connection:
            statement = connection.prepare(PROGRAM)
            statement.bind("q", [1.0, 0.0, 0.0])
            print(address.split(":")[1])
            for hit in statement.execute()["nearest"].rows():
                print(f"  {hit.score:.3f}  {hit.fields['title']}")
