// Tests of the npm toolchain packages: the resolver of @vecdsl/toolchain against stand-in platform
// packages; the platform module and the protocol rule against a built platform package; the core over it.
//
//   node --test vdbc-typescript/toolchain/test/          (from the repository root)
//
// The tests that need a built package look for vdbc-typescript/toolchain/build/stage/toolchain-<platform>-<arch>
// (tools/build_package.py) or the folder VECDSL_TOOLCHAIN_STAGE names, and skip without one. Node built-ins only.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, utimesSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const TOOLCHAIN = resolve(HERE, "..");
const ROOT = resolve(TOOLCHAIN, "..", "..");
const KEY = `${process.platform}-${process.arch}`;
const STAGE = process.env.VECDSL_TOOLCHAIN_STAGE ? resolve(process.env.VECDSL_TOOLCHAIN_STAGE)
  : join(TOOLCHAIN, "build", "stage", `toolchain-${KEY}`);
const BUILT = existsSync(join(STAGE, "toolchain.json")) ? false : `no built package in ${STAGE} (tools/build_package.py)`;
const CORE = join(ROOT, "vdbc-typescript", "core", "dist", "index.js");
const CORE_BUILT = BUILT || (existsSync(CORE) ? false : "the core is not built (vdbc-typescript/core: npm run build)");
const LOGGING = ["-Xlog:disable", "-Xlog:all=warning:stderr"];

const folders = [];
after(() => { for (const folder of folders) rmSync(folder, { recursive: true, force: true }); });
function scratch() {
  const folder = mkdtempSync(join(tmpdir(), "vecdsl-am-test-"));
  folders.push(folder);
  return folder;
}

/** A node_modules with @vecdsl/toolchain (this tree's package/) and stand-in platform packages; returns a require. */
function installMeta(platforms) {
  const root = scratch();
  const meta = join(root, "node_modules", "@vecdsl", "toolchain");
  mkdirSync(meta, { recursive: true });
  for (const file of ["index.js", "package.json"]) copyFileSync(join(TOOLCHAIN, "package", file), join(meta, file));
  for (const [key, { version, word }] of Object.entries(platforms)) {
    const folder = join(root, "node_modules", "@vecdsl", `toolchain-${key}`);
    mkdirSync(folder, { recursive: true });
    writeFileSync(join(folder, "package.json"), JSON.stringify({ name: `@vecdsl/toolchain-${key}`, version, main: "index.js" }));
    writeFileSync(join(folder, "index.js"), `"use strict"; exports.VERSION = ${JSON.stringify(version)};
exports.root = __dirname; exports.manifest = {}; exports.javaPath = () => "java"; exports.jarPath = () => "jar";
exports.indexDir = () => "index"; exports.serveCommand = (o) => [${JSON.stringify(word)}, o && o.cds === false ? "nocds" : "cds", "serve"];`);
  }
  return createRequire(join(root, "noop.js"))("@vecdsl/toolchain");
}

/** Run a serve command, send initialize and shutdown, and return stdout lines, stderr and the exit status. */
function exchange(command, env = process.env) {
  return new Promise((done, fail) => {
    const child = spawn(command[0], command.slice(1), { stdio: ["pipe", "pipe", "pipe"], env, windowsHide: true });
    let out = "";
    let err = "";
    const started = process.hrtime.bigint();
    let answered = null;
    child.stdout.on("data", (chunk) => {
      out += chunk.toString("utf8");
      if (answered === null && out.includes("\n")) answered = Number(process.hrtime.bigint() - started) / 1e6;
    });
    child.stderr.on("data", (chunk) => { err += chunk.toString("utf8"); });
    child.on("error", fail);
    child.on("close", (status) => {
      const lines = out.split(/\r?\n/).filter((line) => line.trim() !== "");
      done({ lines, stderr: err, status, firstAnswerMs: answered, totalMs: Number(process.hrtime.bigint() - started) / 1e6 });
    });
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize" }) + "\n");
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 2, method: "shutdown" }) + "\n");
    child.stdin.end();
  });
}

function assertJsonOnly(result, what) {
  for (const line of result.lines) {
    assert.doesNotThrow(() => JSON.parse(line), `${what}: a line of standard output is not JSON: ${line.slice(0, 160)}`);
  }
  const initialize = result.lines.map((line) => JSON.parse(line)).find((answer) => answer.id === 1);
  assert.ok(initialize && initialize.result && initialize.result.protocol === "1", `${what}: no initialize answer (stderr: ${result.stderr.slice(-400)})`);
}

const cleanEnv = (extra = {}) => {
  const env = { ...process.env, ...extra };
  for (const name of ["JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS"]) delete env[name];
  return env;
};

