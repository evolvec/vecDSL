# DuckDB driver for vecDSL (TypeScript)

Runs vecDSL programs on DuckDB with its vector and full-text extensions, inside your program.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-duckdb`. You need
Node.js 22.13 or later. The driver uses `@duckdb/node-api 2.0.0-r.1`.

## Start the engine

Nothing to start: DuckDB runs inside your program.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-duckdb";

const program = `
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
`;

registerDriver(driver);
const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(program);
statement.bind("q", [1.0, 0.0, 0.0]);
const results = await statement.execute();
for await (const hit of (await results.get("nearest")).rows) {
  console.log(hit.score.toFixed(3), hit.fields.title);
}
await connection.close();
```

```
0.994 Vector search in practice
0.647 Graph databases
```

More examples: [examples](../../../examples/README.md)

## Address

| address | what it opens |
|---|---|
| `vecdsl:duckdb::memory:` | a database in memory, gone when the connection closes |
| `vecdsl:duckdb:<file>` | a database file, created on first use |

## Options

```js
await connect("vecdsl:duckdb:books.duckdb", { options: { readOnly: true } });
```

| option | meaning |
|---|---|
| `readOnly` | `true` opens the file for reading only |
| `extensionDirectory` | a folder that holds the extensions vss and fts |
| `extensionDirectoryEnv` | the environment variable that names this folder; default `VECDSL_DUCKDB_EXTENSIONS` |

## Use a client you already have

`await wrap(client, "duckdb")` makes a connection from a `DuckDBConnection`. Closing the connection leaves your client open.

## Good to know

- On first use DuckDB downloads the extensions vss and fts from extensions.duckdb.org. [docs/install.md](../../../docs/install.md#typescript) shows how to provide them without that download.
- Only one process at a time can open a database file for writing.
- If you pass your own connection, it must not be inside a transaction. The driver loads the two extensions and switches on two settings for the vector index.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what DuckDB supports.
