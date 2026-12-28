// Unit tests of @vecdsl/driver-pgvector: the SPI pieces on their own, then the driver through the core
// with the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), and against a server when
// VECDSL_TEST_PGVECTOR_URL names one (for example postgresql://postgres@localhost:5432/vecdsl, with
// VECDSL_PGVECTOR_PASSWORD), the variables of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  DEFAULT_PASSWORD_ENV, SDK_PACKAGE, SESSION_SETTINGS, SUPPORTED, adapt, driver, inTildeRange, installedVersion,
} from "@vecdsl/driver-pgvector";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_PGVECTOR_URL ?? "";
const NEEDS_SERVER = SERVER === "" ? "set VECDSL_TEST_PGVECTOR_URL (and VECDSL_PGVECTOR_PASSWORD)" : false;
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
interface PgClient {
  query(text: string, values?: unknown[]): Promise<{ rows: Record<string, unknown>[] }>;
  connect(): Promise<void>;
  end(): Promise<void>;
  getTransactionStatus(): string | null;
}
const pg = sdkRequire(SDK_PACKAGE) as {
  Client: new (config: Record<string, unknown>) => PgClient;
  Pool: new (config: Record<string, unknown>) => { end(): Promise<void>; totalCount: number; idleCount: number; query(text: string): Promise<unknown> };
};
/** The server's parameters one by one: node-postgres lets a connectionString override an explicit password. */
const config = (): Record<string, unknown> => {
  const url = new URL(SERVER);
  return { host: url.hostname, port: Number(url.port || 5432), user: decodeURIComponent(url.username || "postgres"),
    database: decodeURIComponent(url.pathname.slice(1)), password: process.env.VECDSL_PGVECTOR_PASSWORD };
};
const env = (name: string): string | undefined => process.env[name];

after(async () => {
  await BRIDGE.shutdown();
});

