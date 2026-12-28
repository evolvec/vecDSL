#!/usr/bin/env node
// Keep the coverage index files the TypeScript core ships identical to the toolchain's (D10; the counterpart of
// vdbc-python/core/tools/sync_index.py). The core answers every construct question from
// vdbc-typescript/core/index/<vendor>.json, which must be the files of org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/
// byte for byte (the files the toolchain's runtime bundle carries); index/SHA256SUMS records their SHA-256 (sha256sum
// format), and the core's tests check the files against it.
//
//   node vdbc-typescript/tools/sync_index.mjs           check: exit 1 when a file differs, is missing or is extra
//   node vdbc-typescript/tools/sync_index.mjs --write   copy the toolchain's files into the package and write SHA256SUMS
//
// Run from anywhere; paths are found from this file. Node built-ins only.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..");
const SOURCE = join(ROOT, "org.ftn.vecDSL", "src", "org", "ftn", "vecDSL", "coverage", "index");
const SHIPPED = join(ROOT, "vdbc-typescript", "core", "index");
const SUMS = join(SHIPPED, "SHA256SUMS");

const digest = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
const jsonFiles = (folder) => (existsSync(folder) ? readdirSync(folder).filter((n) => n.endsWith(".json")).sort() : []);

const source = jsonFiles(SOURCE);
if (source.length === 0) {
  console.error(`no index files in ${SOURCE}`);
  process.exit(2);
}
if (process.argv.includes("--write")) {
  mkdirSync(SHIPPED, { recursive: true });
  for (const name of source) copyFileSync(join(SOURCE, name), join(SHIPPED, name));
  for (const name of jsonFiles(SHIPPED).filter((n) => !source.includes(n))) {
    console.error(`${name}: shipped but not in the toolchain; remove it from the package`);
  }
  writeFileSync(SUMS, source.map((name) => `${digest(join(SHIPPED, name))}  ${name}`).join("\n") + "\n", "utf8");
  console.log(`copied ${source.length} index files and wrote SHA256SUMS`);
  process.exit(0);
}
const shipped = jsonFiles(SHIPPED);
const problems = [];
for (const name of [...new Set([...source, ...shipped])].sort()) {
  if (!shipped.includes(name)) problems.push(`${name}: missing from the package`);
  else if (!source.includes(name)) problems.push(`${name}: shipped but not in the toolchain`);
  else if (digest(join(SOURCE, name)) !== digest(join(SHIPPED, name))) problems.push(`${name}: differs from the toolchain's file`);
}
const recorded = existsSync(SUMS) ? readFileSync(SUMS, "utf8").trim().split("\n").map((l) => l.split(/\s+/)) : [];
if (recorded.length !== shipped.length) problems.push(`SHA256SUMS lists ${recorded.length} files, the package ships ${shipped.length}`);
for (const [sha, name] of recorded) {
  if (!shipped.includes(name) || digest(join(SHIPPED, name)) !== sha) problems.push(`SHA256SUMS: ${name} does not match`);
}
for (const problem of problems) console.log(problem);
console.log(`${source.length} index files compared, ${problems.length} differences`);
process.exit(problems.length > 0 ? 1 : 0);
