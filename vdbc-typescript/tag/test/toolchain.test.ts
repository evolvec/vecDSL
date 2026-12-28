// The tag with the core and the toolchain, at level VDBC Core (no driver): the rewritten text prepares, the slots are
// bound by Program.prepare (the pre-flight check passes and execute reaches VC005), the same call site gives the same
// IR and a cache hit at the second call, and diagnostics map back into the template.
import assert from "node:assert/strict";
import { after, describe, test } from "node:test";
import { addListener, connect, prepare, type Event, type PrepareError } from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { vecdsl, type Program } from "@vecdsl/tag";
import { JAR, NEEDS_JAR } from "./paths.js";

after(async () => {
  await BRIDGE.shutdown();
});

const catalog = (embedding: unknown, maxPrice: unknown, category: unknown): Program => vecdsl`script catalog
targets [ duckdb ]
createProducts: create collection products consistency strong {
    primary id
    field id type int
    field category type varchar max-length 64
    field price type float
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector ${embedding} using embedding
    output [category, price]
    where category eq ${category} and price lte ${maxPrice}
`;

describe("with the toolchain", { skip: NEEDS_JAR }, () => {
  test("Program.prepare binds the slots: execute passes the pre-flight check and reaches VC005", async () => {
    const connection = await connect("vecdsl:duckdb::memory:", { toolchain: { jar: JAR as string } });
    try {
      const program = catalog([0.9, 0.1, 0.0, 0.1], 60, "books");
      const statement = await program.prepare(connection);
      assert.deepEqual(statement.parameters().map((p) => [p.name, p.type, p.hasDefault]),
        [["__p1", "vector", false], ["__p2", "text", false], ["__p3", "float", false]]);
      assert.deepEqual([...statement.statement("similar").parameters].sort(), ["__p1", "__p2", "__p3"]);
      await assert.rejects(statement.execute(), { code: "VC005" });
      // the same text prepared without the bindings: the pre-flight check refuses the unbound slot
      const bare = await connection.prepare(program.text);
      await assert.rejects(bare.execute(), { code: "VB003" });
      // a wrong dimension is VDBC's VB005 at the binding, as for any bound value (the statement is closed again)
      await assert.rejects(catalog([0.9, 0.1], 60, "books").prepare(connection), { code: "VB005", parameter: "__p1" });
    } finally {
      await connection.close();
    }
  });

  test("the same call site gives the same text, the same IR and a cache hit at the second prepare", async () => {
    const events: Event[] = [];
    addListener({ includeProgramText: false, onEvent: (e) => { if (e.name === "prepare.end") events.push(e as Event); } });
    const first = catalog([0.9, 0.1, 0.0, 0.1], 60, "books");
    const second = catalog([0.1, 0.2, 0.3, 0.4], 12.5, "kitchen");
    assert.equal(first.text, second.text);
    const a = await prepare(first.text, "duckdb", { jar: JAR as string });
    const b = await prepare(second.text, "duckdb", { jar: JAR as string });
    assert.deepEqual(b.ir(), a.ir());
    const mine = events.filter((e) => e.programSha256 === events[events.length - 1]?.programSha256);
    assert.equal(mine.length, 2);
    assert.equal(mine[1]?.cache, "hit");
  });

  test("a diagnostic maps back to the template: the chunk and the offset in it", async () => {
    const bad = (v: unknown): Program => /* vecdsl-lint: ignore */ vecdsl`script s
targets [ duckdb ]
c: create collection docs { primary id field id type int vector-field e type float_vector dim 4 metric cosine } if-not-exists
v: vector-search in docs top 3 query vector ${v} using missing output [id]`;
    const program = bad([1, 0, 0, 0]);
    const error = await prepare(program.text, "duckdb", { jar: JAR as string }).then(() => null, (e: unknown) => e as PrepareError);
    assert.ok(error !== null, "prepare rejects the unresolved field");
    const linking = error.diagnostics.find((d) => d.code === "VV001");
    assert.ok(linking?.range, JSON.stringify(error.diagnostics.map((d) => d.code)));
    const origin = program.locate(linking);
    assert.deepEqual(origin, { kind: "template", chunk: 1, offset: " using ".length });
    assert.equal(program.strings[1]?.slice(" using ".length, " using ".length + 7), "missing");
    // the same position in the host's terms: line 4 of the template, the column the template shows
    assert.equal(linking.range.line, 4);
  });
});
