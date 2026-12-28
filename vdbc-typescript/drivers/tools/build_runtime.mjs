#!/usr/bin/env node
// Compile the runtime library a TypeScript driver ships: `runtime/*.ts`, the generated files byte
// for byte, with the compiler options of the generated tsconfig.json (tsconfig.runtime.json) into dist/runtime/ as
// CommonJS, as the generated project compiles them. The driver package is ESM, so dist/runtime/ gets a package.json of
// type commonjs; dist/runtime/SOURCES.json records the SHA-256 of each compiled source, which the driver compares with
// the source it hands the core, so a dist/ left from an older runtime is never loaded.
//
// Usage (in a driver folder, as its npm build script does): node ../tools/build_runtime.mjs
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const folder = process.cwd();
const require = createRequire(join(folder, "package.json"));
const tsc = require.resolve("typescript/bin/tsc");
const run = spawnSync(process.execPath, [tsc, "-p", join(folder, "tsconfig.runtime.json")], { stdio: "inherit" });
if (run.status !== 0) process.exit(run.status ?? 1);
const out = join(folder, "dist", "runtime");
mkdirSync(out, { recursive: true });
writeFileSync(join(out, "package.json"), JSON.stringify({ type: "commonjs" }) + "\n", "utf8");
const sources = {};
for (const name of readdirSync(join(folder, "runtime")).filter((n) => n.endsWith(".ts")).sort()) {
  const text = readFileSync(join(folder, "runtime", name), "utf8").replace(/\r\n/g, "\n");
  sources[name] = createHash("sha256").update(text, "utf8").digest("hex");
}
writeFileSync(join(out, "SOURCES.json"), JSON.stringify(sources, null, 2) + "\n", "utf8");
console.log(`runtime compiled: ${Object.keys(sources).join(", ")}`);
