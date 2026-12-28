# vecDSL builder for Python

Write a vecDSL program as typed Python code. A type checker finds a misspelled option before the program runs; without one,
the same mistake raises `BuilderError`. You need Python 3.11 or later.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html vecdsl-builder "vecdsl[duckdb]" vecdsl-toolchain
```

## Example

```python
from vecdsl import vdbc
from vecdsl_builder import (Create, HybridSearch, Insert, KeywordLeg, PayloadField, SearchFieldRef, VectorCollection,
                            VectorField, VectorLeg, eq, output, program, query_text, query_vector, records, ref, where)

d = ref("docs")  # qualified names: d.title == "docs.title"
catalog = (program("quickstart", targets=["duckdb"])
    .statement("create", Create(if_not_exists=True, definition=VectorCollection(name="docs", primary_key=d.id, fields=[
        PayloadField(name="id", type="int"), PayloadField(name="title", type="varchar", full_text=True),
        PayloadField(name="lang", type="varchar"), VectorField(name="embedding", type="float_vector", dimension=3)])))
    .statement("seed", Insert(collection="docs", wait_for_persistence=True, source=records("docs",
        {"id": 1, "title": "vector search", "lang": "en", "embedding": [0.9, 0.1, 0.0]})))
    .statement("find", HybridSearch(collection="docs", top_k=2, fusion="rrf", output=output(d.title),
        filter=where(eq(d.lang, "en")), legs=[VectorLeg(input=query_vector([0.8, 0.2, 0.0]), vector_field=d.embedding),
                                              KeywordLeg(input=query_text("vector"), search_fields=[SearchFieldRef(field=d.title)])]))
    .build())

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    print([hit.fields for hit in connection.prepare_ir(catalog.to_ir()).execute()["find"].rows()])
```

`catalog.to_ir()` is the program as a Python dictionary, and `connection.prepare_ir` takes it instead of a text. The complete
file is [examples/quickstart.py](examples/quickstart.py), and [examples/samples](examples/samples) has larger programs.

`vecdsl_builder.prepare(catalog, "duckdb")` checks the program without a connection.

## Turn a text into builder code

```bash
java -jar vecdsl-cli.jar ir program.vecDSL -o program.json
vecdsl-ir2builder program.json -o program.py
```
