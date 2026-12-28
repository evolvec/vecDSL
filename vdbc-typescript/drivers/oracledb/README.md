# Oracle AI Database driver for vecDSL (TypeScript)

Runs vecDSL programs on Oracle AI Database 26ai.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-oracledb`. You need
Node.js 22.13 or later. The driver uses `oracledb ~26.0.0`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`container-registry.oracle.com/database/free:23.26.3.0`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. The first start takes several minutes. No Oracle client software is needed.

Set `VECDSL_ORACLEDB_PASSWORD` before you connect. vecDSL reads it from the environment and never from the address or the program.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-oracledb";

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
const connection = await connect("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1");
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
| `vecdsl:oracledb:<host>:<port>/<service>` | an Oracle database; the user and the password do not go into the address |

## Options

```js
await connect("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", { options: { timeoutSeconds: 10 } });
```

| option | meaning |
|---|---|
| `user` | the user; default the value of `VECDSL_ORACLEDB_USER`, else `VECDSL` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_ORACLEDB_PASSWORD` |
| `timeoutSeconds` | the limit of one call to the server; default 60 |

## Use a client you already have

`await wrap(client, "oracledb")` makes a connection from an `oracledb.Connection`. Closing the connection leaves your client open.

## Good to know

- The program works in the schema of its user. A logical database is a prefix of the table names (`catalog__books`).
- Each statement is committed. If you pass your own connection, it must not be inside a transaction.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Oracle AI Database supports.
