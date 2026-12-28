# Milvus driver for vecDSL (Python)

Runs vecDSL programs on a Milvus server or Milvus Lite.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[milvus]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `pymilvus >=3.0.2,<3.1`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`milvusdb/milvus:v3.0.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. To try it without a server, install `vecdsl-driver-milvus[lite]` and use the address `vecdsl:milvus:lite:./books.db`.

A server without authentication needs no token.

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

with vdbc.connect("vecdsl:milvus:http://localhost:19530") as connection:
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
| `vecdsl:milvus:http://<host>:19530` | a Milvus server; `https://` works too |
| `vecdsl:milvus:lite:<file>.db` | Milvus Lite in a local file |

## Options

```python
vdbc.connect("vecdsl:milvus:http://localhost:19530", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `tokenEnv` | the environment variable that holds the token (`user:password` or an API key); default `VECDSL_MILVUS_TOKEN` |
| `database` | the database; default `default` |
| `timeoutSeconds` | the limit of one call |

## Use a client you already have

`vdbc.wrap(client, "milvus")` makes a connection from a `pymilvus.MilvusClient`. Closing the connection leaves your client open.

## Good to know

- Milvus Lite is a separate implementation with fewer features. It has no snapshots, no analyzers, no server-side bulk import and cannot drop a field, and its keyword scores are negative. Use it to try things out, and a server for everything else.
- Milvus checks roles and users only when authorization is switched on in its configuration.
- A collection that reads from object storage (`derived-from`) takes its credentials from `VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID` and `VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE`; `VECDSL_MILVUS_EXTFS_ANONYMOUS=true` is for a public bucket, `VECDSL_MILVUS_EXTFS_USE_IAM=true` for the server's cloud identity, and `VECDSL_MILVUS_EXTFS_REGION` names the region of an `s3://` source.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Milvus supports.
