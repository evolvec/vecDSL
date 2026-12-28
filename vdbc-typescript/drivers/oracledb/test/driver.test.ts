// Unit tests of @vecdsl/driver-oracledb: the SPI pieces on their own (descriptor, features, the URL forms,
// translate by ORA- and NJS- code, the hit shapes, the shipped runtime), the statement timeout and cancel on a fake
// connection (a break stops the call with ORA-01013 and the call is rolled back), tck_order through the core on the fake,
// the connect errors that need no server (a closed port), and, when VECDSL_TEST_ORACLEDB_URL names a server (for example
// 127.0.0.1:1521/FREEPDB1, the compose file's, with VECDSL_ORACLEDB_PASSWORD), the driver through the core with the
// toolchain (VECDSL_CLI_JAR, else the repository's jar): connect, server version, isValid and close, wrap, an ORA- code
// through the runtime, the demo end to end. The fake is the counterpart of the Python driver's fake_oracle.py: it records
// statements, raises ORA-00942 for a table it does not hold and models a break of a running call.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { DEFAULT_PASSWORD_ENV, SDK_PACKAGE, SUPPORTED, driver } from "@vecdsl/driver-oracledb";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_ORACLEDB_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_ORACLEDB_URL (and VECDSL_ORACLEDB_PASSWORD)" : false);
const SECRET = "Fake-Oracle-pw-2026";
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type OracleModule = { getConnection(attributes: Record<string, unknown>): Promise<unknown>; Connection: { prototype: object }; DB_TYPE_CLOB: unknown };
const oracledb = sdkRequire(SDK_PACKAGE) as OracleModule;
const realGetConnection = oracledb.getConnection;
const resolver = (values: Record<string, string>) => (name: string): string | undefined => values[name];
const KEY = resolver({ [DEFAULT_PASSWORD_ENV]: SECRET });
/** The compiled runtime the driver hands the core (the package exports the driver and literal constants only, D38). */
const runtime = (): unknown => driver.runtime!().libraries[0]!.module;
/** The hit shapes of a raw result, through driver.execute with a plan whose compiled method returns it. */
async function adapt(made: ReturnType<typeof plan>, raw: unknown): Promise<unknown> {
  return driver.execute({ owned: false, client: null, runtimeClient: {}, settings: [] }, { ...made, compiled: async () => raw }, {},
    context(null));
}

after(async () => {
  oracledb.getConnection = realGetConnection;
  await BRIDGE.shutdown();
});

/** An error as node-oracledb raises it for an ORA- code (code, errorNum, the message with the code in front). */
function ora(number: number, text: string): Error {
  const code = `ORA-${String(number).padStart(5, "0")}`;
  return Object.assign(new Error(`${code}: ${text}`), { code, errorNum: number, offset: 0 });
}

/** A node-oracledb error of the driver itself (NJS-nnn). */
function njs(number: number, text: string): Error {
  return Object.assign(new Error(`NJS-${String(number).padStart(3, "0")}: ${text}`), { code: `NJS-${String(number).padStart(3, "0")}` });
}

/** A stand-in for node-oracledb's thin connection: an instance of oracledb.Connection (for wrap's check) whose methods are
 * its own. It is not an SQL engine: it knows the tables created and dropped by name, answers queries with no rows, and a
 * statement that names SLOW runs until breakExecution() stops it with ORA-01013. */
class FakeConnection {
  callTimeout: number | undefined = 0;
  tables = new Set<string>();
  statements: string[] = [];
  binds: unknown[][] = [];
  commits = 0;
  rollbacks = 0;
  breaks = 0;
  closed = false;
  pending = false;
  private wake: (() => void) | null = null;

  static create(): FakeConnection & object {
    const fake = new FakeConnection();
    const own: Record<string, PropertyDescriptor> = Object.fromEntries(
      Object.entries(Object.getOwnPropertyDescriptors(FakeConnection.prototype)).filter(([name]) => name !== "constructor"));
    return Object.setPrototypeOf(fake, Object.create(oracledb.Connection.prototype, own)) as FakeConnection;
  }