/** A plan whose generated function is a given call of the runtime (the driver's execute on its own). */
function plan(call: (rt: Record<string, (...args: unknown[]) => Promise<unknown>>, client: unknown) => Promise<unknown>) {
  const rt = driver.runtime!().libraries[0]!.module as Record<string, (...args: unknown[]) => Promise<unknown>>;
  return {
    index: 0, label: "slow", construct: "Raw", kind: "DONE" as vdbc.ResultKind, ir: { $type: "Raw" }, collections: {},
    parameters: [], provenance: [], compiled: (client: unknown) => call(rt, client),
  };
}

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "pgvector");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "pg", installed: installedVersion(SDK_PACKAGE), supported: "~8.23.1" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
    assert.equal(inTildeRange("8.22.0", SUPPORTED), false);
    assert.equal(inTildeRange("8.24.0", SUPPORTED), false);
  });

  test("features: cancel, a vendor timeout, the session setting of wrap", () => {
    const features = driver.features();
    assert.equal(features.cancel, true);
    assert.equal(features.timeout, "vendor");
    assert.equal(features.transactions, "none");
    assert.equal(features.async, "native");
    assert.deepEqual(features.sessionSettings, [...SESSION_SETTINGS]);
    assert.deepEqual([...SESSION_SETTINGS], ["extension vector"]);
  });

  test("accepts: vecdsl:pgvector:postgresql:// and postgres:// only", () => {
    assert.equal(driver.accepts("vecdsl:pgvector:postgresql://postgres@localhost:5432/vecdsl"), true);
    assert.equal(driver.accepts("vecdsl:pgvector:postgres://u@h/db"), true);
    assert.equal(driver.accepts("vecdsl:pgvector:mysql://u@h/db"), false);
    assert.equal(driver.accepts("vecdsl:qdrant:http://localhost:6333"), false);
  });

  test("translate: by SQLSTATE, then node-postgres's connection errors, the message unchanged", () => {
    const database = (code: string, message: string) => Object.assign(new Error(message), { code, severity: "ERROR" });
    const cases: [unknown, string, boolean, string][] = [
      [database("42P01", "relation \"items\" does not exist"), "VE003", false, "42P01"],
      [database("23505", "duplicate key value violates unique constraint \"items_pkey\""), "VE002", false, "23505"],
      [database("40P01", "deadlock detected"), "VE001", true, "40P01"],
      [database("57P01", "terminating connection due to administrator command"), "VN001", true, "57P01"],
      [database("57014", "canceling statement due to user request"), "VE000", false, "57014"],
      [database("42601", "syntax error at or near \"selec\""), "VE000", false, "42601"],
      [Object.assign(new Error("connect ECONNREFUSED 127.0.0.1:9"), { code: "ECONNREFUSED" }), "VN000", true, "ECONNREFUSED"],
      [new Error("Connection terminated unexpectedly"), "VN001", true, "Error"],
      [new Error("Connection terminated due to connection timeout"), "VT001", true, "Error"],
      [new Error("SASL: SCRAM-SERVER-FIRST-MESSAGE: client password must be a string"), "VN000", true, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.equal(failure.code, code, String(error));
      assert.equal(failure.transient, transient, String(error));
      assert.equal(failure.vendorCode, vendorCode, String(error));
      assert.equal(failure.vendorMessage, (error as Error).message);
    }
  });

  test("adapt: the key field and score out of each row, vectors only when asked for, groups and BATCH items", () => {
    const collections = { items: { name: "items", keyField: "pk", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const p = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [], compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "items", $norm: { score: {} } };
    assert.deepEqual(adapt(p(scored, "ROWS"), [{ pk: 1, score: 0.5, title: "a" }]), [{ key: 1, score: 0.5, fields: { title: "a" } }]);
    assert.deepEqual(adapt(p({ ...scored, withVectors: true }, "ROWS"), [{ pk: 1, score: 0.5, embedding: [1, 0] }]),
      [{ key: 1, score: 0.5, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(p({ $type: "Scroll", collection: "items" }, "ROWS"), [{ pk: 2, score: 9 }]), [{ key: 2, score: null, fields: { score: 9 } }]);
    const batch = { $type: "BatchQuery", queries: [scored, { $type: "Count", collection: "items" }] };
    assert.deepEqual(adapt(p(batch, "BATCH"), [[{ pk: 4, score: 0.1 }], 7]), [[{ key: 4, score: 0.1, fields: {} }], 7]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslPgvectorRuntime.ts");
    assert.equal(library.source, sync.rendered("pgvector", "vecdslPgvectorRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options VN000, a password in the URL or the options VN002 (the core), another scheme VN000", async () => {
    await assert.rejects(vdbc.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/db", { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:pgvector:postgresql://u:secret@127.0.0.1:9/db", { driver }), { code: "VN002" });
    await assert.rejects(vdbc.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/db", { driver, options: { password: "x" } }), { code: "VN002" });
    await assert.rejects(vdbc.connect("vecdsl:pgvector:mysql://u@127.0.0.1:9/db", { driver }), { code: "VN000" });
  });

  test("connect: a refused connection is VN000 with the vendor's error as the cause", async () => {
    await assert.rejects(vdbc.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/db", { driver, env: () => undefined }), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VN000");
      assert.equal(error.transient, true);
      assert.ok(error.cause instanceof Error);
      return true;
    });
    assert.equal(DEFAULT_PASSWORD_ENV, "VECDSL_PGVECTOR_PASSWORD");
  });
});

describe("the driver against a server", { skip: NEEDS_JAR || NEEDS_SERVER }, () => {
  test("execute: pgvector_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:pgvector:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("pgvector_demo"));
      const results = await (await prepared.execute()).results();
      const byLabel = new Map(results.map((r) => [r.label, r]));
      const similar = byLabel.get("similar");
      if (similar?.kind === "ROWS") {
        const hits = await similar.rows.fetchAll();
        assert.deepEqual(hits.map((h) => h.key), [1, 2, 4]);
        assert.deepEqual(hits.map((h) => h.score), [1, 0.977841, 0.754831]);
      } else {
        assert.fail("similar is not ROWS");
      }
      const remaining = byLabel.get("remaining");
      assert.equal(remaining?.kind === "VALUE" ? remaining.value : null, 3);
      await prepared.execute("dropOld");
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
  });

  test("passwordEnv names the variable the password comes from, through the connection's resolver", async () => {
    const password = process.env.VECDSL_PGVECTOR_PASSWORD;
    const connection = await vdbc.connect(`vecdsl:pgvector:${SERVER}`, { driver, options: { passwordEnv: "VDBC_TEST_PG_PASSWORD" },
      env: (name) => (name === "VDBC_TEST_PG_PASSWORD" ? password : undefined) });
    assert.equal(await connection.isValid(), true);
    await connection.close();
  });

  test("wrap: a pg.Client, the extension reported only when wrap created it, the client left open", async () => {
    await assert.rejects(vdbc.wrap({}, "pgvector", { driver }), { code: "VN004" });
    const client = new pg.Client(config());
    await client.connect();
    try {
      const wrapped = await vdbc.wrap(client, "pgvector", { driver, toolchain: { jar: JAR as string } });
      assert.equal(wrapped.unwrap(), client);
      assert.deepEqual([...(wrapped as unknown as { session: vdbc.Session }).session.settings], []);
      const prepared = await wrapped.prepare(sample("pgvector_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      const seeded = await prepared.execute("seed");
      assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4 });
      await wrapped.close();
      assert.equal(Number((await client.query("SELECT count(*) AS n FROM products")).rows[0]?.n), 4);
      await client.query("DROP TABLE products");
      await client.query("BEGIN");
      await assert.rejects(vdbc.wrap(client, "pgvector", { driver }), { code: "VN000" });
      await client.query("ROLLBACK");
    } finally {
      await client.end();
    }
  });

  test("wrap: a pg.Pool, one client checked out and released by close()", async () => {
    const pool = new pg.Pool({ ...config(), max: 2 });
    try {
      const wrapped = await vdbc.wrap(pool, "pgvector", { driver, toolchain: { jar: JAR as string } });
      assert.equal(wrapped.unwrap(), pool);
      assert.equal(await wrapped.isValid(), true);
      const prepared = await wrapped.prepare(sample("pgvector_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      await prepared.execute("seed");
      await prepared.execute("dropOld");
      assert.equal(pool.totalCount - pool.idleCount, 1);
      await wrapped.close();
      assert.equal(pool.totalCount - pool.idleCount, 0);
      await pool.query("SELECT 1");
    } finally {
      await pool.end();
    }
  });

  test("timeout: VT000 at the deadline, the query stopped on the server, the connection idle and usable after", async () => {
    const session = await driver.open(`vecdsl:pgvector:${SERVER}`, {}, env);
    try {
      const controller = new AbortController();
      const started = performance.now();
      await assert.rejects(driver.execute(session, plan((rt, c) => rt.query!(c, { sql: "SELECT to_json(pg_sleep(5))" })), {},
        { timeoutMs: 200, nativeScore: false, signal: controller.signal, env }), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VT000");
        assert.equal((error.cause as { code?: string }).code, "57014");
        return true;
      });
      assert.ok(performance.now() - started < 2000, "the server stopped the query");
      const primary = session.client as PgClient;
      assert.equal(primary.getTransactionStatus(), "I");
      assert.equal((await primary.query("SELECT current_setting('statement_timeout') AS v")).rows[0]?.v, "0");
      assert.equal((await primary.query("SELECT 42 AS v")).rows[0]?.v, 42);
    } finally {
      await driver.close(session);
    }
  });

  test("cancel: a call of many queries is stopped at the next one, rolled back, the connection idle after", async () => {
    const session = await driver.open(`vecdsl:pgvector:${SERVER}`, {}, env);
    try {
      const primary = session.client as PgClient;
      await primary.query("CREATE TEMP TABLE IF NOT EXISTS an_cancel (n int)");
      const steps = Array.from({ length: 300 }, (_, i) => ({ sql: "INSERT INTO an_cancel SELECT $1::int FROM pg_sleep(0.01)", params: [i] }));
      const controller = new AbortController();
      setTimeout(() => controller.abort(), 300);
      const started = performance.now();
      await assert.rejects(driver.execute(session, plan((rt, c) => rt.execute!(c, { steps })), {},
        { timeoutMs: null, nativeScore: false, signal: controller.signal, env }), (error: unknown) => {
        assert.equal((error as { code?: string }).code, "57014");
        return true;
      });
      assert.ok(performance.now() - started < 2500, "stopped well before the 3 s the steps take");
      assert.equal(primary.getTransactionStatus(), "I");
      assert.equal(Number((await primary.query("SELECT count(*) AS n FROM an_cancel")).rows[0]?.n), 0, "rolled back");
    } finally {
      await driver.close(session);
    }
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslPgvectorRuntime.ts")!;
  const rt = library.module as Record<"insert", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("one query draws them in the transaction of the insert; a record that brings one writes nothing", async () => {
    const sent: [string, unknown[]][] = [];
    const query = async (first: string | { text: string; values?: unknown[] }, values?: unknown[]): Promise<Args> => {
      const [sql, params] = typeof first === "string" ? [first, values ?? []] : [first.text, first.values ?? values ?? []];
      sent.push([sql, params.map((param) => (typeof param === "string" && param.startsWith("[") ? JSON.parse(param) : param))]);
      const rows = sql === "draw" ? [{ v: 7 }, { v: 8 }] : sql === "write" ? [{ v: { insert_count: 2 } }] : [];
      return { rows, fields: rows.length > 0 ? [{ name: "v" }] : [] };
    };
    const client = { connection: async () => ({ query }) };
    const args = { sql: "write", keys: { field: "id", sql: "draw" } };
    const result = await rt.insert(client, { ...args, params: [[{ title: "a" }, { title: "b" }]] });
    assert.deepEqual(result, { insert_count: 2, generated_keys: [7, 8] });
    assert.deepEqual(sent, [["BEGIN", []], ["draw", ["2"]], ["write", [[{ id: 7, title: "a" }, { id: 8, title: "b" }]]], ["COMMIT", []]]);
    await assert.rejects(rt.insert(client, { ...args, params: [[{ id: 1 }]] }), own);
    assert.deepEqual(sent.slice(4).map(([sql]) => sql), ["BEGIN", "ROLLBACK"]);
  });
});
