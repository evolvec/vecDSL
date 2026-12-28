# OpenSearch driver for vecDSL (Python)

Runs vecDSL programs on OpenSearch over HTTP.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[opensearch]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `opensearch-py >=3.2.0,<3.3`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`opensearchproject/opensearch:3.9.0`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. It uses port 9201, so it can run next to Elasticsearch.

Set `VECDSL_OPENSEARCH_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:opensearch:http://127.0.0.1:9201") as connection:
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
| `vecdsl:opensearch:http://<host>:<port>` | an OpenSearch server; `https://` works too |

## Options

```python
vdbc.connect("vecdsl:opensearch:http://127.0.0.1:9201", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `user` | the user; default the value of `VECDSL_OPENSEARCH_USER`, else `admin` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_OPENSEARCH_PASSWORD` |
| `timeoutSeconds` | the limit of one request; default 30 |

## Use a client you already have

`vdbc.wrap(client, "opensearch")` makes a connection from an `opensearchpy.OpenSearch`. Closing the connection leaves your client open.

## Good to know

- OpenSearch refuses weak passwords on its first start: use at least 8 characters with an upper-case letter, a lower-case letter, a digit and a special character.
- A logical database is a prefix of the index names, for example `catalog.notes`.
- If you uninstall the MongoDB driver, reinstall this one: `pip install --force-reinstall --no-deps vecdsl-driver-opensearch`. The two share a file.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what OpenSearch supports.
