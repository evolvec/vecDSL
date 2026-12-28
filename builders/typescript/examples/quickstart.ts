// The README quick start in TypeScript: a collection, an insert and a filtered hybrid search (hand-written, short
// forms). `toIr(program)` is the IR document; prepare it with the VDBC core or `vecdsl serve`.
import {
  create, eq, hybridSearch, insert, keywordLeg, output, payloadField, program as begin, queryText, queryVector,
  records, ref, searchFieldRef, vectorCollection, vectorField, vectorLeg, where, type Script,
} from "@vecdsl/builder";

const docs = ref("docs");

export const program: Script = begin("quickstart", { targets: ["duckdb"] })
  .statement("create", create({ ifNotExists: true, definition: vectorCollection({
    name: "docs", primaryKey: docs.id as string, fields: [
      payloadField({ name: "id", type: "int" }),
      payloadField({ name: "title", type: "varchar", fullText: true }),
      payloadField({ name: "lang", type: "varchar" }),
      vectorField({ name: "embedding", type: "float_vector", dimension: 3, metric: "cosine" })] }) }))
  .statement("seed", insert({ collection: "docs", waitForPersistence: true, source: records("docs",
    { id: 1, title: "vector search", lang: "en", embedding: [0.9, 0.1, 0.0] },
    { id: 2, title: "keyword search", lang: "de", embedding: [0.1, 0.9, 0.0] }) }))
  .statement("find", hybridSearch({ collection: "docs", topK: 2, fusion: "rrf", output: output(docs.title as string),
    filter: where(eq(docs.lang as string, "en")), legs: [
      vectorLeg({ input: queryVector([0.8, 0.2, 0.0]), vectorField: docs.embedding as string }),
      keywordLeg({ input: queryText("vector"), searchFields: [searchFieldRef({ field: docs.title as string })] })] }))
  .build();
