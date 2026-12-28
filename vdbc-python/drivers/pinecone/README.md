# Pinecone driver for vecDSL (Python)

Runs vecDSL programs on Pinecone serverless.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[pinecone]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `pinecone >=10.3.0,<11`, which is installed with it.

## Start the engine

Pinecone is a managed service. Create a project and an API key at <https://app.pinecone.io>.

Set `VECDSL_PINECONE_API_KEY` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:pinecone:https://api.pinecone.io") as connection:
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
| `vecdsl:pinecone:https://api.pinecone.io` | your Pinecone project; the API key says which one |

## Options

```python
vdbc.connect("vecdsl:pinecone:https://api.pinecone.io", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `apiKeyEnv` | the environment variable that holds the API key; default `VECDSL_PINECONE_API_KEY` |
| `timeoutSeconds` | the limit of one request; default 30 |
| `indexHost` | one host for all indexes; only for test servers |

## Use a client you already have

`vdbc.wrap(client, "pinecone")` makes a connection from a `pinecone.Pinecone`. Closing the connection leaves your client open.

## Good to know

- Pinecone applies writes in the background. vecDSL waits after each write until searches can see it, so writes take longer than with Pinecone's own client. `VECDSL_PINECONE_WAIT_SECONDS` sets the limit (default 180).
- The record counts of `describe ... stats` can lag behind the last write.
- Totals and aggregations are not available in a search.
- A collection is a Pinecone index, and a project has a limit on their number that depends on your plan.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Pinecone supports.
