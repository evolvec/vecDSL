# Weaviate driver for vecDSL (TypeScript)

Runs vecDSL programs on Weaviate over HTTP and gRPC.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-weaviate`. You need
Node.js 22.13 or later. The driver uses `@weaviate/node ~3.15.3`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`cr.weaviate.io/semitechnologies/weaviate:1.40.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it.

A server with anonymous access needs no key.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-weaviate";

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
const connection = await connect("vecdsl:weaviate:http://localhost:8080");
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
| `vecdsl:weaviate:http://<host>:8080` | a Weaviate server; `https://` works too |

## Options

```js
await connect("vecdsl:weaviate:http://localhost:8080", { options: { grpcPort: 50052 } });
```

| option | meaning |
|---|---|
| `grpcPort` | the gRPC port on the same host; default 50051 |
| `apiKeyEnv` | the environment variable that holds the API key; default `VECDSL_WEAVIATE_API_KEY` |
| `timeoutSeconds` | the limit of one request |

## Use a client you already have

`await wrap(client, "weaviate")` makes a connection from a `WeaviateClient`. Closing the connection leaves your client open.

## Good to know

- Both ports must be reachable: 8080 for HTTP and 50051 for gRPC.
- Weaviate has tenants per collection and no databases above them, so `list databases` is refused.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Weaviate supports.
