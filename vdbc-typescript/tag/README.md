# @vecdsl/tag

Write vecDSL programs inside TypeScript and JavaScript. Every `${value}` becomes a parameter, never a part of the text, so a
value cannot change the program.

```ts
import { connect } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-duckdb";
import { vecdsl } from "@vecdsl/tag";

const connection = await connect("vecdsl:duckdb::memory:", { driver });
const program = vecdsl`script catalog
targets [ duckdb ]
createProducts: create collection products {
    primary id
    field id type int
    field price type float
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector ${embedding} using embedding
    output [price] where price lte ${maxPrice}
`;
const statement = await program.prepare(connection);   // connection.prepare(program.text), then the bindings
const result = await statement.execute();
```

[docs/install.md](../../docs/install.md#typescript) shows how to install the files of the release. The package works with
`@vecdsl/driver` and any engine.

## Rules

- `${value}` may stand where the language expects a value: after `query vector`, after `lte`, in `ids [...]`, in a record.
- It may not stand for a name, a keyword or a number such as `top 3`. That throws a `TagError` with the line and column.
- The type follows from the value: a `number` is a float, a `bigint` an int, a `string` a text, a `number[]` a vector. To
  choose it yourself, write for example `${vecdsl.int(3)}`.

| call | does |
|---|---|
| `program.prepare(connection)` | checks the program and binds the values |
| `program.execute(connection)` | does everything in one step |
| `program.text`, `program.bindings` | the text with its parameters, and their values |

The [VS Code extension](../../vscode-vecdsl/README.md) and [vecdsl-lint](../../vecdsl-lint/README.md) understand the tag.
