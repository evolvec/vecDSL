# Weaviate driver for vecDSL (Python)

Runs vecDSL programs on Weaviate over HTTP and gRPC.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[weaviate]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `weaviate-client >=4.24.1,<4.25`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`cr.weaviate.io/semitechnologies/weaviate:1.40.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it.

A server with anonymous access needs no key.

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

with vdbc.connect("vecdsl:weaviate:http://localhost:8080") as connection:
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
| `vecdsl:weaviate:http://<host>:8080` | a Weaviate server; `https://` works too |

## Options

```python
vdbc.connect("vecdsl:weaviate:http://localhost:8080", options={"grpcPort": 50052})
```

| option | meaning |
|---|---|
| `grpcPort` | the gRPC port on the same host; default 50051 |
| `apiKeyEnv` | the environment variable that holds the API key; default `VECDSL_WEAVIATE_API_KEY` |
| `timeoutSeconds` | the limit of one request |

## Use a client you already have

`vdbc.wrap(client, "weaviate")` makes a connection from a `weaviate.WeaviateClient`. Closing the connection leaves your client open.

## Good to know

- Both ports must be reachable: 8080 for HTTP and 50051 for gRPC.
- Weaviate has tenants per collection and no databases above them, so `list databases` is refused.
- Weaviate's embedded mode is not supported; start a server.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Weaviate supports.
