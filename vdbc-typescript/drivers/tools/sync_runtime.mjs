#!/usr/bin/env node
// Check (or write) the runtime library each TypeScript driver ships against the one the toolchain generates: the
// counterpart of vdbc-python/drivers/tools/sync_runtime.py.
//
// Every driver folder vdbc-typescript/drivers/<vendor>/ with a package.json ships `runtime/vecdsl<Vendor>Runtime.ts`
// byte for byte as `vecdsl gen --target <vendor> --lang typescript` writes it (src/vecdsl<Vendor>Runtime.ts), and the
// core refuses to load a generated program whose runtime differs from the driver's (SPEC 9.1, D22 b; the core compares
// line ends aside, this tool compares bytes). The generator renders the file from
// org.ftn.vecDSL/.../generator/<vendor>/typescript/vecdsl<Vendor>Runtime.ts with the `{{key}}` placeholders of
// <vendor>.properties; this tool renders it the same way, or, with --jar, takes it from `vecdsl gen` itself. A target
// whose runtime imports the shared result-shape module (mongodb, opensearch) ships `vecdslShapes.ts` as well, copied
// from generator/common/shapes/typescript/ unchanged.
//
// The driver compiles its runtime with the compiler options of the generated tsconfig.json (tsconfig.runtime.json):
// this tool also checks that those options equal the generator's, apart from rootDir and outDir.
//
// Usage (from the repository root):
//   node vdbc-typescript/drivers/tools/sync_runtime.mjs --check     # check every driver; exit 1 on a difference
//   node vdbc-typescript/drivers/tools/sync_runtime.mjs --write     # copy the rendered files into the drivers
//   node vdbc-typescript/drivers/tools/sync_runtime.mjs --check --jar vecdsl-cli/target/vecdsl-cli.jar
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const DRIVERS = join(ROOT, "vdbc-typescript", "drivers");
const GENERATORS = join(ROOT, "org.ftn.vecDSL", "src", "org", "ftn", "vecDSL", "generator");
const SHAPES = ["mongodb", "opensearch", "weaviate", "milvus", "lancedb", "vespa", "elasticsearch", "qdrant"];
const OWN_OPTIONS = ["rootDir", "outDir"];

function capitalized(vendor) {
  return vendor.charAt(0).toUpperCase() + vendor.slice(1);
}

/** The support files a driver ships: its runtime, and the shared result-shape module where its runtime imports it. */
export function files(vendor) {
  if (vendor === "opensearch") return ["vecdslOpenSearchRuntime.ts", "vecdslShapes.ts"]; // The generator writes OpenSearch, not Opensearch
  return [`vecdsl${capitalized(vendor)}Runtime.ts`, ...(SHAPES.includes(vendor) ? ["vecdslShapes.ts"] : [])];
}

function properties(vendor) {
  const text = readFileSync(join(GENERATORS, vendor, `${vendor}.properties`), "utf8");
  const found = {};
  for (const match of text.matchAll(/^([\w.]+)\s*=\s*(.*?)\s*$/gm)) found[match[1]] = match[2];
  return found;
}

/** The file as the generator renders it from its template. */
export function rendered(vendor, name) {
  if (name === "vecdslShapes.ts") return readFileSync(join(GENERATORS, "common", "shapes", "typescript", name), "utf8");
  const template = readFileSync(join(GENERATORS, vendor, "typescript", name), "utf8");
  const values = properties(vendor);
  return template.replace(/\{\{([\w.]+)\}\}/g, (all, key) => {
    if (!(key in values)) throw new Error(`${vendor}.properties has no ${key} (placeholder of ${name})`);
    return values[key];
  });
}

const SAMPLE = (vendor) => join(ROOT, "spec", "conformance", `${vendor}_demo`, "program.vecDSL");

/** The file as `vecdsl gen --lang typescript` of the jar writes it. */
function generated(vendor, jar, name) {
  const out = mkdtempSync(join(tmpdir(), "vdbc-ts-sync-"));
  try {
    const run = spawnSync("java", ["-jar", jar, "gen", SAMPLE(vendor), "--target", vendor, "--lang", "typescript", "-o", out],
      { encoding: "utf8" });
    if (run.status !== 0) throw new Error(`vecdsl gen failed for ${vendor}: ${run.stderr}`);
    return readFileSync(join(out, vendor, "typescript", "src", name), "utf8");
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
}

function compilerOptions(text) {
  const options = { ...JSON.parse(text).compilerOptions };
  for (const key of OWN_OPTIONS) delete options[key];
  return JSON.stringify(Object.keys(options).sort().map((k) => [k, options[k]]));
}

export function drivers() {
  return readdirSync(DRIVERS, { withFileTypes: true })
    .filter((e) => e.isDirectory() && existsSync(join(DRIVERS, e.name, "package.json")))
    .map((e) => e.name).sort();
}

function main(argv) {
  const write = argv.includes("--write");
  const at = argv.indexOf("--jar");
  const jar = at >= 0 ? resolve(argv[at + 1] ?? "") : null;
  if (write && jar) {
    console.error("--write takes the rendered files; it cannot be combined with --jar");
    return 2;
  }
  let differences = 0;
  for (const vendor of drivers()) {
    for (const name of files(vendor)) {
      const what = name.endsWith("Runtime.ts") ? "runtime" : "result-shape module";
      const path = join(DRIVERS, vendor, "runtime", name);
      const expected = jar ? generated(vendor, jar, name) : rendered(vendor, name);
      const shipped = existsSync(path) ? readFileSync(path, "utf8") : null;
      if (shipped === expected) {
        console.log(`${vendor}: the shipped ${what} equals the generated one`);
        continue;
      }
      if (write) {
        writeFileSync(path, expected, "utf8");
        console.log(`${vendor}: ${name} written`);
        continue;
      }
      differences++;
      console.log(`${vendor}: the shipped ${what} differs from the generated one`);
    }
    const own = join(DRIVERS, vendor, "tsconfig.runtime.json");
    const generator = join(GENERATORS, vendor, "typescript", "tsconfig.json");
    if (!existsSync(own) || compilerOptions(readFileSync(own, "utf8")) !== compilerOptions(readFileSync(generator, "utf8"))) {
      differences++;
      console.log(`${vendor}: the compiler options of tsconfig.runtime.json differ from the generated tsconfig.json`);
    } else {
      console.log(`${vendor}: tsconfig.runtime.json has the compiler options of the generated tsconfig.json`);
    }
  }
  return differences === 0 ? 0 : 1;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main(process.argv.slice(2));
