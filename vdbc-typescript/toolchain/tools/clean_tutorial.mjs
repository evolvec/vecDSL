// The clean-machine tutorial of the npm toolchain packages: the Python README's
// tutorial in TypeScript, with the DuckDB driver. Run from an application folder where @vecdsl/driver,
// @vecdsl/driver-duckdb and @vecdsl/toolchain are installed (tools/clean_machine.sh copies it there):
//
//   node tutorial.mjs <program.vecDSL> [<expected results.json>]
//
// Prints the toolchain's origin, one line per hit of the statement `similar` (key, score, fields as JSON), and, with
// the expected file (vdbc-tck/expected/duckdb_demo/duckdb/results.json), compares keys, fields and scores at the six
// fraction digits of the recording. Exit 0 when equal.
import { readFileSync } from "node:fs";
import { connect, registerDriver } from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { driver } from "@vecdsl/driver-duckdb";

const [program, expectedFile] = process.argv.slice(2);
registerDriver(driver);
const origins = [];
BRIDGE.onEvent((name, data) => { if (name === "toolchain.start") origins.push(data.origin); });

const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(readFileSync(program, "utf8"));
const result = await statement.execute();
const similar = await result.get("similar");
const hits = await similar.rows.fetchAll();
console.log(`toolchain: ${origins.join(", ")}`);
for (const hit of hits) console.log(`${hit.key} ${hit.score} ${JSON.stringify(hit.fields)}`);
await connection.close();

if (expectedFile) {
  const canon = (value) => JSON.stringify(Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1))));
  const recorded = JSON.parse(readFileSync(expectedFile, "utf8")).statements.find((s) => s.label === "similar");
  const expected = recorded.rows.map((row) => [row.key, row.score, canon(row.fields)]);
  const observed = hits.map((hit) => [hit.key, (hit.score ?? NaN).toFixed(6), canon(hit.fields)]);
  if (JSON.stringify(observed) === JSON.stringify(expected)) {
    console.log(`the tutorial printed the documented result: ${expected.length} hits of similar, keys `
      + `${expected.map((e) => e[0]).join(", ")}, scores ${expected.map((e) => e[1]).join(", ")} and fields equal`);
  } else {
    console.log(`DIFFERS from the documented result; expected ${JSON.stringify(expected)}`);
    process.exit(1);
  }
}
