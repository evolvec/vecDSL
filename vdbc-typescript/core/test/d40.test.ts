// D40: the SPI gives a driver the kind of each child of a BATCH plan (kindOf of @vecdsl/driver, the
// counterpart of vecdsl.spi.kind_of), so that no driver reaches @vecdsl/driver/internal; and the core refuses a
// driver whose declared VDBC version or vecDSL range is not its own (SPEC 5, item 10).
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, test } from "node:test";
import type * as Declared from "../../../vdbc/api/typescript/vdbc.js";
import * as vdbc from "@vecdsl/driver";
import { ir } from "@vecdsl/driver/internal";
import { ROOT } from "./paths.js";

type Assignable<A, B> = [A] extends [B] ? true : false;

// the contract: kindOf is declared in vdbc.d.ts as the implementation exports it (both directions)
export const functionkindOf: typeof Declared.kindOf = vdbc.kindOf;
export const reversekindOf: Assignable<typeof Declared.kindOf, typeof vdbc.kindOf> = true;

describe("kindOf, the kind of a child of a BATCH plan", () => {
  test("answers the table of SPEC 6.5 for every construct the core knows", () => {
    for (const [kind, classes] of Object.entries(ir.KINDS)) {
      for (const cls of classes) assert.equal(vdbc.kindOf({ $type: cls }), kind, cls);
    }
    assert.equal(vdbc.kindOf({ $type: "Create", definition: { $type: "Connection", name: "c" } }), "SKIPPED");
    assert.equal(vdbc.kindOf({ $type: "Create", definition: { $type: "Collection" } }), "DONE");
    assert.equal(vdbc.kindOf({ $type: "NoSuchConstruct" }), "DONE");
  });

  test("gives the children of a BatchQuery and of a Transaction the kinds the core gives them", () => {
    const batch = { $type: "BatchQuery", queries: [{ $type: "VectorSearch" }, { $type: "Count" }, { $type: "GetById" }] };
    const transaction = { $type: "Transaction", methods: [{ $type: "Insert" }, { $type: "Scroll" }] };
    assert.equal(vdbc.kindOf(batch), "BATCH");
    assert.equal(vdbc.kindOf(transaction), "BATCH");
    assert.deepEqual(batch.queries.map((child) => vdbc.kindOf(child)), ["ROWS", "VALUE", "ROWS"]);
    assert.deepEqual(transaction.methods.map((child) => vdbc.kindOf(child)), ["COUNT", "ROWS"]);
  });
});

describe("the drivers of the repository use the SPI, not the core's internals", () => {
  test("no source file of a TypeScript driver imports @vecdsl/driver/internal", () => {
    const drivers = join(ROOT, "vdbc-typescript", "drivers");
    const offenders: string[] = [];
    const walk = (dir: string): void => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) walk(path);
        else if (name.endsWith(".ts") && readFileSync(path, "utf8").includes("@vecdsl/driver/internal")) offenders.push(path);
      }
    };
    for (const vendor of existsSync(drivers) ? readdirSync(drivers) : []) {
      const src = join(drivers, vendor, "src");
      if (existsSync(src)) walk(src);
    }
    assert.deepEqual(offenders, []);
  });
});

function declaring(vdbcVersion: string, vecdslRange: string): vdbc.CoreVendorDriver {
  return {
    descriptor: () => ({
      vendor: "pinecone", driverVersion: "0.0.0-test", vdbcVersion, vecdslRange,
      sdk: vdbc.sdkInfo("@pinecone-database/pinecone", ">=6.0.0 <7.0.0"), conformance: "VDBC Execute",
    }),
    features: () => vdbc.driverFeatures({ cancel: false, timeout: "core", windowedTotals: true }),
    accepts: (url) => url.startsWith("vecdsl:pinecone:"),
    open: async () => ({ owned: true, client: {}, runtimeClient: {}, settings: [] }),
    wrap: async (client) => ({ owned: false, client, runtimeClient: client, settings: [] }),
    execute: async () => null,
    translate: (error) => ({ code: "VE000", transient: false, vendorCode: null, vendorMessage: String(error) }),
    isValid: async () => true,
    serverVersion: async () => null,
    close: async () => undefined,
  };
}

describe("the versions a driver declares", () => {
  test("a driver of another VDBC version is refused with VI000", () => {
    assert.throws(() => vdbc.registerDriver(declaring("0.2", ">=1.0,<2.0")),
      (error: unknown) => error instanceof vdbc.InternalError && error.code === "VI000" && /implements VDBC 0\.2/.test(error.message));
  });

  test("a driver whose vecDSL range excludes the core's is refused with VI000", () => {
    assert.throws(() => vdbc.registerDriver(declaring("0.1", ">=2.0,<3.0")),
      (error: unknown) => error instanceof vdbc.InternalError && error.code === "VI000");
  });

  test("a driver that declares the core's versions registers", () => {
    vdbc.registerDriver(declaring("0.1", ">=1.0,<2.0"));
    try {
      assert.ok(vdbc.drivers().some((driver) => driver.vendor() === "pinecone"));
    } finally {
      vdbc._unregisterDriver("pinecone");
    }
  });
});
