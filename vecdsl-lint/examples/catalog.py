"""vecdsl-lint example (Python): a product catalogue on DuckDB through VDBC.

Detection forms (EMBEDDING.md, section 2): the language=vecdsl marker holds a valid program; the first argument of
connection.prepare holds a program with a deliberate error (the field name `embeding`).
"""

from vecdsl import vdbc

# language=vecdsl
CATALOG = """script productCatalog
targets [ duckdb, qdrant ]
param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
param maxPrice : float = 60
createProducts: create collection products {
    primary id
    field id type int
    field title type varchar max-length 256
    field price type float
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector $queryVector using embedding
    output [title, price] where price lte $maxPrice
"""


def search() -> None:
    with vdbc.connect("vecdsl:duckdb::memory:") as connection:
        catalog = connection.prepare(CATALOG)
        catalog.execute("createProducts")
        statement = connection.prepare("""script productSearch
param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
createProducts: create collection products {
    primary id
    field id type int
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector $queryVector using embeding output [id]
""")
        statement.bind("queryVector", [0.8, 0.2, 0.1, 0.0])
        print(statement.execute("similar").rows())
