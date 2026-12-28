# The drivers from the inside

A driver connects the core of a language to one engine. It opens the connection, runs the code that the generator wrote for a
program, and translates the engine's errors. It holds no knowledge of the language: what a statement does on an engine is in
`org.ftn.vecDSL/src/org/ftn/vecDSL/generator/<engine>/`. The comment at the top of each driver's source file lists every
place where it adds code. [vdbc/SPEC.md](../../vdbc/SPEC.md) specifies the interface, in section 9 for drivers.

## The shipped runtime

A generated program uses a small runtime library. Each driver ships an exact copy of it, and the core refuses a program whose
runtime differs. After a change of a generator, check or update the copies:

```bash
python vdbc-python/drivers/tools/sync_runtime.py             # add --write to update
node vdbc-typescript/drivers/tools/sync_runtime.mjs --check
python vdbc-java/drivers/tools/sync_runtime.py --check
```

The MongoDB and OpenSearch drivers also ship the module for result clauses, `generator/common/shapes`.

## Tests

The tests that check whole programs need the toolchain: set `VECDSL_CLI_JAR`. Without a server, the tests run against stand-ins.

```bash
python -m pytest vdbc-python/drivers/qdrant
(cd vdbc-typescript/drivers/qdrant && npm ci && npm test)
bash vdbc-java/drivers/check.sh qdrant
```

`VECDSL_TEST_<ENGINE>_URL` names a server and adds the tests that need one. The password variables are those of the driver.

| engine | example |
|---|---|
| Chroma | `VECDSL_TEST_CHROMA_URL=http://127.0.0.1:8000` |
| Elasticsearch | `VECDSL_TEST_ELASTICSEARCH_URL=http://127.0.0.1:9200` |
| Milvus | `VECDSL_TEST_MILVUS_URL=http://localhost:19530` |
| MongoDB | `VECDSL_TEST_MONGODB_URL="mongodb://127.0.0.1:27017/?directConnection=true"` |
| OpenSearch | `VECDSL_TEST_OPENSEARCH_URL=http://127.0.0.1:9201` |
| Oracle | `VECDSL_TEST_ORACLEDB_URL=127.0.0.1:1521/FREEPDB1` |
| pgvector | `VECDSL_TEST_PGVECTOR_URL=postgresql://postgres@127.0.0.1:5432/vecdsl` |
| Pinecone | `VECDSL_TEST_PINECONE_URL=https://api.pinecone.io`, or `VECDSL_TEST_PINECONE_MOCK=<control URL>,<data URL>` |
| Qdrant | `VECDSL_TEST_QDRANT_URL=http://localhost:6333` |
| Redis | `VECDSL_TEST_REDIS_URL=redis://127.0.0.1:6379` |
| Vespa | `VECDSL_TEST_VESPA_URL=http://127.0.0.1:8090` |
| Weaviate | `VECDSL_TEST_WEAVIATE_URL=http://127.0.0.1:8080` |

The compatibility kit then compares the results of the three languages with recorded ones:
[vdbc-tck/README.md](../../vdbc-tck/README.md).

## Timeouts and cancelling

| engine | `cancel()` | what happens at the timeout |
|---|---|---|
| DuckDB, Oracle, pgvector | stops the statement; Oracle and pgvector roll it back | the engine stops the statement |
| all others | refused with `VC007` | the caller gets `VT000`; the call ends in the background, and the connection waits for it |

A timeout therefore does not undo a write on most engines.

## When a write becomes visible

A statement sees the effect of every statement before it in the same program. MongoDB, Pinecone and Vespa apply writes in the
background; there the generated runtime waits until a search shows them. If the wait takes too long, the statement fails with
`VT000` and the detail `vecdsl.visibility`. The drivers add no waits of their own.

## The caches

The cores keep generated modules in a cache. Its key is the checksum of the program, the engine, the language and the build
of the toolchain, so a new build never uses old modules. With the Python of the Microsoft Store, the folder is redirected;
this prints the real one:

```bash
python -c "from vecdsl import _cache; print(_cache.default_dir())"
```

## The Java build

`check.sh` builds with `javac` alone. It reads the engines' libraries from `VECDSL_JAVA_JARS`, by default
`vdbc-java/drivers/target/jars`, and compares them with `<engine>/jars.sha256`. The CI jobs `java-drivers*` download them.
