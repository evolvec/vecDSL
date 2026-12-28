// The helpers of the Driver SPI (SPEC 9.1, D22): the counterparts of sdk_info, driver_features, driver_error and
// RuntimeRefusal of the Python core's vecdsl.spi, for the vendor drivers `@vecdsl/driver-<vendor>`.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import type { DriverFeatures, JsonValue, ResultKind, SdkInfo } from "./api.js";
import { CODES, makeError, type VdbcError } from "./errors.js";
import * as ir from "./ir.js";

/** Thrown by a driver's execute for a refusal the runtime raised at run time; the core reports VC003 with the runtime's
 * message (SPEC 9.4, rule 2). The runtime's own error is the `cause`. */
export class RuntimeRefusal extends Error {
  constructor(message?: string, options?: { cause?: unknown }) {
    super(message, options);
    this.name = "RuntimeRefusal";
  }
}

/** The installed version of an npm package, resolved from `from` (a file or folder; default the working folder), or
 * null when it is not installed. */
export function installedVersion(packageName: string, from?: string): string | null {
  const bases = [from ?? join(process.cwd(), "noop.js"), import.meta.url];
  for (const base of bases) {
    try {
      const require = createRequire(base);
      const path = require.resolve(`${packageName}/package.json`);
      const document = JSON.parse(readFileSync(path, "utf8")) as { version?: unknown };
      return typeof document.version === "string" ? document.version : null;
    } catch {
      continue;
    }
  }
  return null;
}

/** SdkInfo with the installed version of the npm package (null when it is not installed). */
export function sdkInfo(packageName: string, supported: string, from?: string): SdkInfo {
  return { package: packageName, installed: installedVersion(packageName, from), supported };
}

/** DriverFeatures of a 0.1 driver: transactions "none" (D6), streaming false (D7), async "native" (D4). */
export function driverFeatures(features: {
  readonly cancel: boolean;
  readonly timeout: "vendor" | "core";
  readonly windowedTotals: boolean;
  readonly sessionSettings?: readonly string[];
  readonly nativeScore?: boolean;
  readonly wideIntegers?: "none" | "fields" | "all";
}): DriverFeatures {
  return {
    transactions: "none", nativeScore: features.nativeScore ?? false, streaming: false, cancel: features.cancel,
    timeout: features.timeout, async: "native", windowedTotals: features.windowedTotals,
    sessionSettings: [...(features.sessionSettings ?? [])],
    ...(features.wideIntegers === undefined ? {} : { wideIntegers: features.wideIntegers }),
  };
}

/** The result kind of the IR node of a statement, by the table of SPEC 6.5 ("SKIPPED" for a connection statement,
 * "DONE" for a construct the table does not name). The core gives a plan this kind as plan.kind; a driver asks it for
 * each child of a BATCH plan (the `queries` of a BatchQuery, the `methods` of a Transaction, in plan.ir) to find the
 * ROWS items whose hits it adapts (D40). */
export function kindOf(node: Readonly<Record<string, JsonValue>>): ResultKind {
  return ir.kind(node as ir.Node);
}

/** A VDBC error of the class of code (SPEC 8.3, 11), source driver, with cause as its `cause`. */
export function driverError(code: string, message: string, cause?: unknown): VdbcError {
  if (!CODES.has(code)) throw new TypeError(`${code} is not a VDBC code (SPEC 8.2)`);
  return makeError(code, message, { source: "driver", cause });
}