  get transactionInProgress(): boolean {
    return this.pending;
  }

  get oracleServerVersionString(): string {
    return "23.26.3.0.0";
  }

  get connectString(): string {
    return "127.0.0.1:1521/FREEPDB1";
  }

  get user(): string {
    return "VECDSL";
  }

  async execute(sql: string, binds: unknown[] = []): Promise<{ rows?: unknown[][]; rowsAffected?: number }> {
    if (this.closed) throw njs(3, "invalid or closed connection");
    this.statements.push(sql);
    this.binds.push(binds);
    const text = sql.trimStart();
    if (/\bSLOW\b/.test(text)) {
      this.pending = true;
      await new Promise<void>((done) => { this.wake = done; });
      throw ora(1013, "user requested cancel of current operation");
    }
    const dropped = /^DROP TABLE (?:IF EXISTS )?"([^"]+)"/.exec(text);
    if (dropped) {
      this.tables.delete(dropped[1] as string);
      return { rowsAffected: 0 };
    }
    const created = /^CREATE TABLE (?:IF NOT EXISTS )?"([^"]+)"/.exec(text);
    if (created) {
      this.tables.add(created[1] as string);
      return { rowsAffected: 0 };
    }
    for (const match of text.matchAll(/\b(?:FROM|INTO|UPDATE)\s+"([^"]+)"/g)) {
      if (!this.tables.has(match[1] as string)) throw ora(942, "table or view does not exist");
    }
    if (/^(?:SELECT|WITH)\b/i.test(text)) return { rows: [] };
    this.pending = true;
    return { rowsAffected: 1 };
  }

  async commit(): Promise<void> {
    this.commits++;
    this.pending = false;
  }

  async rollback(): Promise<void> {
    this.rollbacks++;
    this.pending = false;
  }

  async breakExecution(): Promise<void> {
    this.breaks++;
    const wake = this.wake;
    this.wake = null;
    wake?.();
  }

  isHealthy(): boolean {
    return !this.closed;
  }

  async ping(): Promise<void> {
    if (this.closed) throw njs(3, "invalid or closed connection");
  }

  async close(): Promise<void> {
    this.closed = true;
  }
}

function fakeConnections(): FakeConnection[] {
  const made: FakeConnection[] = [];
  oracledb.getConnection = async (attributes: Record<string, unknown>) => {
    assert.equal(attributes.password, SECRET, "the password comes from the resolver");
    const fake = FakeConnection.create();
    made.push(fake);
    return fake;
  };
  return made;
}

const plan = (compiled: (client: unknown) => Promise<unknown>, kind: vdbc.ResultKind = "VALUE", ir: vdbc.JsonValue = {}) => ({
  index: 0, label: "s", construct: "Count", kind, ir, collections: {}, parameters: [], provenance: [],
  compiled: async (client: unknown) => compiled(client),
});
const context = (timeoutMs: number | null, signal = new AbortController().signal) => ({ timeoutMs, nativeScore: false, signal, env: () => undefined });

