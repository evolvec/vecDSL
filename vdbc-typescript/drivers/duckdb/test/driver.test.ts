// Unit tests of @vecdsl/driver-duckdb: the SPI pieces on their own, then the driver end to end through the
// core with the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar). The extensions are loaded from
// VECDSL_DUCKDB_EXTENSIONS when it is set (a folder with v2.0.0/<platform>/vss.duckdb_extension and fts), else DuckDB
// installs them from extensions.duckdb.org on first use.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { SDK_PACKAGE, SESSION_SETTINGS, SUPPORTED, adapt, driver, installedVersion } from "@vecdsl/driver-duckdb";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdk = createRequire(join(PACKAGE, "package.json"))(SDK_PACKAGE) as {
  DuckDBInstance: { create(path: string): Promise<{ connect(): Promise<{ run(sql: string): Promise<unknown>;
    runAndReadAll(sql: string): Promise<{ getRows(): unknown[][] }>; closeSync(): void }>; closeSync(): void }> };
};

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "duckdb");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "@duckdb/node-api", installed: "2.0.0-r.1", supported: "2.0.0-r.1" });
    assert.equal(installedVersion(SDK_PACKAGE), SUPPORTED);
  });

  test("features: cancel and a vendor timeout through interrupt(), the session settings of wrap", () => {
    const features = driver.features();
    assert.equal(features.cancel, true);
    assert.equal(features.timeout, "vendor");
    assert.equal(features.transactions, "none");
    assert.equal(features.async, "native");
    assert.equal(features.nativeScore, false);
    assert.deepEqual(features.sessionSettings, [...SESSION_SETTINGS]);
  });

  test("accepts: vecdsl:duckdb:<path> only", () => {
    assert.equal(driver.accepts("vecdsl:duckdb::memory:"), true);
    assert.equal(driver.accepts("vecdsl:duckdb:./catalog.duckdb"), true);
    assert.equal(driver.accepts("vecdsl:duckdb:"), false);
    assert.equal(driver.accepts("vecdsl:lancedb:./data"), false);
  });

  test("translate: DuckDB's error types to VDBC codes, the message unchanged", () => {
    const cases: [string, string, boolean][] = [
      ["Catalog Error: Table with name items does not exist!", "VE003", false],
      ["Constraint Error: Duplicate key \"id: 1\" violates primary key constraint.", "VE002", false],
      ["Catalog Error: Table with name items already exists!", "VE002", false],
      ["Failed to query: connection disconnected", "VN001", true],
      ["Parser Error: syntax error at or near \"selec\"", "VE000", false],
    ];
    for (const [message, code, transient] of cases) {
      const failure = driver.translate(new Error(message));
      assert.equal(failure.code, code, message);
      assert.equal(failure.transient, transient, message);
      assert.equal(failure.vendorMessage, message);
    }
    assert.equal(driver.translate(new Error("Catalog Error: x does not exist")).vendorCode, "Catalog");
  });

  test("adapt: the key and score out of each row, vectors only when asked for, groups and BATCH items", () => {
    const collections = { items: { name: "items", keyField: "pk", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "items", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: 1, score: 0.5, title: "a", embedding: [1, 0] }]),
      [{ key: 1, score: 0.5, fields: { title: "a", embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ id: 1, score: 0.5, embedding: [1, 0] }]),
      [{ key: 1, score: 0.5, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Scroll", collection: "items" }, "ROWS"), [{ pk: 2, score: 9 }]),
      [{ key: 2, score: null, fields: { score: 9 } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "books", hits: [{ id: 3, score: 1 }] }]),
      [{ group: "books", hits: [{ key: 3, score: 1, fields: {} }] }]);
    const batch = { $type: "BatchQuery", queries: [scored, { $type: "Count", collection: "items" }] };
    assert.deepEqual(adapt(plan(batch, "BATCH"), [[{ id: 4, score: 0.1 }], 7]), [[{ key: 4, score: 0.1, fields: {} }], 7]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.equal(support.libraries.length, 1);
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslDuckdbRuntime.ts");
    assert.equal(library.source, sync.rendered("duckdb", "vecdslDuckdbRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    assert.equal(support.require!("@duckdb/node-api"), createRequire(join(PACKAGE, "package.json"))("@duckdb/node-api"));
  });
});

