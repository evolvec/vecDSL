# Vespa driver for vecDSL (TypeScript)

Runs vecDSL programs on Vespa over HTTP.

## Install

[docs/install.md](../../../docs/install.md#typescript) installs the packages; the name of this one is `@vecdsl/driver-vespa`. You need
Node.js 22.13 or later.

## Start the engine

`vecdsl gen` writes a `docker-compose.yml` with the tested version (`vespaengine/vespa:8.781.11`); [docs/generated-code.md](../../../docs/generated-code.md#running-it-against-a-server) shows how to use it. Vespa needs at least 4 GB of memory.

A local node needs no token.

## Example

```js
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-vespa";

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
const connection = await connect("vecdsl:vespa:http://127.0.0.1:8090");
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
| `vecdsl:vespa:http://<host>:<port>` | a Vespa node; the generated `docker-compose.yml` uses port 8090 |

## Options

```js
await connect("vecdsl:vespa:http://127.0.0.1:8090", { options: { timeoutSeconds: 10 } });
```

| option | meaning |
|---|---|
| `configUrl` | the address of the config server; default the same host with port 19071 |
| `tokenEnv` | the environment variable that holds a token; default `VECDSL_VESPA_TOKEN` |
| `timeoutSeconds` | the limit of one request; default 30 |
| `allowReplace` | `true` allows vecDSL to replace an application that it did not create; default `false` |

## Good to know

- **A program that creates or changes a collection replaces the whole application on the node.** Give vecDSL a node of its own. If the node runs an application that vecDSL did not create, the connection is refused unless you set `allowReplace`.
- The first change after a start takes a minute or more, because Vespa deploys the application.
- Client certificates (mutual TLS) are not supported.
- A logical database is a prefix of the document types.

## When something fails

[docs/errors.md](../../../docs/errors.md) explains every error code. The engine's own message is always part of the error.
The [Capability Matrix](https://evolvec.github.io/vecDSL/) shows what Vespa supports.
