# LanceDB driver for vecDSL (Python)

Runs vecDSL programs on LanceDB, inside your program.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[lancedb]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `lancedb >=0.41.0,<0.42`, which is installed with it.

## Start the engine

Nothing to start: LanceDB runs inside your program and stores its data in a folder.

## Example

```python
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

with vdbc.connect("vecdsl:lancedb:./lancedb-data") as connection:
    statement = connection.prepare(PROGRAM)
    statement.bind("q", [1.0, 0.0, 0.0])
    for hit in statement.execute()["nearest"].rows():
        print(f"{hit.score:.3f}  {hit.fields['title']}")
```

```
0.994  Vector search in practice
0.647  Graph databases
```

The program creates the collection `books`. To run it again, add the line `drop books if-exists` before `create`.

More examples: [examples](../../../examples/README.md)

## Address

| address | what it opens |
|---|---|
| `vecdsl:lancedb:<folder>` | a database folder, created on first use |
| `vecdsl:lancedb:s3://<bucket>/<path>` | object storage; LanceDB reads the credentials from its usual environment variables |

## Options

```python
vdbc.connect("vecdsl:lancedb:./lancedb-data", options={"readConsistencySeconds": 5})
```

| option | meaning |
|---|---|
| `readConsistencySeconds` | how old a read may be, in seconds; default 0, which always reads the latest data |

## Use a client you already have

`vdbc.wrap(client, "lancedb")` makes a connection from a `lancedb.DBConnection`. Closing the connection leaves your client open.

## Good to know

- LanceDB cannot enforce limits on a field (`field-limit`). A program that declares one is refused.
- A logical database is a folder inside the database folder.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what LanceDB supports.
