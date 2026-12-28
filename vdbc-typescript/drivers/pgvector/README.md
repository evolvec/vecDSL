# PostgreSQL with pgvector driver for vecDSL (TypeScript)

Runs vecDSL programs on PostgreSQL with the pgvector extension.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-pgvector`. You need
Node.js 22.13 or later. The driver uses `pg ~8.23.1`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`pgvector/pgvector:0.8.7-pg18-trixie`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. On your own server, pgvector 0.8 or later must be installed.

Set `VECDSL_PGVECTOR_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-pgvector";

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
const connection = await connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl");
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

The program creates the collection `books`. To run it again, add the line `drop books if-exists` before `create`.

More examples: [examples](../../../examples/README.md)

## Address

| address | what it opens |
|---|---|
| `vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>` | a PostgreSQL database; connection options such as `?sslmode=require` can follow |

## Options

```js
await connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:5432/vecdsl", { options: { passwordEnv: "MY_DB_PASSWORD" } });
```

| option | meaning |
|---|---|
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_PGVECTOR_PASSWORD` |

## Use a client you already have

`await wrap(client, "pgvector")` makes a connection from a `pg.Client`. Closing the connection leaves your client open.

## Good to know

- The driver runs `CREATE EXTENSION IF NOT EXISTS vector`. If your user may not do that, ask an administrator to run it once.
- Each statement runs in a transaction of its own. If you pass your own connection, it must not be inside a transaction.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what PostgreSQL with pgvector supports.
