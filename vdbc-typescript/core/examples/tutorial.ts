// The tutorial of README.md: prepare a program for DuckDB, read its statements, parameters and provenance, ask the
// target's capabilities, bind a value and execute. Without a DuckDB driver the execution runs the pre-flight check and
// then rejects with VC005 (level VDBC Core, SPEC 4).
//   node vdbc-typescript/core/build/examples/tutorial.js     (from the repository root, VECDSL_CLI_JAR set)
import { readFileSync } from "node:fs";
import { CapabilityError, capabilities, connect } from "@vecdsl/driver";

const text = readFileSync("spec/conformance/duckdb_demo/program.vecDSL", "utf8");
const connection = await connect("vecdsl:duckdb::memory:");
const statement = await connection.prepare(text);

for (const info of statement.statements()) {
  const concealed = info.provenance.filter((p) => p.status === "concealed").map((p) => p.construct);
  console.log(`${info.index} ${info.label ?? "-"} ${info.construct} ${info.kind}`
    + (info.parameters.length > 0 ? ` reads ${info.parameters.map((p) => "$" + p).join(", ")}` : "")
    + (concealed.length > 0 ? ` (concealed: ${concealed.join(", ")})` : ""));
}
for (const parameter of statement.parameters()) {
  console.log(`$${parameter.name}: ${parameter.type}${parameter.hasDefault ? ` = ${JSON.stringify(parameter.default)}` : ""}`);
}

const duckdb = capabilities("duckdb");
const summary = duckdb.coverage();
console.log(`duckdb coverage: ${summary.rows} rows, ${summary.byStatus.native} native, ${summary.byStatus.concealed} concealed, `
  + `${summary.byStatus.unsupported} unsupported (index ${summary.sha256.slice(0, 12)})`);
console.log(`Method Transaction on duckdb: ${duckdb.status("Method Transaction")?.status}`);

statement.bind("maxPrice", 45);
try {
  await statement.execute();
} catch (error) {
  if (error instanceof CapabilityError && error.code === "VC005") {
    console.log(`${error.code}: ${error.message}`);
  } else {
    throw error;
  }
}
await connection.close();
