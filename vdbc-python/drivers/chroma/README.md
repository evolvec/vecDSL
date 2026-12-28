# Chroma driver for vecDSL (Python)

Runs vecDSL programs on Chroma over HTTP.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[chroma]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `chromadb-client >=1.5.9,<1.6`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`chromadb/chroma:1.5.9`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. Without Docker, run Chroma from an environment of its own:

```bash
pip install chromadb==1.5.9
chroma run --path chroma-data --port 8000
```

The open-source server needs no token. Set one only when a proxy in front of it asks for it.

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

with vdbc.connect("vecdsl:chroma:http://localhost:8000") as connection:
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
| `vecdsl:chroma:http://<host>:8000` | a Chroma server; `https://` works too |

## Options

```python
vdbc.connect("vecdsl:chroma:http://localhost:8000", options={"database": "catalog"})
```

| option | meaning |
|---|---|
| `tenant` | the tenant; default `default_tenant` |
| `database` | the database; default `default_database` |
| `tokenEnv` | the environment variable that holds a token; default `VECDSL_CHROMA_TOKEN` |
| `tokenHeader` | `Authorization` (default) or `X-Chroma-Token` |

## Use a client you already have

`vdbc.wrap(client, "chroma")` makes a connection from a `chromadb.HttpClient`. Closing the connection leaves your client open.

## Good to know

- The packages `chromadb-client` (which this driver installs) and `chromadb` cannot share one environment, because both provide the module `chromadb`.
- The tenant and the database must exist when you connect.
- `server` in `connection.capabilities().versions()` is the version of Chroma's HTTP interface (`1.0.0`), not of the release.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Chroma supports.
