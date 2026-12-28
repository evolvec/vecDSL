# Redis driver for vecDSL (Python)

Runs vecDSL programs on Redis Open Source 8 with its Query Engine.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[redis]" vecdsl-toolchain
```

You need Python 3.11 or later. The driver uses `redis >=8.1.0,<8.2`, which is installed with it.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`redis:8.10.3-trixie`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. The Query Engine and JSON are part of Redis Open Source 8.

Set `VECDSL_REDIS_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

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

with vdbc.connect("vecdsl:redis:redis://127.0.0.1:6379") as connection:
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
| `vecdsl:redis:redis://<host>:6379` | a Redis server |
| `vecdsl:redis:rediss://<host>:<port>` | the same over TLS |

## Options

```python
vdbc.connect("vecdsl:redis:redis://127.0.0.1:6379", options={"timeoutSeconds": 10})
```

| option | meaning |
|---|---|
| `username` | the user; default the value of `VECDSL_REDIS_USER`, else Redis's default user |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_REDIS_PASSWORD` |
| `timeoutSeconds` | how long to wait for a reply; default 30 |

## Use a client you already have

`vdbc.wrap(client, "redis")` makes a connection from a `redis.Redis`. Closing the connection leaves your client open.

## Good to know

- Only database 0 works, because the Query Engine indexes no other. A logical database is a prefix of the keys.
- If you pass your own client, the driver opens a second connection with the same settings and leaves yours unchanged.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Redis supports.
