"""Combine a vector search with conditions on ordinary fields, and run the same search with different values."""

from vecdsl import vdbc

PROGRAM = """
script shop
param q : vector
param maxPrice : float

create collection products {
    primary id
    field id type int
    field name type varchar
    field category type varchar
    field price type float
    vector-field embedding type float_vector dim 3 metric cosine
}

insert into products values [
    { id: 1, name: "Trail shoes",   category: "shoes",   price: 89.0,  embedding: [0.9, 0.1, 0.1] },
    { id: 2, name: "Road shoes",    category: "shoes",   price: 129.0, embedding: [0.8, 0.3, 0.1] },
    { id: 3, name: "Running socks", category: "clothes", price: 12.0,  embedding: [0.9, 0.2, 0.0] },
    { id: 4, name: "City sneakers", category: "shoes",   price: 59.0,  embedding: [0.4, 0.8, 0.2] }
] wait

affordable: vector-search in products top 3 query vector $q using embedding
    output [name, price]
    where category eq "shoes" and price lte $maxPrice
"""

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(PROGRAM)
    statement.bind("q", [1.0, 0.1, 0.1])
    statement.bind("maxPrice", 100)
    print("up to 100:")
    for hit in statement.execute()["affordable"].rows():
        print(f"  {hit.fields['name']}, {hit.fields['price']}")

    # Run only the search again, with another limit. The records are still there.
    statement.bind("maxPrice", 150)
    print("up to 150:")
    for hit in statement.execute("affordable").rows():
        print(f"  {hit.fields['name']}, {hit.fields['price']}")