// A call stopped at its deadline inside a transaction whose ROLLBACK did not run (the
// race) leaves the connection usable for the next statement, and the transaction rolled back.
describe("a stopped call", () => {
  test("execute: a statement stopped at its deadline inside a transaction leaves no aborted transaction", async () => {
    const session = await driver.open("vecdsl:duckdb::memory:", {}, (name: string) => process.env[name]);
    const connection = session.client as { run(sql: string): Promise<unknown>; runAndReadAll(sql: string): Promise<{ getRows(): unknown[][] }> };
    const plan = { compiled: async () => {
      await connection.run("BEGIN TRANSACTION");
      await connection.run("CREATE TABLE stopped_inside (a INTEGER)");
      // interrupted at the deadline; the error leaves the transaction aborted, no ROLLBACK follows
      return connection.runAndReadAll("SELECT count(*) FROM range(100000000000) AS r(x)");
    } };
    const context = { timeoutMs: 200, signal: new AbortController().signal, env: (name: string) => process.env[name] };
    try {
      await assert.rejects(driver.execute(session, plan as never, {}, context as never), (e: unknown) => (e as { code?: string }).code === "VT000");
      const one = await connection.runAndReadAll("SELECT 1 AS one");
      assert.equal(Number(one.getRows()[0][0]), 1);
      const tables = await connection.runAndReadAll("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'stopped_inside'");
      assert.equal(Number(tables.getRows()[0][0]), 0);
    } finally {
      await driver.close(session);
    }
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options are VN000; a URL with a secret is VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect("vecdsl:duckdb::memory:", { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:duckdb::memory:", { driver, options: { password: "x" } }), { code: "VN002" });
  });

  test("execute: duckdb_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect("vecdsl:duckdb::memory:", { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("duckdb_demo"));
      const results = await (await prepared.execute()).results();
      const byLabel = new Map(results.map((r) => [r.label, r]));
      assert.equal(byLabel.get("seed")?.kind, "COUNT");
      const similar = byLabel.get("similar");
      assert.equal(similar?.kind, "ROWS");
      if (similar?.kind === "ROWS") {
        const hits = await similar.rows.fetchAll();
        assert.deepEqual(hits.map((h) => h.key), [1, 2, 4]);
        assert.equal(hits[0]?.keyField, "id");
        assert.equal(hits[0]?.score, 1);
      }
      const remaining = byLabel.get("remaining");
      assert.equal(remaining?.kind === "VALUE" ? remaining.value : null, 3);
      assert.equal(await connection.isValid(), true);
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
  });

  test("wrap: over the application's connection, the session steps reported, the client left open", async () => {
    const instance = await sdk.DuckDBInstance.create(":memory:");
    const client = await instance.connect();
    if (process.env.VECDSL_DUCKDB_EXTENSIONS) {
      await client.run(`SET extension_directory = '${process.env.VECDSL_DUCKDB_EXTENSIONS.replaceAll("'", "''")}'`);
    }
    try {
      await assert.rejects(vdbc.wrap({}, "duckdb", { driver }), { code: "VN004" });
      const connection = await vdbc.wrap(client, "duckdb", { driver });
      assert.equal(connection.unwrap(), client);
      const prepared = await connection.prepare(sample("duckdb_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      const seeded = await prepared.execute("seed");
      assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4 });
      await connection.close();
      const rows = (await client.runAndReadAll("SELECT count(*) FROM products")).getRows();
      assert.equal(Number(rows[0]?.[0]), 4);
    } finally {
      client.closeSync();
      instance.closeSync();
    }
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslDuckdbRuntime.ts")!;
  const rt = library.module as Record<"change", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("one query draws them in the transaction of the insert; a record that brings one writes nothing", async () => {
    const sent: string[] = [];
    let written: unknown = null;
    const runAndReadAll = async (sql: string, params: string[] = []): Promise<Args> => {
      sent.push(sql);
      written = sql === "write" ? JSON.parse(params[0]!) : written;
      return { columnCount: 1, getRows: () => (sql === "draw" ? [["7"], ["8"]] : [[2n]]) };
    };
    const client = { connection: { runAndReadAll, run: async (sql: string) => void sent.push(sql) } };
    const args = { sql: "write", counter: "insert_count", keys: { field: "id", sql: "draw" } };
    const result = await rt.change(client, { ...args, params: [[{ title: "a" }, { title: "b" }]] });
    assert.deepEqual(result, { insert_count: 2, generated_keys: [7, 8] });
    assert.deepEqual(written, [{ id: 7, title: "a" }, { id: 8, title: "b" }]);
    await assert.rejects(rt.change(client, { ...args, params: [[{ id: 1 }]] }), own);
    assert.deepEqual(sent, ["BEGIN TRANSACTION", "draw", "write", "COMMIT", "BEGIN TRANSACTION", "ROLLBACK"]);
  });
});