describe("@vecdsl/toolchain, the meta package", () => {
  const meta = createRequire(import.meta.url)(join(TOOLCHAIN, "package", "index.js"));

  test("one platform package for each of the five platforms, none for others", () => {
    assert.equal(meta.packageName("linux", "x64"), "@vecdsl/toolchain-linux-x64");
    assert.equal(meta.packageName("linux", "arm64"), "@vecdsl/toolchain-linux-arm64");
    assert.equal(meta.packageName("darwin", "x64"), "@vecdsl/toolchain-darwin-x64");
    assert.equal(meta.packageName("darwin", "arm64"), "@vecdsl/toolchain-darwin-arm64");
    assert.equal(meta.packageName("win32", "x64"), "@vecdsl/toolchain-win32-x64");
    assert.equal(meta.packageName("win32", "arm64"), null);
    assert.equal(meta.packageName("freebsd", "x64"), null);
    assert.equal(meta.packageName("linux", "ia32"), null);
  });

  test("its optionalDependencies are exactly the platform packages, at its own version", () => {
    const manifest = JSON.parse(readFileSync(join(TOOLCHAIN, "package", "package.json"), "utf8"));
    assert.equal(manifest.version, meta.VERSION);
    assert.deepEqual(Object.keys(manifest.optionalDependencies).sort(), Object.values(meta.PLATFORMS).sort());
    for (const version of Object.values(manifest.optionalDependencies)) assert.equal(version, meta.VERSION);
    assert.equal(manifest.dependencies, undefined);
  });

  test("serveCommand() is the installed platform package's, options passed on", { skip: meta.packageName() ? false : `no package for ${KEY}` }, () => {
    const installed = installMeta({ [KEY]: { version: meta.VERSION, word: "bundled" } });
    assert.deepEqual(installed.serveCommand(), ["bundled", "cds", "serve"]);
    assert.deepEqual(installed.serveCommand({ cds: false }), ["bundled", "nocds", "serve"]);
    assert.equal(installed.resolve().package, `@vecdsl/toolchain-${KEY}`);
  });

  test("without the platform package: VECDSL_TOOLCHAIN_MISSING, and resolve() is null", () => {
    const installed = installMeta({});
    assert.throws(() => installed.serveCommand(), (e) => e.code === "VECDSL_TOOLCHAIN_MISSING" || e.code === "VECDSL_TOOLCHAIN_UNSUPPORTED");
    assert.equal(installed.resolve(), null);
  });

  test("a platform package of another version is refused (VECDSL_TOOLCHAIN_VERSION)", { skip: meta.packageName() ? false : `no package for ${KEY}` }, () => {
    const installed = installMeta({ [KEY]: { version: "0.0.9", word: "old" } });
    assert.throws(() => installed.serveCommand(), (e) => e.code === "VECDSL_TOOLCHAIN_VERSION");
  });
});

describe("the built platform package", { skip: BUILT }, () => {
  const platform = createRequire(import.meta.url)(STAGE);
  const manifest = JSON.parse(readFileSync(join(STAGE, "toolchain.json"), "utf8"));

  test("package.json: name, os, cpu (and libc on Linux), files, the version of the meta package", () => {
    const pkg = JSON.parse(readFileSync(join(STAGE, "package.json"), "utf8"));
    assert.equal(pkg.name, `@vecdsl/toolchain-${KEY}`);
    assert.deepEqual(pkg.os, [process.platform]);
    assert.deepEqual(pkg.cpu, [process.arch]);
    if (process.platform === "linux") assert.deepEqual(pkg.libc, ["glibc"]);
    assert.equal(pkg.version, JSON.parse(readFileSync(join(TOOLCHAIN, "package", "package.json"), "utf8")).version);
    for (const part of ["runtime", "lib", "index", "legal", "toolchain.json", "index.js"]) assert.ok(pkg.files.includes(part), part);
  });

  test("toolchain.json matches what the package holds; the index equals the core's", () => {
    const jar = readFileSync(join(STAGE, manifest.jar.path));
    assert.equal(createHash("sha256").update(jar).digest("hex"), manifest.jar.sha256);
    assert.equal(jar.length, manifest.jar.bytes);
    const sums = readFileSync(join(STAGE, "index", "SHA256SUMS"), "utf8");
    assert.equal(sums, readFileSync(join(ROOT, "vdbc-typescript", "core", "index", "SHA256SUMS"), "utf8").replace(/\r\n/g, "\n"));
    assert.equal(readdirSync(join(STAGE, "index")).filter((name) => name.endsWith(".json")).length, 14);
    assert.equal(manifest.runtime.cds, "default");
    // the JVM folder is bin/server on Windows, lib/server elsewhere
    const jvmDir = process.platform === "win32" ? "bin" : "lib";
    assert.ok(existsSync(join(STAGE, "runtime", jvmDir, "server", "classes.jsa")), "the default CDS archive");
    if (process.platform === "linux") assert.ok(!existsSync(join(STAGE, "runtime", "lib", "libjsound.so")));
  });

  test("serveCommand(): the bundled java, the logging rule first, then AppCDS, then -jar <jar> serve", () => {
    const command = platform.serveCommand();
    assert.equal(command[0], platform.javaPath());
    assert.deepEqual(command.slice(1, 3), LOGGING);
    assert.equal(command[3], "-XX:+AutoCreateSharedArchive");
    assert.equal(command[4], `-XX:SharedArchiveFile=${platform.archivePath()}`);
    assert.deepEqual(command.slice(5), ["-jar", platform.jarPath(), "serve"]);
    assert.deepEqual(platform.serveCommand({ cds: false }), [platform.javaPath(), ...LOGGING, "-jar", platform.jarPath(), "serve"]);
  });

  test("the archive name carries the version, the jar's digest and the install folder's digest", () => {
    const name = platform.archivePath().split(/[\\/]/).pop();
    const place = createHash("sha256").update(STAGE, "utf8").digest("hex").slice(0, 8);
    assert.equal(name, `vecdsl-cli-${platform.VERSION}-${manifest.jar.sha256.slice(0, 16)}-npm-${place}.jsa`);
  });

  test("the bundled java exists and keeps its execute bit (Windows: java.exe, no mode bits)", () => {
    assert.ok(statSync(platform.javaPath()).isFile());
    if (process.platform !== "win32") assert.ok(statSync(platform.javaPath()).mode & 0o100);
  });
});

