# Generated code

`vecdsl gen` writes a program as a complete project in Python, TypeScript and Java that uses the engine's official
client library, or its HTTP interface where there is no such library. The project does not need vecDSL to run, and the
code is yours.

In the commands below, `vecdsl` stands for `java -jar vecdsl-cli.jar` with the jar of the
[release](https://github.com/EvolVEC/vecDSL/releases). In a clone it is `bash vecdsl-cli/bin/vecdsl.sh` after
`bash ci/run_all.sh build-cli`.

The Eclipse editor writes the same projects when you save a program ([editors.md](editors.md#eclipse)).

## One program in three languages

The program [bookshop.vecDSL](../examples/programs/bookshop.vecDSL) runs in Python, TypeScript and Java. It uses DuckDB, which
runs inside the program, so you need no server and no Docker. Python 3.11, Node.js 22 and Java 21 with Maven 3.9 (or later)
are needed only for their own part. The commands are for bash, on Windows Git Bash, from the root of a clone.

1. Check the program and generate the three projects:

   ```bash
   vecdsl check examples/programs/bookshop.vecDSL
   vecdsl gen examples/programs/bookshop.vecDSL --target duckdb --lang all -o out
   ```

   `check` ends with `1 program, 0 errors, 0 warnings`; `gen` lists the files it wrote under `out/duckdb/`.
2. Python:

   ```bash
   cd out/duckdb/python
   python -m venv .venv
   source .venv/bin/activate          # Windows: source .venv/Scripts/activate
   pip install -r requirements.txt
   python bookshop.py
   ```

3. TypeScript, from the repository root:

   ```bash
   cd out/duckdb/typescript
   npm install && npm run build && npm start
   ```

4. Java, from the repository root:

   ```bash
   cd out/duckdb/java
   mvn -q compile exec:java
   ```

Each program creates the collection, stores the books, runs the search and prints one JSON object with the result
of each statement under its label. The database is the file `vecdsl.duckdb` in the folder of the program; delete it to start again. The first
TypeScript or Java run downloads the DuckDB extensions vss and fts (the `README.md` that `gen` writes next to the
projects says how to avoid that).

## What is generated

For each engine: `python/` with `requirements.txt`, `typescript/` with `package.json`, `java/` with `pom.xml`. A server
also gets a `docker-compose.yml`, which starts the pinned server image; the embedded engines (LanceDB, DuckDB) get a
`README.md` instead. The versions are those of `generator/<vendor>/<vendor>.properties` in
`org.ftn.vecDSL/src/org/ftn/vecDSL/`. A program without a `targets` clause can be generated for every engine:
`--target all`.

## Running it against a server

The `docker-compose.yml` starts the server on 127.0.0.1, and its header comment says how to start it, which ports it
opens, when it is ready and how its data is removed. Run `docker compose up -d` in the folder of the engine, then a
program:

- Python: `pip install -r requirements.txt`, then `python <program>.py`
- TypeScript: `npm install`, `npm run build`, `npm start`
- Java: `mvn -q compile exec:java`, or import the folder into Eclipse as a Maven project

Endpoints and credentials come from environment variables named `VECDSL_<VENDOR>_...` (for example
`VECDSL_QDRANT_URI`, `VECDSL_PGVECTOR_URL`, `VECDSL_ORACLEDB_DSN`); without them the programs use the local defaults
of the compose file. Passwords are never generated into the files: for Elasticsearch, OpenSearch, MongoDB, Oracle,
pgvector and Redis, set the password variables the compose file names (`VECDSL_<VENDOR>_PASSWORD`, for MongoDB also
`VECDSL_MONGODB_USER`, for Oracle also `ORACLE_PWD`) before `docker compose up`, which refuses to start without them, and
give the programs the same values.

| target | what a run needs |
|---|---|
| Milvus, Weaviate, Qdrant, Chroma, pgvector, Redis, MongoDB, Elasticsearch, OpenSearch, Vespa | Docker only; no account |
| Oracle AI Database | Docker; the free image is pulled without a login, uses up to 2 GB of RAM (give Docker at least 4 GB), and its first start creates the database in several minutes |
| Pinecone | real results need a Pinecone project and its API key (`VECDSL_PINECONE_API_KEY`); the generated compose file runs a mock of the Pinecone API instead, which checks request shapes but stores nothing (its header names the specification checkout it needs and the variables that point the programs at it) |
| LanceDB, DuckDB | no server and no Docker: the library runs inside the program; the generated `README.md` names the variables (`VECDSL_LANCEDB_URI`, `VECDSL_DUCKDB_PATH`) |

## Generated code or the driver?

Both run the same generated statements. The driver (VDBC) binds and checks parameters, gives one result type in the
three hosts and reports what was refused or composed. A generated project has no dependency on vecDSL, which is what you
want when the program is finished and only has to run. Two differences are in the
[known issues](releases/v2.0.0.md#known-issues): float parameters are rounded to 32 bits only by the driver, and a
TypeScript program without the driver prints large whole numbers as JavaScript reads them.
