// @vecdsl/toolchain: the vecDSL toolchain with a Java runtime of its own, for @vecdsl/driver on a machine without Java
// (VDBC D19). This package holds no runtime: npm installs the one platform package that matches the
// machine from its optionalDependencies (the esbuild and swc layout), and this module finds it.
//
//   const { serveCommand } = require("@vecdsl/toolchain");   // or: import { serveCommand } from "@vecdsl/toolchain"
//
// @vecdsl/driver uses it by itself (step 3 of its resolution order, vdbc-typescript/core/README.md, "The toolchain").
// CommonJS, Node built-ins only.
"use strict";

const VERSION = "0.1.0";

/** The platform packages, by `${process.platform}-${process.arch}`. */
const PLATFORMS = Object.freeze({
  "linux-x64": "@vecdsl/toolchain-linux-x64",
  "linux-arm64": "@vecdsl/toolchain-linux-arm64",
  "darwin-x64": "@vecdsl/toolchain-darwin-x64",
  "darwin-arm64": "@vecdsl/toolchain-darwin-arm64",
  "win32-x64": "@vecdsl/toolchain-win32-x64",
});

/** Raised when no platform package can be loaded; `code` says why. */
class ToolchainPackageError extends Error {
  /**
   * @param {string} message
   * @param {"VECDSL_TOOLCHAIN_UNSUPPORTED" | "VECDSL_TOOLCHAIN_MISSING" | "VECDSL_TOOLCHAIN_VERSION"} code
   * @param {unknown} [cause]
   */
  constructor(message, code, cause) {
    super(message, cause === undefined ? undefined : { cause });
    this.name = "ToolchainPackageError";
    this.code = code;
  }
}

/** The platform package this machine needs, or null when there is none. */
function packageName(platform = process.platform, arch = process.arch) {
  return PLATFORMS[`${platform}-${arch}`] ?? null;
}

function musl() {
  if (process.platform !== "linux") return false;
  const report = typeof process.report?.getReport === "function" ? process.report.getReport() : null;
  return Boolean(report && report.header && !report.header.glibcVersionRuntime);
}

/** Load the platform package of this machine; throws ToolchainPackageError. */
function load() {
  const key = `${process.platform}-${process.arch}`;
  const name = packageName();
  if (name === null || musl()) {
    throw new ToolchainPackageError(`@vecdsl/toolchain has no runtime for ${key}${musl() ? " with musl libc" : ""} `
      + `(supported: ${Object.keys(PLATFORMS).join(", ")}, glibc on Linux); install Java 21 and name the vecdsl-cli jar `
      + "instead (VECDSL_CLI_JAR)", "VECDSL_TOOLCHAIN_UNSUPPORTED");
  }
  let platform;
  try {
    platform = require(name);
  } catch (error) {
    if (error && error.code === "MODULE_NOT_FOUND" && String(error.message).includes(name)) {
      throw new ToolchainPackageError(`@vecdsl/toolchain is installed, but its platform package ${name} is not: it is `
        + "an optional dependency, so an install with --omit=optional (or --no-optional), a lockfile made on another "
        + `platform, or a copied node_modules leaves it out; run npm install ${name}@${VERSION}`,
      "VECDSL_TOOLCHAIN_MISSING", error);
    }
    throw error;
  }
  if (platform.VERSION !== VERSION) {
    throw new ToolchainPackageError(`${name} is version ${platform.VERSION}, @vecdsl/toolchain is ${VERSION}: install `
      + `the same version of both`, "VECDSL_TOOLCHAIN_VERSION");
  }
  return { name, platform };
}

/**
 * The command that starts `vecdsl serve` on the bundled runtime of this machine.
 * @param {{ cds?: boolean }} [options]
 * @returns {string[]}
 */
function serveCommand(options) {
  return load().platform.serveCommand(options);
}

/** What is installed for this machine, or null when nothing usable is (no exception). */
function resolve() {
  try {
    const { name, platform } = load();
    return {
      package: name,
      version: platform.VERSION,
      root: platform.root,
      java: platform.javaPath(),
      jar: platform.jarPath(),
      index: platform.indexDir(),
      manifest: platform.manifest,
    };
  } catch (error) {
    if (error instanceof ToolchainPackageError) return null;
    throw error;
  }
}

module.exports = { VERSION, PLATFORMS, ToolchainPackageError, packageName, serveCommand, resolve };
