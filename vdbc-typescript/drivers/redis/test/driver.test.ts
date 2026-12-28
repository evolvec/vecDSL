// Unit tests of @vecdsl/driver-redis: the SPI pieces on their own, the driver through the core with the
// toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar) against a small fake RESP2 server of this file (TCP on
// 127.0.0.1, a few commands only, as the Python driver's tests/fake_resp.py; it is not Redis and has no Query Engine: its
// error texts are the fake's own), and against a server when VECDSL_TEST_REDIS_URL names one (for example
// redis://127.0.0.1:6379, with VECDSL_REDIS_PASSWORD), the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer, type Server, type Socket } from "node:net";
import { join, resolve } from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  DEFAULT_PASSWORD_ENV, DEFAULT_USER_ENV, SDK_PACKAGE, SUPPORTED, adapt, driver, inTildeRange, installedVersion,
} from "@vecdsl/driver-redis";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_REDIS_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_REDIS_URL (and VECDSL_REDIS_PASSWORD)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type RedisClient = { isOpen: boolean; connect(): Promise<unknown>; close(): Promise<void>; ping(): Promise<string>;
  sendCommand(args: string[]): Promise<unknown>; on(e: string, f: () => void): unknown };
const redis = sdkRequire(SDK_PACKAGE) as { createClient(options: Record<string, unknown>): RedisClient };
const session = (connection: unknown): vdbc.Session => (connection as { session: vdbc.Session }).session;

/** The fake: AUTH (the user and whether the password matched are kept, never the password), PING, INFO server, SELECT
 * and CLIENT (CLIENT ID answers 7), FT._LIST (no index), SCAN (no key), FT.SEARCH (a missing index), anything else
 * `-ERR unknown command`. */
