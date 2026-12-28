# @vecdsl/driver for TypeScript and JavaScript

Runs vecDSL programs from Node.js. A program is prepared, which checks it for the engine, then you bind values and execute
it. This interface is called VDBC and works the same way in Python and Java.

## Install

[docs/install.md](../../docs/install.md#typescript) has the commands. You need Node.js 22.13 or later. The packages are ES
modules and carry their types. `@vecdsl/toolchain` checks programs and brings its own Java. Without it, install Java 21 and
set `VECDSL_CLI_JAR` to `vecdsl-cli.jar` from the release.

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
    { id: 2, title: "Graph databases", embedding: [0.6, 0.7, 0.1] }
] wait

nearest: vector-search in books top 2 query vector $q using embedding output [title]
`;

registerDriver(driver);                               // once per process and engine
const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(program);
statement.bind("q", [1.0, 0.0, 0.0]);
const results = await statement.execute();
for await (const hit of (await results.get("nearest")).rows) {
  console.log(hit.key, hit.score, hit.fields);
}
await connection.close();
```

If you want to write programs inside TypeScript with `${value}` as a safe parameter, see [@vecdsl/tag](../tag/README.md).

## What you need most often

| task | call |
|---|---|
| connect | `await connect("vecdsl:<engine>:<address>", { options: {...} })` |
| use a client you already have | `await wrap(client, "<engine>")` |
| set a value | `statement.bind("name", value)` |
| run everything | `await statement.execute()` |
| run one statement | `await statement.execute("label")` |
| what an engine supports | `capabilities("<engine>")` |

A higher score is always better, whatever the engine. Scores are rounded to six decimals. Every error has a code:
[docs/errors.md](../../docs/errors.md).

## Settings

| environment variable | meaning |
|---|---|
| `VECDSL_CLI_JAR` | the file `vecdsl-cli.jar`, when `@vecdsl/toolchain` is not installed |
| `VECDSL_TOOLCHAIN` | the folder of an unpacked toolchain package, when it is not in `node_modules` |
| `VECDSL_TOOLCHAIN_LOG` | a file for the log of the toolchain |
| `VECDSL_EVENTS` | a file that receives one line of JSON per event, for monitoring: durations, results, error codes. It never holds values, records, passwords or addresses |

Generated code is kept in a cache: `%LOCALAPPDATA%\vecdsl\Cache` on Windows, `~/Library/Caches/vecdsl` on macOS and
`~/.cache/vecdsl` on Linux. You can delete it at any time.

Each engine has its own package, `@vecdsl/driver-<engine>`, described in [the drivers' folders](../drivers). To work on this
package, see [docs/internals/drivers.md](../../docs/internals/drivers.md).
