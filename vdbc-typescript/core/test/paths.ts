// Paths the tests share: the package, the repository, the toolchain jar.
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** vdbc-typescript/core */
export const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
/** the repository */
export const ROOT = resolve(PACKAGE, "../..");
export const FAKE_SERVE = join(PACKAGE, "test", "fixtures", "fake-serve.mjs");
export const SAMPLES = join(ROOT, "org.ftn.vecDSL.tests", "samples");

/** The vecdsl-cli jar: VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar of the repository; null when neither exists. */
export function jarPath(): string | null {
  const configured = process.env.VECDSL_CLI_JAR;
  const candidate = configured ? resolve(configured) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
  return existsSync(candidate) ? candidate : null;
}

export const JAR = jarPath();
export const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