const PASSWORD = "fake-pw";
let fake: Server;
let PORT = 0;
const auths: [string | null, boolean][] = [];
const commands: string[] = [];
const sockets = new Set<Socket>();
/** Clients a test opened, closed in after() when a failed assertion left them open (an open socket keeps node --test running). */
const clients: RedisClient[] = [];
function bulk(text: string): string {
  return `$${Buffer.byteLength(text)}\r\n${text}\r\n`;
}
function parse(buffer: Buffer): [string[], number] | null {
  let at = 0;
  const line = (): string | null => {
    const end = buffer.indexOf("\r\n", at);
    if (end < 0) return null;
    const text = buffer.subarray(at, end).toString("utf8");
    at = end + 2;
    return text;
  };
  const header = line();
  if (header === null || !header.startsWith("*")) return null;
  const parts: string[] = [];
  for (let i = 0; i < Number(header.slice(1)); i++) {
    const size = line();
    if (size === null || buffer.length < at + Number(size.slice(1)) + 2) return null;
    parts.push(buffer.subarray(at, at + Number(size.slice(1))).toString("utf8"));
    at += Number(size.slice(1)) + 2;
  }
  return [parts, at];
}
before(async () => {
  fake = createServer((socket) => {
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
    let pending = Buffer.alloc(0);
    let authenticated = false;
    socket.on("data", (chunk: Buffer) => {
      pending = Buffer.concat([pending, chunk]);
      for (;;) {
        const parsed = parse(pending);
        if (parsed === null) return;
        const [command, used] = parsed;
        pending = pending.subarray(used);
        const name = String(command[0]).toUpperCase();
        commands.push(name);
        let reply: string;
        if (name === "AUTH") {
          const ok = command[command.length - 1] === PASSWORD;
          auths.push([command.length === 3 ? String(command[1]) : null, ok]);
          authenticated = ok;
          reply = ok ? "+OK\r\n" : "-WRONGPASS invalid username-password pair or user is disabled.\r\n";
        } else if (!authenticated) {
          reply = "-NOAUTH Authentication required.\r\n";
        } else if (name === "PING") {
          reply = "+PONG\r\n";
        } else if (name === "INFO") {
          reply = bulk("# Server\r\nredis_version:8.10.3\r\nredis_mode:standalone\r\n");
        } else if (name === "CLIENT" && String(command[1]).toUpperCase() === "ID") {
          reply = ":7\r\n";
        } else if (name === "SELECT" || name === "CLIENT") {
          reply = "+OK\r\n";
        } else if (name === "FT._LIST") {
          reply = "*0\r\n";
        } else if (name === "SCAN") {
          reply = "*2\r\n$1\r\n0\r\n*0\r\n";
        } else if (name === "FT.SEARCH") {
          reply = `-ERR ${command[1]}: no such index\r\n`;
        } else {
          reply = `-ERR unknown command '${command[0]}', with args beginning with: \r\n`;
        }
        socket.write(reply);
      }
    });
  });
  await new Promise<void>((done) => fake.listen(0, "127.0.0.1", done));
  PORT = (fake.address() as { port: number }).port;
});
after(async () => {
  await BRIDGE.shutdown();
  for (const client of clients) if (client.isOpen) await client.close().catch(() => undefined);
  for (const socket of sockets) socket.destroy();
  await new Promise<void>((done) => fake.close(() => done()));
});
const FAKE = () => `redis://127.0.0.1:${PORT}`;
const withPassword = (name: string) => (name === DEFAULT_PASSWORD_ENV ? PASSWORD : undefined);

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "redis");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "redis", installed: installedVersion(SDK_PACKAGE), supported: "~6.3.1" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
  });

  test("the tilde range of the generated pin", () => {
    assert.equal(inTildeRange("6.3.1", "~6.3.1"), true);
    assert.equal(inTildeRange("6.3.9", "~6.3.1"), true);
    assert.equal(inTildeRange("6.3.0", "~6.3.1"), false);
    assert.equal(inTildeRange("6.2.1", "~6.3.1"), false);
    assert.equal(inTildeRange("6.4.0", "~6.3.1"), false);
  });

  test("features: as the Python driver, no cancel, the timeout of the core, no session settings", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.equal(features.async, "native");
    assert.equal(features.nativeScore, false);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts: redis:// and rediss:// URLs only", () => {
    assert.equal(driver.accepts("vecdsl:redis:redis://127.0.0.1:6379"), true);
    assert.equal(driver.accepts("vecdsl:redis:rediss://cache.example.org:6380"), true);
    assert.equal(driver.accepts("vecdsl:redis:redis://"), false);
    assert.equal(driver.accepts("vecdsl:redis:http://127.0.0.1:6379"), false);
    assert.equal(driver.accepts("vecdsl:opensearch:redis://127.0.0.1:6379"), false);
  });

  test("translate: replies by their error prefix and the Query Engine's message, node-redis's own errors by class", () => {
    class ErrorReply extends Error {}
    class SimpleError extends ErrorReply {}
    class ClientClosedError extends Error {}
    class SocketClosedUnexpectedlyError extends Error {}
    class ConnectionTimeoutError extends Error {}
    class TimeoutError extends Error {}
    class ConflictError extends Error {}
    const refused = Object.assign(new Error("connect ECONNREFUSED 127.0.0.1:9"), { code: "ECONNREFUSED" });
    const cases: [Error, string, boolean, string | null][] = [
      [new SimpleError("ERR unknown command 'FT.SEARCH', with args beginning with: 'x'"), "VE000", false, "ERR"],
      [new SimpleError("WRONGTYPE Operation against a key holding the wrong kind of value"), "VE000", false, "WRONGTYPE"],
      [new SimpleError("ERR products: no such index"), "VE003", false, "ERR"],
      [new SimpleError("Unknown Index name"), "VE003", false, "SimpleError"],
      [new SimpleError("SEARCH_INDEX_NOT_FOUND Index not found: products"), "VE003", false, "SEARCH_INDEX_NOT_FOUND"],
      [new SimpleError("Index already exists"), "VE002", false, "SimpleError"],
      [new SimpleError("NOAUTH Authentication required."), "VN000", true, "NOAUTH"],
      [new SimpleError("WRONGPASS invalid username-password pair or user is disabled."), "VN000", true, "WRONGPASS"],
      [new SimpleError("NOPERM User reader has no permissions to run the 'ft.create' command"), "VN000", true, "NOPERM"],
      [new SimpleError("LOADING Redis is loading the dataset in memory"), "VE001", true, "LOADING"],
      [new SimpleError("OOM command not allowed when used memory > 'maxmemory'."), "VE001", true, "OOM"],
      [new ConflictError("another client changed a written key during the write (WATCH); nothing was written"), "VE002", false, "WATCH"],
      [new ClientClosedError("The client is closed"), "VN001", true, "ClientClosedError"],
      [new SocketClosedUnexpectedlyError("Socket closed unexpectedly"), "VN001", true, "SocketClosedUnexpectedlyError"],
      [new ConnectionTimeoutError("Connection timeout"), "VT000", true, "ConnectionTimeoutError"],
      [new TimeoutError("Command timeout"), "VT000", true, "TimeoutError"],
      [refused, "VN000", true, "ECONNREFUSED"],
      [new Error("no vector embedding stored under products:9"), "VE003", false, "Error"],
      [new Error("record 9 not found"), "VE003", false, "Error"],
      [new Error("something else"), "VE000", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const translated = driver.translate(error);
      assert.equal(translated.code, code, error.message);
      assert.equal(translated.transient, transient, error.message);
      assert.equal(translated.vendorCode, vendorCode, error.message);
      assert.equal(translated.vendorMessage, error.message);
    }
  });

  test("adapt: the key from the runtime's id, score out of each record; vectors only when asked for", () => {
    const collections = { books: { name: "books", keyField: "isbn", keyType: "string", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "books", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "a", score: 0.5, title: "t" }]), [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "a", isbn: "a", score: 0.5 }]), [{ key: "a", score: 0.5, fields: {} }],
      "the key field is dropped when it repeats the key");
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ id: 1, score: 1, embedding: [1, 0] }]),
      [{ key: 1, score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "books" }, "ROWS"), [{ id: "b", title: "u" }]),
      [{ key: "b", score: null, fields: { title: "u" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), { hits: [{ id: "c", score: 1 }], total: 1 }), { hits: [{ key: "c", score: 1, fields: {} }], total: 1 });
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "g", hits: [{ id: "d", score: 1 }] }]),
      [{ group: "g", hits: [{ key: "d", score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    const library = support.libraries[0]!;
    assert.equal(support.libraries.length, 1);
    assert.equal(library.file, "vecdslRedisRuntime.ts");
    assert.equal(library.source, sync.rendered("redis", "vecdslRedisRuntime.ts"));
    assert.equal(typeof (library.module as { command?: unknown }).command, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });
});

describe("the driver through the core, against the fake server", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options VN000, user information VN000, another database VN000, a password option VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:redis:redis://reader@127.0.0.1:6379", { driver }), { code: "VN000" });
    await assert.rejects(vdbc.connect(`vecdsl:redis:${FAKE()}/2`, { driver }), (error: vdbc.VdbcError) =>
      error.code === "VN000" && /only database 0/.test(error.message));
    await assert.rejects(vdbc.connect(`vecdsl:redis:${FAKE()}?db=1`, { driver }), { code: "VN000" });
    await assert.rejects(vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, options: { password: "x" } }), { code: "VN002" });
  });

  test("credentials: username from the option, else VECDSL_REDIS_USER, else the default user; the password through the resolver", async () => {
    const runs: [Record<string, unknown>, Record<string, string>, [string | null, boolean]][] = [
      [{ username: "reader", passwordEnv: "P" }, { P: PASSWORD }, ["reader", true]],
      [{ passwordEnv: "P" }, { P: PASSWORD, [DEFAULT_USER_ENV]: "operator" }, ["operator", true]],
      [{}, { [DEFAULT_PASSWORD_ENV]: PASSWORD }, [null, true]],
    ];
    for (const [options, known, wanted] of runs) {
      auths.length = 0;
      const connection = await vdbc.connect(`vecdsl:redis:${FAKE()}/0`, { driver, options, env: (name: string) => known[name] });
      assert.equal(await connection.isValid(), true);
      await connection.close();
      assert.deepEqual(auths[0], wanted, JSON.stringify(options));
    }
    auths.length = 0;
    await assert.rejects(vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, options: { passwordEnv: "P" }, env: (n: string) => ({ P: "wrong" })[n] }),
      (error: vdbc.VdbcError) => error.code === "VN000");
    assert.deepEqual(auths[0], [null, false]);
  });

  test("one connect attempt: a closed port fails at once with VN000, no reconnect", async () => {
    const probe = createServer();
    await new Promise<void>((done) => probe.listen(0, "127.0.0.1", done));
    const port = (probe.address() as { port: number }).port;
    await new Promise<void>((done) => probe.close(() => done()));
    const started = Date.now();
    await assert.rejects(vdbc.connect(`vecdsl:redis:redis://127.0.0.1:${port}`, { driver, env: () => undefined }), { code: "VN000" });
    assert.ok(Date.now() - started < 5000);
  });

  test("isValid, serverVersion and close: an owned client is closed (terminal in node-redis)", async () => {
    const owned = await vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, env: withPassword });
    const client = owned.unwrap() as RedisClient;
    assert.equal(await driver.serverVersion(session(owned)), "8.10.3");
    await owned.close();
    assert.equal(client.isOpen, false);
    await assert.rejects(client.ping(), (error: Error) => error.constructor.name === "ClientClosedError");
    assert.equal(await owned.isValid(), false);
  });

  test("timeoutSeconds bounds the connect only; the runtime's Client as it is", async () => {
    const connection = await vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, env: withPassword, options: { timeoutSeconds: 2 } });
    const rt = driver.runtime!().libraries[0]!.module as { Client: Function };
    try {
      assert.equal(Object.getPrototypeOf(session(connection).runtimeClient), rt.Client.prototype);
      const options = (session(connection).client as { options: { socket: { connectTimeout: number } } }).options;
      assert.equal(options.socket.connectTimeout, 2000);
    } finally {
      await connection.close();
    }
  });

  test("wrap: a connection of its own (a RESP2 duplicate), the application's client unchanged; a closed application client ends it", async () => {
    await assert.rejects(vdbc.wrap({}, "redis", { driver }), { code: "VN004" });
    // RESP 2 here because the fake speaks RESP2 only; a client with node-redis's defaults opens with HELLO 3, which
    // the server-side test below covers
    const mine = redis.createClient({ socket: { host: "127.0.0.1", port: PORT, reconnectStrategy: false }, password: PASSWORD, RESP: 2 });
    mine.on("error", () => undefined);
    await mine.connect();
    clients.push(mine);
    await assert.rejects(vdbc.wrap(mine, "redis", { driver, options: { username: "x" } }), { code: "VN000" });
    const wrapped = await vdbc.wrap(mine, "redis", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.notEqual((session(wrapped).runtimeClient as { redis: unknown }).redis, mine, "the runtime runs on its own duplicate");
    assert.equal(await wrapped.isValid(), true);
    await mine.close();
    assert.equal(await wrapped.isValid(), false, "the application closed its client");
    await wrapped.close();
    const again = redis.createClient({ socket: { host: "127.0.0.1", port: PORT, reconnectStrategy: false }, password: PASSWORD, RESP: 2 });
    again.on("error", () => undefined);
    await again.connect();
    clients.push(again);
    const second = await vdbc.wrap(again, "redis", { driver });
    await second.close();
    assert.equal(await again.ping(), "PONG", "close() of a wrapped connection leaves the application's client open");
    await again.close();
    const other = redis.createClient({ socket: { host: "127.0.0.1", port: PORT, reconnectStrategy: false }, password: PASSWORD, RESP: 2, database: 3 });
    await assert.rejects(vdbc.wrap(other, "redis", { driver }), { code: "VN000" });
  });

  test("execute through the core: dropOld runs its commands, a search of a missing index is VE003 with the reply's prefix", async () => {
    const connection = await vdbc.connect(`vecdsl:redis:${FAKE()}`, { driver, env: withPassword, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("redis_demo"));
      commands.length = 0;
      await prepared.execute("dropOld");
      assert.ok(commands.includes("FT._LIST") && commands.includes("SCAN"), JSON.stringify(commands));
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "ERR");
        return true;
      });
    } finally {
      await connection.close();
    }
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("execute: redis_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:redis:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("redis_demo"));
      const results = await (await prepared.execute()).results();
      const kinds = results.map((r) => r.kind);
      assert.ok(kinds.includes("ROWS"), JSON.stringify(kinds));
      assert.equal(await connection.isValid(), true);
      assert.match(String(await driver.serverVersion(session(connection))), /^\d+\.\d+\.\d+/);
      await prepared.execute("dropOld");
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
  });

  test("errors: a search of a dropped index is VE003 with the Query Engine's message", async () => {
    const connection = await vdbc.connect(`vecdsl:redis:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("redis_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.ok(error.diagnostics[0]?.vendor?.code, "a vendor code");
        assert.equal(error.message, (error.cause as Error).message);
        return true;
      });
    } finally {
      await connection.close();
    }
  });

  test("wrap: an application's client runs a statement and stays open", async () => {
    const url = new URL(SERVER);
    const mine = redis.createClient({ socket: { host: url.hostname, port: Number(url.port || 6379), reconnectStrategy: false },
      username: process.env.VECDSL_REDIS_USER || undefined, password: process.env.VECDSL_REDIS_PASSWORD });
    mine.on("error", () => undefined);
    await mine.connect();
    try {
      const wrapped = await vdbc.wrap(mine, "redis", { driver, toolchain: { jar: JAR as string } });
      try {
        const prepared = await wrapped.prepare(sample("redis_demo"));
        await prepared.execute("dropOld");
      } finally {
        await wrapped.close();
      }
      assert.equal(await mine.ping(), "PONG");
      assert.ok(!((await mine.sendCommand(["FT._LIST"])) as string[]).includes("products"));
    } finally {
      if (mine.isOpen) await mine.close();
    }
  });
});

describe("The terms of a query text", () => {
  test("are joined by the operator", async () => {
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslRedisRuntime.ts")!;
    const rt = library.module as { count(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const texts: Record<string, string> = { and: "$t_0 $t_1", or: "$t_0 | $t_1", prefix: "$t_0* $t_1*", "any-prefix": "$t_0* | $t_1*",
      fuzzy2: "%%$t_0%% %%$t_1%%", "any-fuzzy2": "%%$t_0%% | %%$t_1%%", prefixlast: "$t_0 $t_1*" };
    for (const [mode, text] of Object.entries(texts)) {
      let sent: unknown[] = [];
      const client = { call: async (args: unknown[]) => { sent = args; return [0]; } };
      await rt.count(client, { command: ["FT.SEARCH", "items", `@title:({{${mode}:t}})`, "DIALECT", "2"], texts: { t: "red fox" } });
      assert.equal(sent[2], `@title:(${text})`);
    }
  });
});

describe("A write in batches", () => {
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslRedisRuntime.ts")!;
  const rt = library.module as Record<"write", (client: unknown, args: Record<string, any>) => Promise<Record<string, any>>>;

  test("wait awaits the append-only file once, after the last batch, and also when a later batch is refused", async () => {
    let sent: string[] = [];
    const stored = new Set<string>();
    const call = async (args: unknown[]): Promise<unknown> => {
      sent.push(String(args[0]));
      return args[0] === "JSON.MGET" ? args.slice(1, -1).map((key) => (stored.has(String(key)) ? '[{"id":1}]' : null))
        : args[0] === "WAITAOF" ? [1, 0] : args[0] === "PTTL" ? -1 : "OK";
    };
    const args = { prefix: "n:", key: "id", policy: "error", counter: "insert_count", batch_size: 2, wait: true };
    const records = [1, 2, 3, 4, 5].map((id) => ({ id }));
    assert.deepEqual(await rt.write({ call }, { ...args, records }), { insert_count: 5 });
    assert.deepEqual(sent.filter((name) => ["EXEC", "WAITAOF", "PTTL"].includes(name)), ["EXEC", "EXEC", "EXEC", "WAITAOF"]);
    sent = [];
    stored.add("n:4");
    await assert.rejects(rt.write({ call }, { ...args, records }), /duplicate key n:4/);
    assert.deepEqual(sent.filter((name) => ["EXEC", "WAITAOF", "PTTL"].includes(name)), ["EXEC", "PTTL", "WAITAOF"]);
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslRedisRuntime.ts")!;
  const rt = library.module as Record<"write", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns them in the order of its records, and a record that brings one stops it before the first request", async () => {
    const sent: string[][] = [];
    const call = async (args: unknown[]): Promise<unknown> => {
      sent.push(args.map(String));
      return args[0] === "JSON.MGET" ? args.slice(1, -1).map(() => null) : args[0] === "PTTL" ? -2 : "OK";
    };
    const written = (): Args[] => sent.filter(([name]) => name === "JSON.SET").map(([, key, , document]) => [key, JSON.parse(document!)]);
    const args = { prefix: "notes:", key: "id", policy: "error", counter: "insert_count", batch_size: 2, auto_id: true };
    const result = await rt.write({ call }, { ...args, records: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    const keys = result.generated_keys as string[];
    assert.equal(result.insert_count, 3);
    assert.ok(new Set(keys).size === 3 && keys.every((key) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(key)));
    assert.deepEqual(written(), keys.map((id, index) => [`notes:${id}`, { id, title: `t${index}` }]));
    await assert.rejects(rt.write({ call }, { ...args, records: [{ title: "a" }, { id: "own" }] }), own);
    assert.equal(written().length, 3);
  });

  test("create collection returns after the scan of the existing keys, which would index new documents twice", async () => {
    const rt = driver.runtime!().libraries[0]!.module as unknown as { command(client: unknown, args: { args: string[] }): Promise<unknown> };
    const sent: string[] = [];
    const call = async ([name]: string[]): Promise<unknown> => {
      sent.push(name!);
      return name === "FT.INFO" ? ["indexing", sent.filter((s) => s === "FT.INFO").length < 3 ? "1" : "0", "percent_indexed", "1"] : "OK";
    };
    assert.equal(await rt.command({ call }, { args: ["FT.CREATE", "items", "ON", "JSON"] }), "OK");
    assert.deepEqual(sent, ["FT.CREATE", "FT.INFO", "FT.INFO", "FT.INFO"]);
  });

  test("a file with a whole number that JavaScript would round is refused, as JSON and as CSV; one that a number holds is read", async () => {
    const { mkdtempSync, writeFileSync } = await import("node:fs");
    const { tmpdir } = await import("node:os");
    const folder = mkdtempSync(join(tmpdir(), "vecdsl-files-"));
    const rt = driver.runtime!().libraries[0]!.module as unknown as {
      readRecords(client: unknown, args: { location: string; columns?: Record<string, string> }): Promise<unknown> };
    const read = (name: string, text: string, columns?: Record<string, string>): Promise<unknown> => {
      writeFileSync(join(folder, name), text);
      return rt.readRecords(null, { location: join(folder, name), columns });
    };
    assert.deepEqual(await read("a.jsonl", '{"id":5,"n":100000000000000000,"x":1.5}\n'), [{ id: 5, n: 1e17, x: 1.5 }]);
    assert.deepEqual(await read("a.csv", "id\n+007\n", { id: "integer" }), [{ id: 7 }]);
    await assert.rejects(read("b.jsonl", '{"id":1152921504606846977}\n'), /the whole number 1152921504606846977 in a file: .* varchar field/);
    await assert.rejects(read("b.csv", "id\n1152921504606846977\n", { id: "integer" }), /the whole number 1152921504606846977 in a file/);
  });
});
