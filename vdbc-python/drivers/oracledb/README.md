# Oracle AI Database driver for vecDSL (Python)

Runs vecDSL programs on Oracle AI Database 26ai.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[oracledb]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `oracledb >=26.1.0,<27`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`container-registry.oracle.com/database/free:23.26.3.0`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. The first start takes several minutes. No Oracle client software is needed.

Set `VECDSL_ORACLEDB_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1") as connection:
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
| `vecdsl:oracledb:<host>:<port>/<service>` | an Oracle database; the user and the password do not go into the address |

## Options

```python
vdbc.connect("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `user` | the user; default the value of `VECDSL_ORACLEDB_USER`, else `VECDSL` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_ORACLEDB_PASSWORD` |
| `timeoutSeconds` | the limit of one call to the server; default 60 |

## Use a client you already have

`vdbc.wrap(client, "oracledb")` makes a connection from an `oracledb.Connection`. Closing the connection leaves your client open.

## Good to know

- The program works in the schema of its user. A logical database is a prefix of the table names (`catalog__books`).
- Each statement is committed. If you pass your own connection, it must not be inside a transaction.
- Importing the driver makes `python-oracledb` return large texts as strings in the whole process (`oracledb.defaults.fetch_lobs = False`).

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Oracle AI Database supports.