describe("standard output carries only JSON (the protocol rule)", { skip: BUILT }, () => {
  const platform = createRequire(import.meta.url)(STAGE);

  test("cold start with an empty cache: JSON only, and the AppCDS archive is written at exit", async () => {
    const cache = scratch();
    const archive = join(cache, "cold.jsa");
    const command = [platform.javaPath(), ...LOGGING, "-XX:+AutoCreateSharedArchive", `-XX:SharedArchiveFile=${archive}`,
      "-jar", platform.jarPath(), "serve"];
    const result = await exchange(command, cleanEnv());
    assert.equal(result.status, 0, result.stderr);
    assertJsonOnly(result, "cold");
    assert.ok(existsSync(archive), "the archive is created on the first start");
    const warm = await exchange(command, cleanEnv());
    assertJsonOnly(warm, "warm");
  });

  test("a stale archive (the same jar installed again): the runtime's warning goes to standard error", async () => {
    const folder = scratch();
    const jar = join(folder, "vecdsl-cli.jar");
    copyFileSync(platform.jarPath(), jar);
    const archive = join(folder, "stale.jsa");
    const command = (logging) => [platform.javaPath(), ...logging, "-XX:+AutoCreateSharedArchive",
      `-XX:SharedArchiveFile=${archive}`, "-jar", jar, "serve"];
    assertJsonOnly(await exchange(command(LOGGING), cleanEnv()), "first");
    const later = new Date(Date.now() + 60_000);
    utimesSync(jar, later, later); // what a reinstall at the same path does to the jar the archive recorded
    const stale = await exchange(command(LOGGING), cleanEnv());
    assertJsonOnly(stale, "stale archive with the logging rule");
    // The negative control: without the rule the same case is the failure, the JDK's default log output
    // being standard output (Temurin 21: "[warning][cds] This file is not the one used while building the shared
    // archive file").
    utimesSync(jar, new Date(Date.now() + 120_000), new Date(Date.now() + 120_000));
    const bare = await exchange(command([]), cleanEnv());
    const notJson = bare.lines.filter((line) => { try { JSON.parse(line); return false; } catch { return true; } });
    assert.ok(notJson.length > 0, "without -Xlog:disable the stale-archive warning was expected on standard output");
    assert.match(notJson[0], /\[cds\]/);
  });
});

describe("@vecdsl/driver over the built package, without Java", { skip: CORE_BUILT }, () => {
  test("VECDSL_TOOLCHAIN names the package: prepare works with no java on the PATH and no JAVA_HOME", async () => {
    const script = `
      import { readFileSync } from "node:fs";
      import { connect } from ${JSON.stringify(pathToFileURL(CORE).href)};
      import { BRIDGE } from ${JSON.stringify(pathToFileURL(join(dirname(CORE), "toolchain.js")).href)};
      const origins = [];
      BRIDGE.onEvent((name, data) => { if (name === "toolchain.start") origins.push(data.origin); });
      const connection = await connect("vecdsl:duckdb::memory:");
      const statement = await connection.prepare(readFileSync("spec/conformance/duckdb_demo/program.vecDSL", "utf8"));
      console.log(JSON.stringify({ statements: statement.statements().length, origins }));
      await connection.close();`;
    const env = cleanEnv({ VECDSL_TOOLCHAIN: STAGE, XDG_CACHE_HOME: scratch(), LOCALAPPDATA: scratch() });
    for (const name of Object.keys(env)) {
      if (/^(path|java_home|vecdsl_cli_jar)$/i.test(name)) delete env[name]; // Windows spells it Path
    }
    env.PATH = dirname(process.execPath);
    const result = await new Promise((done) => {
      const child = spawn(process.execPath, ["--input-type=module", "-e", script], { cwd: ROOT, env });
      let out = ""; let err = "";
      child.stdout.on("data", (c) => { out += c; });
      child.stderr.on("data", (c) => { err += c; });
      child.on("close", (status) => done({ status, out, err }));
    });
    assert.equal(result.status, 0, result.err);
    const answer = JSON.parse(result.out.trim().split("\n").pop());
    assert.ok(answer.statements >= 4, result.out);
    assert.match(answer.origins[0], /^environment VECDSL_TOOLCHAIN \(/);
  });
});
