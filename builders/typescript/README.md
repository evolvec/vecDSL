# vecDSL builder for TypeScript

Write a vecDSL program as typed TypeScript code (`@vecdsl/builder`). The compiler finds a misspelled option; in JavaScript
the same mistake throws `BuilderError`. You need Node.js 22.13 or later. The package has no dependencies.

The package is one of the files of the [release](https://github.com/EvolVEC/vecDSL/releases);
[docs/install.md](../../docs/install.md#typescript) shows how to install such a file.

## Example

```ts
import { create, eq, hybridSearch, insert, keywordLeg, output, payloadField, program, queryText, queryVector,
  records, ref, searchFieldRef, toIr, vectorCollection, vectorField, vectorLeg, where } from "@vecdsl/builder";

const docs = ref("docs"); // qualified names: docs.title === "docs.title"
const catalog = program("quickstart", { targets: ["duckdb"] })
  .statement("create", create({ ifNotExists: true, definition: vectorCollection({ name: "docs",
    primaryKey: docs.id!, fields: [payloadField({ name: "id", type: "int" }),
      payloadField({ name: "title", type: "varchar", fullText: true }),
      vectorField({ name: "embedding", type: "float_vector", dimension: 3, metric: "cosine" })] }) }))
  .statement("seed", insert({ collection: "docs", source: records("docs",
    { id: 1, title: "vector search", embedding: [0.9, 0.1, 0.0] }) }))
  .statement("find", hybridSearch({ collection: "docs", topK: 2, fusion: "rrf", output: output(docs.title!),
    legs: [vectorLeg({ input: queryVector([0.8, 0.2, 0.0]), vectorField: docs.embedding! }),
      keywordLeg({ input: queryText("vector"), searchFields: [searchFieldRef({ field: docs.title! })] })] }))
  .build();

console.log(JSON.stringify(toIr(catalog)));
```

`toIr(catalog)` is the program as an object, and `connection.prepareIr` takes it instead of a text. The folder
[examples](examples) has a quick start and larger programs.

## Turn a text into builder code

```bash
java -jar vecdsl-cli.jar ir program.vecDSL | npx vecdsl-ir2builder -
```
