# vecdsl for Python

Runs vecDSL programs from Python. A program is prepared, which checks it for the engine, then you bind values and execute
it. This interface is called VDBC and works the same way in TypeScript and Java.

## Install

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[duckdb]" vecdsl-toolchain
```

You need Python 3.11 or later. `duckdb` is the engine; [the README](../../README.md#engines) lists all fourteen names. The
package `vecdsl-toolchain` checks programs and brings its own Java. Without it, install Java 21 and set `VECDSL_CLI_JAR` to
`vecdsl-cli.jar` from the release.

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
    { id: 2, title: "Graph databases", embedding: [0.6, 0.7, 0.1] }
] wait

nearest: vector-search in books top 1 query vector $q using embedding output [title]
"""

with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(PROGRAM)
    statement.bind("q", [1.0, 0.0, 0.0])
    for hit in statement.execute()["nearest"].rows():
        print(hit.key, hit.score, hit.fields)       # 1 0.993884 {'title': 'Vector search in practice'}
```

More: [examples](../../examples/README.md)

## What you need most often

| task | call |
|---|---|
| connect | `vdbc.connect("vecdsl:<engine>:<address>", options={...})` |
| use a client you already have | `vdbc.wrap(client, "<engine>")` |
| check a program without an engine | `vdbc.prepare(program, "<engine>").report()` |
| set a value | `statement.bind("name", value)`, or `statement.bind_all({...})` |
| run everything | `statement.execute()` |
| run one statement | `statement.execute("label")` |
| read the rows of a search | `result["label"].rows()`; each row has `key`, `score` and `fields` |
| read a count | `result["label"].value()` |
| keys that the engine generated | `result["label"].generated_keys()` |
| limit the time | `statement.set_timeout(milliseconds)` |
| see how the engine does each part | `statement.report()` |
| run with `asyncio` | the same calls in `vecdsl.aio` |

A higher score is always better, whatever the engine. Scores are rounded to six decimals.

If a statement fails, the ones after it do not run, and what was written before it stays. Every error has a code:
[docs/errors.md](../../docs/errors.md).

## Settings

| environment variable | meaning |
|---|---|
| `VECDSL_CLI_JAR` | the file `vecdsl-cli.jar`, when `vecdsl-toolchain` is not installed |
| `VECDSL_TOOLCHAIN_LOG` | a file for the log of the toolchain |
| `VECDSL_EVENTS` | a file that receives one line of JSON per event, for monitoring: durations, results, error codes. It never holds values, records, passwords or addresses |

Generated code is kept in a cache, so a program that has not changed starts faster. The cache is in
`%LOCALAPPDATA%\vecdsl\Cache` on Windows, `~/Library/Caches/vecdsl` on macOS and `~/.cache/vecdsl` on Linux. You can
delete it at any time.

## The drivers

[Chroma](../drivers/chroma/README.md), [DuckDB](../drivers/duckdb/README.md), [Elasticsearch](../drivers/elasticsearch/README.md), [LanceDB](../drivers/lancedb/README.md), [Milvus](../drivers/milvus/README.md), [MongoDB](../drivers/mongodb/README.md), [OpenSearch](../drivers/opensearch/README.md), [Oracle](../drivers/oracledb/README.md), [pgvector](../drivers/pgvector/README.md), [Pinecone](../drivers/pinecone/README.md), [Qdrant](../drivers/qdrant/README.md), [Redis](../drivers/redis/README.md), [Vespa](../drivers/vespa/README.md), [Weaviate](../drivers/weaviate/README.md)

To work on this package, see [docs/internals/drivers.md](../../docs/internals/drivers.md).
