// Paths the tests share: the package, the repository, the toolchain jar, the DuckDB driver.
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** vdbc-typescript/tag */
export const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
/** the repository */
export const ROOT = resolve(PACKAGE, "../..");

/** The vecdsl-cli jar: VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar of the repository; null when neither exists. */
export function jarPath(): string | null {
  const configured = process.env.VECDSL_CLI_JAR;
  const candidate = configured ? resolve(configured) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
  return existsSync(candidate) ? candidate : null;
}

export const JAR = jarPath();
export const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;

/** The golden positions file (vecdsl-lint/fixtures/tag), shared with vecdsl-lint's Python port. */
export const POSITIONS = join(ROOT, "vecdsl-lint", "fixtures", "tag", "positions.json");

/** @vecdsl/driver-duckdb, built in its folder (npm ci, build). */
export const DUCKDB_DRIVER = join(ROOT, "vdbc-typescript", "drivers", "duckdb", "dist", "index.js");
export const NEEDS_DUCKDB = JAR === null ? NEEDS_JAR
  : existsSync(DUCKDB_DRIVER) ? false
  : "@vecdsl/driver-duckdb is not built here: run npm ci and npm run build in "
    + "vdbc-typescript/drivers/duckdb";
