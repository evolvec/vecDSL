# Milvus driver for vecDSL (TypeScript)

Runs vecDSL programs on a Milvus server.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-milvus`. You need
Node.js 22.13 or later. The driver uses `@zilliz/milvus2-sdk-node ~3.0.6`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`milvusdb/milvus:v3.0.4`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it.

A server without authentication needs no token.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-milvus";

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
const connection = await connect("vecdsl:milvus:http://localhost:19530");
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
| `vecdsl:milvus:http://<host>:19530` | a Milvus server; `https://` works too |

## Options

```js
await connect("vecdsl:milvus:http://localhost:19530", { options: { timeoutSeconds: 10 } });
```

| option | meaning |
|---|---|
| `tokenEnv` | the environment variable that holds the token (`user:password` or an API key); default `VECDSL_MILVUS_TOKEN` |
| `database` | the database; default `default` |
| `timeoutSeconds` | the limit of one call |

## Use a client you already have

`await wrap(client, "milvus")` makes a connection from a `MilvusClient`. Closing the connection leaves your client open.

## Good to know

- Milvus Lite works in Python only.
- Primary keys beyond 9007199254740991 are returned as text, because a JavaScript number would round them.
- Milvus checks roles and users only when authorization is switched on in its configuration.
- A collection that reads from object storage (`derived-from`) takes its credentials from `VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID` and `VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE`; `VECDSL_MILVUS_EXTFS_ANONYMOUS=true` is for a public bucket, `VECDSL_MILVUS_EXTFS_USE_IAM=true` for the server's cloud identity, and `VECDSL_MILVUS_EXTFS_REGION` names the region of an `s3://` source.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Milvus supports.
