# Chroma driver for vecDSL (TypeScript)

Runs vecDSL programs on Chroma over HTTP.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-chroma`. You need
Node.js 22.13 or later. The driver uses `chromadb ~3.5.0`.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`chromadb/chroma:1.5.9`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. Without Docker, run Chroma from an environment of its own:

```bash
pip install chromadb==1.5.9
chroma run --path chroma-data --port 8000
```

The open-source server needs no token. Set one only when a proxy in front of it asks for it.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-chroma";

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
const connection = await connect("vecdsl:chroma:http://localhost:8000");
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
| `vecdsl:chroma:http://<host>:8000` | a Chroma server; `https://` works too |

## Options

```js
await connect("vecdsl:chroma:http://localhost:8000", { options: { database: "catalog" } });
```

| option | meaning |
|---|---|
| `tenant` | the tenant; default `default_tenant` |
| `database` | the database; default `default_database` |
| `tokenEnv` | the environment variable that holds a token; default `VECDSL_CHROMA_TOKEN` |
| `tokenHeader` | `Authorization` (default) or `X-Chroma-Token` |

## Use a client you already have

`await wrap(client, "chroma")` makes a connection from a `ChromaClient`. Closing the connection leaves your client open.

## Good to know

- The tenant and the database must exist when you connect.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Chroma supports.
