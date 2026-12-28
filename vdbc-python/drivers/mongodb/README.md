# MongoDB driver for vecDSL (Python)

Runs vecDSL programs on MongoDB with Search and Vector Search.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[mongodb]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `pymongo >=4.20.0,<4.21`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`mongodb/mongodb-atlas-local:9.0.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. You need this image or another MongoDB with its search process `mongot`; a plain MongoDB server has no vector search.

Set `VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD` before you connect. vecDSL reads them from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true") as connection:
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
| `vecdsl:mongodb:mongodb://<host>:<port>/?<options>` | a MongoDB server; the options are MongoDB's own. The local image needs `directConnection=true` |

## Options

```python
vdbc.connect("vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `user` | the user; default the value of `VECDSL_MONGODB_USER` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_MONGODB_PASSWORD` |
| `timeoutSeconds` | the limit for finding the server, connecting and one command; default 30 |

## Use a client you already have

`vdbc.wrap(client, "mongodb")` makes a connection from a `pymongo.MongoClient`. Closing the connection leaves your client open.

## Good to know

- Addresses that start with `mongodb+srv://` (Atlas clusters) are not supported.
- The user must be defined in the database `admin`. For another one, open the client yourself and pass it to `wrap`.
- MongoDB updates its search indexes in the background. vecDSL waits after each write until a search can see it, at most 60 seconds per index.
- Keyword scores, and scores from a quantized index, can still change slightly for a while after a write.
- Counting a collection that does not exist returns 0.
- If you uninstall the OpenSearch driver, reinstall this one: `pip install --force-reinstall --no-deps vecdsl-driver-mongodb`. The two share a file.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what MongoDB supports.
