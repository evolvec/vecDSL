# Qdrant driver for vecDSL (TypeScript)

Runs vecDSL programs on a Qdrant server.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-qdrant`. You need
Node.js 22.13 or later. The driver uses `@qdrant/js-client-rest ~1.20.0`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`qdrant/qdrant:v1.20.0`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it.

A server without an API key needs none. The generated `docker-compose.yml` sets one, which its first lines name.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-qdrant";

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
const connection = await connect("vecdsl:qdrant:http://localhost:6333");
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
| `vecdsl:qdrant:http://<host>:6333` | a Qdrant server; `https://` works too |

## Options

```js
await connect("vecdsl:qdrant:http://localhost:6333", { options: { timeoutSeconds: 10 } });
```

| option | meaning |
|---|---|
| `apiKeyEnv` | the environment variable that holds the API key; default `VECDSL_QDRANT_API_KEY` |
| `timeoutSeconds` | the limit of one request |

## Use a client you already have

`await wrap(client, "qdrant")` makes a connection from a `QdrantClient`. Closing the connection leaves your client open.

## Good to know

- Local mode works in Python only.
- Qdrant has no roles. To limit what a connection may do, put a JSON Web Token into the variable of the API key; Qdrant's [security guide](https://qdrant.tech/documentation/guides/security/) explains how to make one.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Qdrant supports.
