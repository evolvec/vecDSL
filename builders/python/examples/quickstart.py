"""The README quick start: a collection, an insert and a filtered hybrid search, prepared and run on DuckDB."""

from __future__ import annotations

from vecdsl_builder import (Create, HybridSearch, Insert, KeywordLeg, PayloadField, SearchFieldRef, VectorCollection,
                            VectorField, VectorLeg, eq, output, program, query_text, query_vector, records, ref,
                            where)

docs = ref("docs")
catalog = (
    program("quickstart", targets=["duckdb"])
    .statement("create", Create(if_not_exists=True, definition=VectorCollection(
        name="docs", primary_key=docs.id, fields=[
            PayloadField(name="id", type="int"),
            PayloadField(name="title", type="varchar", full_text=True),
            PayloadField(name="lang", type="varchar"),
            VectorField(name="embedding", type="float_vector", dimension=3, metric="cosine")])))
    .statement("seed", Insert(collection="docs", wait_for_persistence=True, source=records(
        "docs",
        {"id": 1, "title": "vector search", "lang": "en", "embedding": [0.9, 0.1, 0.0]},
        {"id": 2, "title": "keyword search", "lang": "de", "embedding": [0.1, 0.9, 0.0]})))
    .statement("find", HybridSearch(collection="docs", top_k=2, fusion="rrf", output=output(docs.title),
                                    filter=where(eq(docs.lang, "en")), legs=[
        VectorLeg(input=query_vector([0.8, 0.2, 0.0]), vector_field=docs.embedding),
        KeywordLeg(input=query_text("vector"), search_fields=[SearchFieldRef(field=docs.title)])]))
    .build()
)

if __name__ == "__main__":
    from vecdsl import vdbc

    with vdbc.connect("vecdsl:duckdb::memory:") as connection:
        statement = connection.prepare_ir(catalog.to_ir())
        for hit in statement.execute()["find"].rows():
            print(hit.key, hit.fields)
