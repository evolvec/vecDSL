#!/usr/bin/env node
// Start-up times of `vecdsl serve` on a built platform package: the time to the answer of
// `initialize`, and to the answer of a first `prepare` (spec/conformance/duckdb_demo, target duckdb, host typescript,
// with generation), in these configurations:
//   cold        serveCommand(), an empty cache folder each run (the AppCDS archive is created during the run)
//   warm        serveCommand(), the archive of a previous run present
//   default-cds serveCommand({ cds: false }): the image's default CDS archive only, no AppCDS
//   no-cds      the bundled java with -Xshare:off
//   system      `java -jar <jar> serve` with the java on the PATH (for comparison), when there is one
//
//   node vdbc-typescript/toolchain/tools/startup.mjs [--stage <package folder>] [--runs 5] [--json <file>]
//
// Medians of --runs processes each (cold: each run its own empty cache). Node built-ins only. JAVA_TOOL_OPTIONS and
// _JAVA_OPTIONS are removed from the environment of every run.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..", "..");
const argument = (name, fallback) => {
  const at = process.argv.indexOf(name);
  return at >= 0 ? process.argv[at + 1] : fallback;
};
const stage = resolve(argument("--stage", join(HERE, "..", "build", "stage", `toolchain-${process.platform}-${process.arch}`)));
const runs = Number(argument("--runs", "5"));
const output = argument("--json", null);
const platform = createRequire(import.meta.url)(stage);
const text = readFileSync(join(ROOT, "spec", "conformance", "duckdb_demo", "program.vecDSL"), "utf8");
const LOGGING = ["-Xlog:disable", "-Xlog:all=warning:stderr"];

function env() {
  const copy = { ...process.env };
  for (const name of ["JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS"]) delete copy[name];
  return copy;
}

function once(command) {
  return new Promise((done, fail) => {
    const started = process.hrtime.bigint();
    const ms = () => Number(process.hrtime.bigint() - started) / 1e6;
    const child = spawn(command[0], command.slice(1), { stdio: ["pipe", "pipe", "pipe"], env: env(), windowsHide: true });
    const marks = {};
    let buffer = "";
    let err = "";
    child.stdout.on("data", (chunk) => {
      buffer += chunk.toString("utf8");
      let end;
      while ((end = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 1);
        const answer = JSON.parse(line); // a non-JSON line fails the measurement, as it would fail the core
        if (answer.id === 1) {
          marks.initialize = ms();
          child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 2, method: "prepare",
            params: { text, target: "duckdb", host: "typescript", generate: true } }) + "\n");
        } else if (answer.id === 2) {
          if (answer.error) fail(new Error(JSON.stringify(answer.error)));
          marks.prepare = ms();
          child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 3, method: "shutdown" }) + "\n");
          child.stdin.end();
        }
      }
    });
    child.stderr.on("data", (chunk) => { err += chunk; });
    child.on("error", fail);
    child.on("close", (status) => {
      if (status !== 0 || marks.prepare === undefined) fail(new Error(`status ${status}: ${err.slice(-400)}`));
      else done({ ...marks, exit: ms() });
    });
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize" }) + "\n");
  });
}

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};

async function measure(name, commandFor) {
  const samples = [];
  for (let run = 0; run < runs; run++) samples.push(await once(commandFor(run)));
  const row = { name, runs };
  for (const key of ["initialize", "prepare", "exit"]) row[key] = Math.round(median(samples.map((s) => s[key])));
  console.log(`${name.padEnd(12)} initialize ${String(row.initialize).padStart(5)} ms   first prepare ${String(row.prepare).padStart(5)} ms   exit ${String(row.exit).padStart(5)} ms   (median of ${runs})`);
  return row;
}

const java = platform.javaPath();
const jar = platform.jarPath();
const folders = [];
const fresh = () => { const f = mkdtempSync(join(tmpdir(), "vecdsl-startup-")); folders.push(f); return f; };
const cds = (archive) => ["-XX:+AutoCreateSharedArchive", `-XX:SharedArchiveFile=${archive}`];
const rows = [];
try {
  rows.push(await measure("cold", () => [java, ...LOGGING, ...cds(join(fresh(), "a.jsa")), "-jar", jar, "serve"]));
  const kept = join(fresh(), "warm.jsa");
  await once([java, ...LOGGING, ...cds(kept), "-jar", jar, "serve"]);
  rows.push(await measure("warm", () => [java, ...LOGGING, ...cds(kept), "-jar", jar, "serve"]));
  rows.push(await measure("default-cds", () => [java, ...LOGGING, "-jar", jar, "serve"]));
  rows.push(await measure("no-cds", () => [java, ...LOGGING, "-Xshare:off", "-jar", jar, "serve"]));
  const system = spawnSync(process.platform === "win32" ? "where" : "which", ["java"], { encoding: "utf8" });
  if (system.status === 0 && system.stdout.trim()) {
    rows.push(await measure("system", () => ["java", "-jar", jar, "serve"]));
  }
} finally {
  for (const folder of folders) rmSync(folder, { recursive: true, force: true });
}
const result = { platform: `${process.platform}-${process.arch}`, package: platform.manifest.package,
  runtime: platform.manifest.runtime.version, node: process.version, rows };
if (output) writeFileSync(output, JSON.stringify(result, null, 2) + "\n");
