# Qdrant driver for vecDSL (Python)

Runs vecDSL programs on a Qdrant server or Qdrant's local mode.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[qdrant]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `qdrant-client >=1.20.0,<1.21`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`qdrant/qdrant:v1.20.0`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. To try it without a server, use the address `vecdsl:qdrant::memory:`.

A server without an API key needs none. The generated `docker-compose.yml` sets one, which its first lines name.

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

with vdbc.connect("vecdsl:qdrant:http://localhost:6333") as connection:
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
| `vecdsl:qdrant:http://<host>:6333` | a Qdrant server; `https://` works too |
| `vecdsl:qdrant::memory:` | local mode in memory, gone when the connection closes |
| `vecdsl:qdrant:local:<folder>` | local mode, stored in a folder |

## Options

```python
vdbc.connect("vecdsl:qdrant:http://localhost:6333", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `apiKeyEnv` | the environment variable that holds the API key; default `VECDSL_QDRANT_API_KEY` |
| `timeoutSeconds` | the limit of one request |

## Use a client you already have

`vdbc.wrap(client, "qdrant")` makes a connection from a `qdrant_client.QdrantClient`. Closing the connection leaves your client open.

## Good to know

- Local mode is meant for trying things out. It ignores indexes on ordinary fields and has no partitions and no snapshots.
- Qdrant has no roles. To limit what a connection may do, put a JSON Web Token into the variable of the API key; Qdrant's [security guide](https://qdrant.tech/documentation/guides/security/) explains how to make one.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Qdrant supports.
