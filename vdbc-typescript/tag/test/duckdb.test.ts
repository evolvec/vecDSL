// TCK-style: the tagged tutorial (examples/tutorial.ts, duckdb_demo with its three parameters interpolated) executed on
// embedded DuckDB through @vecdsl/driver-duckdb, every statement compared with the TCK's recording of
// duckdb_demo on DuckDB (vdbc-tck/expected/duckdb_demo/duckdb/results.json): label, construct, kind, provenance, count,
// value, rows with keys, scores to six decimals and fields. Then the same call site with other values: the same
// program text, a cache hit, other rows. Skipped with the reason when the driver is not built in this copy.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { after, describe, test } from "node:test";
import { pathToFileURL } from "node:url";
import { connect, type Connection, type StatementResult, type VendorDriver } from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { DEFAULTS, tutorial } from "../examples/tutorial.js";
import { DUCKDB_DRIVER, JAR, NEEDS_DUCKDB, ROOT } from "./paths.js";

after(async () => {
  await BRIDGE.shutdown();
});

interface Recorded {
  index: number; label: string; construct: string; kind: string; provenance: [string, string][];
  count?: number; counts?: Record<string, number>; value?: unknown; reason?: string; keyField?: string;
  rows?: { key: unknown; score: string | null; fields: Record<string, unknown> }[];
}

async function open(): Promise<Connection> {
  const { driver } = await import(pathToFileURL(DUCKDB_DRIVER).href) as { driver: VendorDriver };
  return connect("vecdsl:duckdb::memory:", { driver, toolchain: { jar: JAR as string } });
}

async function observed(result: StatementResult): Promise<Record<string, unknown>> {
  const base: Record<string, unknown> = {
    index: result.index, label: result.label, construct: result.construct, kind: result.kind,
    provenance: result.provenance.map((p) => [p.construct, p.status]),
  };
  switch (result.kind) {
    case "COUNT": return { ...base, count: result.count, counts: { ...result.counts } };
    case "VALUE": return { ...base, value: result.value };
    case "SKIPPED": return { ...base, reason: result.reason };
    case "DONE": return { ...base, applied: result.applied };
    case "ROWS": {
      const hits = await result.rows.fetchAll();
      return { ...base, keyField: hits[0]?.keyField ?? null,
        rows: hits.map((h) => ({ key: h.key, score: h.score === null ? null : h.score.toFixed(6), fields: { ...h.fields } })) };
    }
    default: return base;
  }
}

describe("the tagged tutorial on DuckDB", { skip: NEEDS_DUCKDB }, () => {
  test("every statement as the TCK recorded duckdb_demo on DuckDB", async () => {
    const recording = JSON.parse(readFileSync(join(ROOT, "vdbc-tck", "expected", "duckdb_demo", "duckdb", "results.json"), "utf8")) as
      { statements: Recorded[] };
    const connection = await open();
    try {
      const program = tutorial(DEFAULTS.queryVector, DEFAULTS.maxPrice, DEFAULTS.queryText);
      // the query vector is one object interpolated twice: one slot; the query text is a string twice: two slots
      assert.deepEqual(program.slots.map((s) => [s.type, s.expressions]),
        [["vector", [0, 3]], ["float", [1]], ["text", [2]], ["text", [4]]]);
      const statement = await program.prepare(connection);
      const results = await (await statement.execute()).results();
      assert.equal(results.length, recording.statements.length);
      for (const [i, want] of recording.statements.entries()) {
        const got = await observed(results[i] as StatementResult);
        const expected: Record<string, unknown> = { ...want };
        if (want.kind === "ROWS") expected.keyField = want.keyField;
        if (want.kind !== "ROWS") delete expected.keyField;
        assert.deepEqual(got, expected, `statement ${want.label}`);
      }
      await statement.close();
    } finally {
      await connection.close();
    }
  });

  test("the same call site with other values: the same text, other rows", async () => {
    const connection = await open();
    try {
      const first = tutorial(DEFAULTS.queryVector, DEFAULTS.maxPrice, DEFAULTS.queryText);
      const other = tutorial([0.0, 0.1, 0.9, 0.3], 30, "espresso");
      assert.equal(other.text, first.text);
      const statement = await other.prepare(connection);
      await statement.execute("dropOld");
      await statement.execute("createProducts");
      await statement.execute("seed");
      const similar = await statement.execute("similar");
      assert.equal(similar.kind, "ROWS");
      // books at most 30: only "Graph databases explained" (28.0)
      if (similar.kind === "ROWS") assert.deepEqual((await similar.rows.fetchAll()).map((h) => h.key), [4]);
      const keywords = await statement.execute("keywords");
      if (keywords.kind === "ROWS") assert.deepEqual((await keywords.rows.fetchAll()).map((h) => h.key), [3]);
      await statement.close();
    } finally {
      await connection.close();
    }
  });
});
