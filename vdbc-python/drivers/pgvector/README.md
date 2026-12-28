# PostgreSQL with pgvector driver for vecDSL (Python)

Runs vecDSL programs on PostgreSQL with the pgvector extension.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[pgvector]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `psycopg[binary] >=3.3.8,<3.4`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`pgvector/pgvector:0.8.7-pg18-trixie`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. On your own server, pgvector 0.8 or later must be installed.

Set `VECDSL_PGVECTOR_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl") as connection:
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
| `vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>` | a PostgreSQL database; connection options such as `?sslmode=require` can follow |

## Options

```python
vdbc.connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl", options={"passwordEnv": "MY_DB_PASSWORD"})
```

| option | meaning |
|---|---|
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_PGVECTOR_PASSWORD` |

## Use a client you already have

`vdbc.wrap(client, "pgvector")` makes a connection from a `psycopg.Connection`. Closing the connection leaves your client open.

## Good to know

- The driver runs `CREATE EXTENSION IF NOT EXISTS vector`. If your user may not do that, ask an administrator to run it once.
- Each statement runs in a transaction of its own. If you pass your own connection, it must not be inside a transaction.
- A connection that you pass is switched to autocommit.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what PostgreSQL with pgvector supports.
