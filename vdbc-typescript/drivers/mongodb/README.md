# MongoDB driver for vecDSL (TypeScript)

Runs vecDSL programs on MongoDB with Search and Vector Search.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-mongodb`. You need
Node.js 22.13 or later. The driver uses `mongodb ~7.9.0`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`mongodb/mongodb-atlas-local:9.0.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. You need this image or another MongoDB with its search process `mongot`; a plain MongoDB server has no vector search.

Set `VECDSL_MONGODB_USER` and `VECDSL_MONGODB_PASSWORD` before you connect. vecDSL reads them from the environment and never from the address or the program.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-mongodb";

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
const connection = await connect("vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true");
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
| `vecdsl:mongodb:mongodb://<host>:<port>/?<options>` | a MongoDB server; the options are MongoDB's own. The local image needs `directConnection=true` |

## Options

```js
await connect("vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true", { options: { timeoutSeconds: 10 } });
```

| option | meaning |
|---|---|
| `user` | the user; default the value of `VECDSL_MONGODB_USER` |
| `passwordEnv` | the environment variable that holds the password; default `VECDSL_MONGODB_PASSWORD` |
| `timeoutSeconds` | the limit for finding the server, connecting and one command; default 30 |

## Use a client you already have

`await wrap(client, "mongodb")` makes a connection from a `MongoClient`. Closing the connection leaves your client open.

## Good to know

- Addresses that start with `mongodb+srv://` (Atlas clusters) are not supported.
- The user must be defined in the database `admin`. For another one, open the client yourself and pass it to `wrap`.
- MongoDB updates its search indexes in the background. vecDSL waits after each write until a search can see it, at most 60 seconds per index.
- Keyword scores, and scores from a quantized index, can still change slightly for a while after a write.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what MongoDB supports.
