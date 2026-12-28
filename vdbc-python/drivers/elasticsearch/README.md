# Elasticsearch driver for vecDSL (Python)

Runs vecDSL programs on Elasticsearch over HTTP.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[elasticsearch]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `elasticsearch >=9.5.1,<9.6`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`docker.elastic.co/elasticsearch/elasticsearch:9.5.6`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it.

Set `VECDSL_ELASTICSEARCH_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:elasticsearch:http://127.0.0.1:9200") as connection:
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
| `vecdsl:elasticsearch:http://<host>:9200` | an Elasticsearch server; `https://` works too |

## Options

```python
vdbc.connect("vecdsl:elasticsearch:http://127.0.0.1:9200", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `user` | the user; default `elastic` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_ELASTICSEARCH_PASSWORD` |
| `apiKeyEnv` | the environment variable that holds an API key; default `VECDSL_ELASTICSEARCH_API_KEY`. When it is set, it is used instead of user and password |
| `timeoutSeconds` | the limit of one request; default 30 |

## Use a client you already have

`vdbc.wrap(client, "elasticsearch")` makes a connection from an `elasticsearch.Elasticsearch`. Closing the connection leaves your client open.

## Good to know

- Elasticsearch has no databases above its indices, so `list databases` returns the indices.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Elasticsearch supports.
