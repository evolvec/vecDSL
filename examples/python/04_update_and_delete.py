"""Change, replace, count and delete records."""

from vecdsl import vdbc

PROGRAM = """
script inventory

create collection items {
    primary id
    field id type int
    field name type varchar
    field stock type int
    vector-field embedding type float_vector dim 2 metric cosine
}

insert into items values [
    { id: 1, name: "Lamp",  stock: 4, embedding: [1.0, 0.0] },
    { id: 2, name: "Chair", stock: 0, embedding: [0.0, 1.0] }
] wait

// Changes one field and keeps the others.
sold: update items set { stock: 3 } ids [1] wait

// Replaces the record with this id, or adds it when there is none.
restocked: upsert into items values [
    { id: 2, name: "Chair", stock: 10, embedding: [0.0, 1.0] },
    { id: 3, name: "Desk",  stock: 1,  embedding: [0.7, 0.7] }
] wait

removed: delete from items wait where stock lt 2

howMany: count in items

left: scroll in items limit 10 output [name, stock]
"""

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    results = connection.prepare(PROGRAM).execute()

    print("records:", results["howMany"].value())
    for record in results["left"].rows():
        print(f"  {record.fields['name']}: {record.fields['stock']}")