function program(name: string): string {
  const text = readFileSync(join(ROOT, "vdbc-tck", "tcklib", "execute.py"), "utf8").replace(/\r\n/g, "\n");
  const found = new RegExp(`^ {4}"${name}": r"""([\\s\\S]*?)"""`, "m").exec(text);
  if (found === null) throw new Error(`no ${name} in tcklib/execute.py`);
  return found[1] as string;
}

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "oracledb");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "oracledb", installed: sdkRequire("oracledb/package.json").version, supported: "~26.0.0" });
    assert.equal(SUPPORTED, "~26.0.0");
    assert.match(String(descriptor.sdk.installed), /^26\.0\.\d+$/);
  });

  test("features: as the Python driver, cancel through a break, the vendor's timeout, no windowed totals", () => {
    const features = driver.features();
    assert.equal(features.cancel, true);
    assert.equal(features.timeout, "vendor");
    assert.equal(features.transactions, "none");
    assert.equal(features.windowedTotals, false);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts and the URL forms: user information VN000, a password in it VN002, anything but host:port/service VN000", async () => {
    assert.equal(driver.accepts("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1"), true);
    assert.equal(driver.accepts("vecdsl:oracledb:oracle://127.0.0.1:1521/FREEPDB1"), false);
    assert.equal(driver.accepts("vecdsl:oracledb:"), false);
    const made = fakeConnections();
    try {
      for (const part of ["127.0.0.1:1521/FREEPDB1", "[::1]:1521/FREEPDB1", "db.example.org:1521/FREEPDB1"]) {
        await driver.close(await driver.open(`vecdsl:oracledb:${part}`, {}, KEY));
      }
      assert.equal(made.length, 3);
      for (const [part, code, phrase] of [["vecdsl/pw@127.0.0.1:1521/FREEPDB1", "VN002", /password in its user information/],
        ["vecdsl:pw@127.0.0.1:1521/FREEPDB1", "VN002", /passwordEnv/], ["vecdsl@127.0.0.1:1521/FREEPDB1", "VN000", /option user/],
        ["127.0.0.1/FREEPDB1", "VN000", /host>:<port>\/<service>/], ["127.0.0.1:1521", "VN000", /not an Oracle URL/],
        ["127.0.0.1:1521/FREEPDB1?x=1", "VN000", /not an Oracle URL/]] as const) {
        await assert.rejects(driver.open(`vecdsl:oracledb:${part}`, {}, KEY),
          (error: vdbc.VdbcError) => error.code === code && phrase.test(error.message), part);
      }
      assert.equal(made.length, 3, "a refused URL opens no connection");
    } finally {
      oracledb.getConnection = realGetConnection;
    }
  });

  test("translate: ORA- codes as the Python driver, node-oracledb's NJS- codes, other errors", () => {
    const cases: [unknown, string, boolean, string][] = [
      [ora(942, "table or view does not exist"), "VE003", false, "ORA-00942"],
      [ora(904, "\"X\": invalid identifier"), "VE003", false, "ORA-00904"],
      [ora(955, "name is already used by an existing object"), "VE002", false, "ORA-00955"],
      [ora(1, "unique constraint (VECDSL.SYS_C) violated"), "VE002", false, "ORA-00001"],
      [ora(1013, "user requested cancel of current operation"), "VT000", true, "ORA-01013"],
      [ora(1017, "invalid credential or not authorized; logon denied"), "VN000", true, "ORA-01017"],
      [ora(12514, "listener does not currently know of service"), "VN000", true, "ORA-12514"],
      [ora(3113, "end-of-file on communication channel"), "VN001", true, "ORA-03113"],
      [ora(60, "deadlock detected"), "VE001", true, "ORA-00060"],
      [ora(29859, "error occurred in the execution of ODCIINDEXINSERT routine"), "VE000", false, "ORA-29859"],
      [njs(123, "call timeout of 100 ms exceeded"), "VT000", true, "NJS-123"],
      [njs(500, "connection to the Oracle Database was broken"), "VN001", true, "NJS-500"],
      [njs(3, "invalid or closed connection"), "VN001", true, "NJS-003"],
      [njs(511, "connection to listener at host 127.0.0.1 port 9 was refused"), "VN000", true, "NJS-511"],
      [njs(510, "connection to host 10.0.0.1 port 1521 timed out"), "VT001", true, "NJS-510"],
      [njs(530, "host not found"), "VN000", true, "NJS-530"],
      [new Error("not an Oracle error"), "VE000", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const translated = driver.translate(error);
      assert.equal(translated.code, code, String(error));
      assert.equal(translated.transient, transient, String(error));
      assert.equal(translated.vendorCode, vendorCode, String(error));
      assert.equal(translated.vendorMessage, (error as Error).message);
    }
    const wrapped = new Error("outer", { cause: ora(942, "table or view does not exist") });
    assert.equal(driver.translate(wrapped).vendorCode, "ORA-00942", "the first Oracle error in the cause chain");
  });

  test("adapt: the key column, score and highlight out of each row; vectors only when asked for", async () => {
    const collections = { books: { name: "books", keyField: "isbn", keyType: "string", vectorFields: { embedding: { metric: "cosine" } } } };
    const make = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({ ...plan(async () => null, kind, ir), collections });
    const scored = { $type: "VectorSearch", collection: "books", $norm: { score: {} } };
    assert.deepEqual(await adapt(make(scored, "ROWS"), [{ isbn: "a", score: 0.5, title: "t" }]), [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(await adapt(make({ ...scored, highlighted: ["title"] }, "ROWS"), [{ isbn: "a", score: 1, highlight: { title: ["x"] } }]),
      [{ key: "a", score: 1, fields: {}, highlight: { title: ["x"] } }]);
    assert.deepEqual(await adapt(make(scored, "ROWS"), [{ isbn: "a", score: 1, highlight: "kept" }]),
      [{ key: "a", score: 1, fields: { highlight: "kept" } }], "highlight is a field when the statement asks for none");
    assert.deepEqual(await adapt(make({ ...scored, withVectors: true }, "ROWS"), [{ isbn: "a", score: 1, embedding: [1, 0] }]),
      [{ key: "a", score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(await adapt(make({ $type: "Get", collection: "books" }, "ROWS"), [{ isbn: "b", title: "u" }]),
      [{ key: "b", score: null, fields: { title: "u" } }]);
    assert.deepEqual(await adapt(make({ $type: "Get", collection: "books" }, "ROWS"), [{ id: 3, title: "u" }]),
      [{ key: 3, score: null, fields: { title: "u" } }], "without the key column: id (as Python)");
    assert.deepEqual(await adapt(make(scored, "ROWS"), { hits: [{ isbn: "c", score: 1 }], total: 1 }),
      { hits: [{ key: "c", score: 1, fields: {} }], total: 1 });
    assert.deepEqual(await adapt(make(scored, "ROWS"), [{ group: "g", hits: [{ isbn: "d", score: 1 }] }]),
      [{ group: "g", hits: [{ key: "d", score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime is the generated one, and its compiled module the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.deepEqual(support.libraries.map((l) => l.file), ["vecdslOracledbRuntime.ts"]);
    assert.equal(support.libraries[0]!.source, sync.rendered("oracledb", "vecdslOracledbRuntime.ts"));
    assert.equal(typeof (support.libraries[0]!.module as { query?: unknown }).query, "function");
    assert.equal(support.require!(SDK_PACKAGE), oracledb);
  });
});

describe("the driver on a fake connection", () => {
  test("open: the password through the resolver, the connection opened at connect with the call timeout of the option", async () => {
    const made = fakeConnections();
    try {
      const session = await driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", { timeoutSeconds: 5 }, KEY);
      assert.equal(made.length, 1);
      assert.equal(made[0]!.callTimeout, 5000);
      assert.equal(await driver.serverVersion(session), "23.26.3.0.0");
      assert.equal(await driver.isValid(session), true);
      await driver.close(session);
      assert.equal(made[0]!.closed, true);
      assert.equal(await driver.isValid(session), false);
      await assert.rejects(driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", {}, resolver({})),
        (error: vdbc.VdbcError) => error.code === "VN000" && /VECDSL_ORACLEDB_PASSWORD is not set/.test(error.message)
          && !error.message.includes(SECRET));
      await assert.rejects(driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", { unknown: 1 }, KEY), { code: "VN000" });
      await assert.rejects(driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", { timeoutSeconds: "x" }, KEY), { code: "VN000" });
    } finally {
      oracledb.getConnection = realGetConnection;
    }
  });

  test("the statement timeout and cancel break the call (ORA-01013) and the call is rolled back", async () => {
    const rt = runtime() as { query(client: unknown, args: { sql: string }): Promise<unknown> };
    const made = fakeConnections();
    const session = await driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", {}, KEY);
    oracledb.getConnection = realGetConnection;
    const fake = made[0]!;
    const slow = plan((client) => rt.query(client, { sql: "SELECT SLOW FROM DUAL" }));
    const started = Date.now();
    await assert.rejects(driver.execute(session, slow, {}, context(200)), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VT000");
      assert.match(error.message, /exceeded its timeout of 200 ms \(Oracle: ORA-01013\)/);
      return true;
    });
    assert.ok(Date.now() - started < 3000);
    assert.equal(fake.breaks, 1);
    assert.ok(fake.rollbacks >= 1);
    assert.equal(fake.transactionInProgress, false);
    const controller = new AbortController();
    setTimeout(() => controller.abort(), 200);
    await assert.rejects(driver.execute(session, slow, {}, context(null, controller.signal)), (error: Error) => {
      const translated = driver.translate(error);
      assert.equal(translated.vendorCode, "ORA-01013");
      assert.equal(translated.code, "VT000", "the core reports VT002 for a cancel it asked for");
      return true;
    });
    assert.equal(fake.breaks, 2);
    assert.equal(fake.callTimeout, 60000, "the runtime restores the call timeout of the client");
  });

  test("every call commits, so the next statement sees it (D26 on Oracle)", async () => {
    const rt = runtime() as { modify(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const made = fakeConnections();
    const session = await driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", {}, KEY);
    oracledb.getConnection = realGetConnection;
    const fake = made[0]!;
    fake.tables.add("items");
    const write = plan((client) => rt.modify(client, { sql: 'INSERT INTO "items" ("id") VALUES (:1)', params: [1], counter: "insert_count" }));
    assert.deepEqual(await driver.execute(session, write, {}, context(null)), { insert_count: 1 });
    assert.equal(fake.commits, 1);
    assert.equal(fake.transactionInProgress, false);
  });

  test("the words of a text query: prefixes, wildcards, and the words Oracle Text would misread", async () => {
    const rt = runtime() as { textQuery(client: unknown, args: Record<string, unknown>): Promise<string> };
    const query = (text: string, args: Record<string, unknown>) => rt.textQuery(undefined, { text, ...args });
    assert.equal(await query("Vec sto", { mode: "all", prefix: true }), "Vec% AND sto%");
    assert.equal(await query("vector and", { mode: "any" }), "vector ACCUM {and}");
    assert.equal(await query("graph_data", { mode: "all" }), "graph AND data");
    assert.equal(await query(" d?t*se ", { mode: "wildcard" }), "d_t%se");
    await assert.rejects(query("or", { mode: "any", prefix: true }), /'or' is a reserved word/);
    await assert.rejects(query("near*", { mode: "wildcard" }), /'near' is a reserved word/);
    for (const text of ["a b*", "*", "a%"]) {
      await assert.rejects(query(text, { mode: "wildcard" }), /one word/);
    }
  });

  test("text above 4000 bytes is bound as CLOB: the size counts UTF-8 bytes, not characters", async () => {
    const rt = runtime() as { modify(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const made = fakeConnections();
    const session = await driver.open("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", {}, KEY);
    oracledb.getConnection = realGetConnection;
    const fake = made[0]!;
    fake.tables.add("items");
    const texts = ["a".repeat(4000), "a".repeat(4001), "\u010d".repeat(2001), "a".repeat(40000)];
    const records = [{ id: 1, body: "a".repeat(40000) }];
    const write = plan((client) => rt.modify(client, { sql: 'UPDATE "items" SET "a" = :1, "b" = :2, "c" = :3, "d" = :4, "e" = :5', params: [...texts, records], counter: "update_count" }));
    assert.deepEqual(await driver.execute(session, write, {}, context(null)), { update_count: 1 });
    // node-oracledb writes a string bound with DB_TYPE_CLOB into a temporary LOB, whatever its length
    assert.deepEqual(fake.binds.at(-1), [texts[0], ...[...texts.slice(1), JSON.stringify(records)].map((val) => ({ type: oracledb.DB_TYPE_CLOB, val }))]);
  });

  test("wrap: an oracledb.Connection is adopted and left as it was; one inside a transaction is refused; others VN004", async () => {
    const fake = FakeConnection.create();
    fake.callTimeout = 1234;
    const session = await driver.wrap(fake, {});
    assert.equal(session.owned, false);
    assert.equal((session.runtimeClient as { callTimeout: number }).callTimeout, 1234);
    await driver.close(session);
    assert.equal(fake.closed, false, "a wrapped connection is not closed");
    fake.pending = true;
    await assert.rejects(driver.wrap(fake, {}), (error: vdbc.VdbcError) => error.code === "VN000" && /inside a transaction/.test(error.message));
    await assert.rejects(driver.wrap({}, {}), { code: "VN004" });
    await assert.rejects(driver.wrap(FakeConnection.create(), { user: "x" }), { code: "VN000" });
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("tck_order on the fake: the drop as generated, the count of the dropped table VE003 with ORA-00942, nothing after it", async () => {
    const made = fakeConnections();
    try {
      const connection = await vdbc.connect("vecdsl:oracledb:127.0.0.1:1521/FREEPDB1", { driver, env: KEY, toolchain: { jar: JAR as string } });
      try {
        const prepared = await connection.prepare(program("tck_order"));
        await assert.rejects(prepared.execute(), (error: vdbc.VdbcError) => error.code === "VE003" && /ORA-00942/.test(error.message));
        const statements = made[0]!.statements;
        assert.match(statements[0] ?? "", /^DROP TABLE IF EXISTS "items"/);
        assert.equal(statements.some((sql) => sql.startsWith("CREATE TABLE")), false);
      } finally {
        await connection.close();
      }
    } finally {
      oracledb.getConnection = realGetConnection;
    }
  });

  test("connect: unknown options VN000, a password option VN002, a closed port VN000 at connect", async () => {
    const url = "vecdsl:oracledb:127.0.0.1:9/FREEPDB1";
    await assert.rejects(vdbc.connect(url, { driver, options: { unknown: 1 }, env: KEY }), { code: "VN000" });
    await assert.rejects(vdbc.connect(url, { driver, options: { password: "x" }, env: KEY }), { code: "VN002" });
    await assert.rejects(vdbc.connect(url, { driver, options: { timeoutSeconds: 3 }, env: KEY }), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VN000");
      assert.match(error.message, /^cannot connect to Oracle at 127\.0\.0\.1:9\/FREEPDB1 as VECDSL: NJS-5\d\d: /);
      assert.equal(error.message.includes(SECRET), false);
      return true;
    });
    await assert.rejects(vdbc.wrap({}, "oracledb", { driver }), { code: "VN004" });
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  const url = `vecdsl:oracledb:${SERVER}`;
  test("connect, serverVersion, isValid and close: an owned connection is closed, a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(url, { driver, toolchain: { jar: JAR as string } });
    const session = (owned as unknown as { session: vdbc.Session }).session;
    assert.match(String(await driver.serverVersion(session)), /^23\./);
    assert.equal(await owned.isValid(), true);
    await owned.close();
    assert.equal(await owned.isValid(), false);
    const mine = await realGetConnection.call(oracledb, { user: process.env.VECDSL_ORACLEDB_USER || "VECDSL",
      password: process.env[DEFAULT_PASSWORD_ENV], connectString: SERVER }) as { ping(): Promise<void>; close(): Promise<void> };
    const wrapped = await vdbc.wrap(mine, "oracledb", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.equal(await wrapped.isValid(), true);
    await wrapped.close();
    await mine.ping();
    await mine.close();
  });

  test("an ORA- code through the runtime keeps its full code as the vendor code", async () => {
    const rt = driver.runtime!().libraries[0]!.module as { value(client: unknown, args: { sql: string }): Promise<unknown> };
    const connection = await vdbc.connect(url, { driver, toolchain: { jar: JAR as string } });
    try {
      const session = (connection as unknown as { session: vdbc.Session }).session;
      await assert.rejects(rt.value(session.runtimeClient, { sql: 'SELECT COUNT(*) FROM "vecdsl_driver_test_missing"' }), (error: Error) => {
        const translated = driver.translate(error);
        assert.equal(translated.code, "VE003");
        assert.equal(translated.vendorCode, "ORA-00942");
        return true;
      });
    } finally {
      await connection.close();
    }
  });

  test("execute: oracledb_demo end to end on a table of its own name, dropped after", async () => {
    const own = `tck_${Math.random().toString(16).slice(2, 10)}`;
    const text = readFileSync(join(ROOT, "spec", "conformance", "oracledb_demo", "program.vecDSL"), "utf8").replace(/\r\n/g, "\n")
      .replace(/\bproducts\b/g, own);
    const connection = await vdbc.connect(url, { driver, toolchain: { jar: JAR as string } });
    try {
      const executed = await (await connection.prepare(text)).execute();
      const similar = await executed.get("similar");
      assert.equal(similar.kind, "ROWS");
      const rows = similar.kind === "ROWS" ? await similar.rows.fetchAll() : [];
      assert.deepEqual(rows.map((h) => h.key).slice(0, 1), [1]);
    } finally {
      // the drop needs the collection's declaration in the same program (VV001 otherwise), as the MongoDB test does;
      // a failing cleanup must neither hide the test's own error nor leave the connection open (node --test would hang)
      const cleanup = text.split("\nseed:")[0] + "\n\ndropOwn: drop " + own + " if-exists\n";
      try {
        await (await connection.prepare(cleanup)).execute();
      } catch {
        // the server reset after the unit tests drops whatever is left
      } finally {
        await connection.close();
      }
    }
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslOracledbRuntime.ts")!;
  const rt = library.module as Record<"modify", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("one query draws them in the transaction of the insert; a record that brings one writes nothing", async () => {
    const sent: string[] = [];
    let written: unknown = null;
    const execute = async (sql: string, binds: Args = []): Promise<Args> => {
      sent.push(sql);
      if (sql === "draw") {
        return { rows: [["7"], ["8"]], metaData: [{ name: "K" }] };
      }
      const bind = binds[0] as Args | string;
      written = JSON.parse(String(typeof bind === "object" && "val" in bind ? bind.val : bind));
      return { rowsAffected: 2 };
    };
    const connection = { callTimeout: 0, execute, commit: async () => void sent.push("COMMIT"), rollback: async () => void sent.push("ROLLBACK") };
    const client = { callTimeout: 0, connection: async () => connection };
    const args = { sql: "write", counter: "insert_count", keys: { field: "id", sql: "draw", rows: 0 } };
    const result = await rt.modify(client, { ...args, params: [[{ title: "a" }, { title: "b" }]] });
    assert.deepEqual(result, { insert_count: 2, generated_keys: [7, 8] });
    assert.deepEqual(written, [{ id: 7, title: "a" }, { id: 8, title: "b" }]);
    await assert.rejects(rt.modify(client, { ...args, params: [[{ id: 1 }]] }), own);
    assert.deepEqual(sent, ["draw", "write", "COMMIT", "ROLLBACK"]);
  });
});
