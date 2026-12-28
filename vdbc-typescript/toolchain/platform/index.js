// @vecdsl/toolchain-<platform>-<arch>: the vecDSL toolchain (vecdsl-cli.jar) with a Java runtime of its own (VDBC D19,
// here). The TypeScript counterpart of vdbc-python/toolchain/src/vecdsl_toolchain/__init__.py: the same runtime
// recipe (tools/build_package.py imports the wheel's build script), the same command and logging rule, the same AppCDS
// mechanism. CommonJS, Node built-ins only, so that both `require` and `import` load it and the core's
// createRequire(...) path works on every Node 22.
//
// The package holds:
//   runtime/            a jlink image of Eclipse Temurin 21 with the modules vecdsl-cli needs and its default CDS archive
//   lib/vecdsl-cli.jar  the toolchain
//   index/              the toolchain's fourteen coverage index files and SHA256SUMS (what @vecdsl/driver ships)
//   legal/              the notices of the runtime image and of the jar's components (THIRD-PARTY.md lists them)
//   toolchain.json      what the build recorded: versions, the jar's SHA-256, the module list, the build checks
//
// The application class-data archive (AppCDS) is created by the bundled runtime on its first start in the user's cache
// folder (-XX:+AutoCreateSharedArchive, as the wheel does): a dynamic archive records the absolute path of the jar
// it was dumped with, so it cannot be shipped. Its file name carries the jar's digest and a digest of this package's
// folder, so two installs of the same version at different paths (two projects, or the Python wheel next to
// this package) each keep their own archive instead of recreating one another's on every start.
"use strict";

const { createHash } = require("node:crypto");
const { chmodSync, mkdirSync, readFileSync, statSync } = require("node:fs");
const { homedir } = require("node:os");
const { join } = require("node:path");

const ROOT = __dirname;
const MANIFEST = JSON.parse(readFileSync(join(ROOT, "toolchain.json"), "utf8"));
const VERSION = MANIFEST.version;

/** The bundled `java` executable. */
function javaPath() {
  return join(ROOT, "runtime", "bin", process.platform === "win32" ? "java.exe" : "java");
}

/** The bundled vecdsl-cli.jar. */
function jarPath() {
  return join(ROOT, "lib", "vecdsl-cli.jar");
}

/** The folder of the toolchain's coverage index files (with SHA256SUMS). */
function indexDir() {
  return join(ROOT, "index");
}

function cacheRoot() {
  if (process.platform === "win32") {
    const base = process.env.LOCALAPPDATA || join(homedir(), "AppData", "Local");
    return join(base, "vecdsl", "Cache");
  }
  if (process.platform === "darwin") return join(homedir(), "Library", "Caches", "vecdsl");
  return join(process.env.XDG_CACHE_HOME || join(homedir(), ".cache"), "vecdsl");
}

/** Where the runtime keeps the AppCDS archive of this install: one file per jar build and install folder. */
function archivePath() {
  const jar = String(MANIFEST.jar.sha256).slice(0, 16);
  const place = createHash("sha256").update(ROOT, "utf8").digest("hex").slice(0, 8);
  return join(cacheRoot(), "cds", `vecdsl-cli-${VERSION}-${jar}-npm-${place}.jsa`);
}

// npm keeps the modes of the packed files, but an install by another tool (a zip of node_modules, a copy without
// modes) can lose them: give the two executables of the image their execute bit back once, best effort.
let checked = false;
function ensureExecutable() {
  if (checked || process.platform === "win32") return;
  checked = true;
  for (const path of [javaPath(), join(ROOT, "runtime", "lib", "jspawnhelper")]) {
    try {
      const mode = statSync(path).mode;
      if ((mode & 0o111) === 0) chmodSync(path, mode | 0o755);
    } catch { /* a read-only install keeps its modes; spawn reports a missing bit */ }
  }
}

/**
 * The command of the toolchain process (`vecdsl serve`, vecdsl-cli/PROTOCOL.md) on the bundled runtime. Standard output
 * is the protocol channel: `-Xlog:disable -Xlog:all=warning:stderr` comes first, so that every message of the runtime,
 * the CDS warnings included, goes to standard error.
 * @param {{ cds?: boolean }} [options] `cds: false` leaves out the AppCDS options (measurements; an unwritable cache)
 * @returns {string[]}
 */
function serveCommand(options = {}) {
  const java = javaPath();
  const jar = jarPath();
  for (const path of [java, jar]) {
    try {
      statSync(path);
    } catch {
      throw new Error(`the bundled runtime is incomplete: ${path} is missing (package ${MANIFEST.package} ${VERSION})`);
    }
  }
  ensureExecutable();
  const logging = ["-Xlog:disable", "-Xlog:all=warning:stderr"];
  let cds = [];
  if (options.cds !== false && MANIFEST.runtime.cds === "default") {
    const archive = archivePath();
    try {
      mkdirSync(join(archive, ".."), { recursive: true });
      cds = ["-XX:+AutoCreateSharedArchive", `-XX:SharedArchiveFile=${archive}`];
    } catch {
      cds = []; // an unwritable cache folder costs the start-up gain only
    }
  }
  return [java, ...logging, ...cds, "-jar", jar, "serve"];
}

module.exports = {
  VERSION,
  manifest: MANIFEST,
  root: ROOT,
  javaPath,
  jarPath,
  indexDir,
  archivePath,
  serveCommand,
};
