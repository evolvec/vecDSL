// Core-owned deadlines (D33): every entry point that can block on a vendor SDK settles within its deadline
// plus a small bound, whatever the driver does, and an abandoned call never blocks close(). The fake driver's chosen
// operation returns a promise that settles only when the test releases it, as the Weaviate request of a sleeping
// machine (T-EXEC-6) and the Node Milvus SDK that ignores a 30 ms deadline did. Each API call runs under a watchdog,
// so a regression fails after a few seconds instead of hanging the run.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, writeFileSync } from "node:fs";
import { connect } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import * as vdbc from "@vecdsl/driver";
import { applyCoreOptions, coverage, Toolchain, ToolchainFailure } from "@vecdsl/driver/internal";

const BOUND_MS = 1_500;
const pending: (() => void)[] = [];
after(() => { for (const release of pending) release(); });

/** A promise that settles when the test ends. */
function hang<T>(value: T): Promise<T> {
  return new Promise<T>((resolve) => { pending.push(() => resolve(value)); });
}

interface Fake {
  readonly driver: vdbc.CoreVendorDriver;
  readonly calls: string[];
  readonly closed: unknown[];
  valid: boolean;
  hanging: Set<string>;
  release(): void;
}

function fake(hanging: string[], timeout: "core" | "vendor" = "core", cancel = false): Fake {
  const releases: (() => void)[] = [];
  const state: Fake = {
    calls: [], closed: [], valid: true, hanging: new Set(hanging),
    release() { for (const r of releases.splice(0)) r(); },
    driver: undefined as unknown as vdbc.CoreVendorDriver,
  };
  const maybe = async <T>(operation: string, value: T): Promise<T> => {
    state.calls.push(operation);
    if (!state.hanging.has(operation)) return value;
    return new Promise<T>((resolve) => { const r = (): void => resolve(value); releases.push(r); pending.push(r); });
  };
  (state as { driver: vdbc.CoreVendorDriver }).driver = {
    descriptor: () => ({
      vendor: "pinecone", driverVersion: "0.0.0-test", vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0",
      sdk: vdbc.sdkInfo("@pinecone-database/pinecone", ">=6"), conformance: "VDBC Execute",
    }),
    features: () => vdbc.driverFeatures({ cancel, timeout, windowedTotals: true }),
    accepts: (url) => url.startsWith("vecdsl:pinecone:"),
    open: () => maybe("open", { owned: true, client: { id: state.calls.length }, runtimeClient: null, settings: [] }),
    wrap: (client) => maybe("wrap", { owned: false, client, runtimeClient: client, settings: [] }),
    execute: () => maybe("execute", 7 as unknown as vdbc.RawResult),
    isValid: async () => maybe("isValid", state.valid),
    serverVersion: () => maybe("serverVersion", "fake 1"),
    translate: (error) => ({ code: "VE000", transient: false, vendorCode: null, vendorMessage: String(error) }),
    close: async (session) => { await maybe("close", undefined); state.closed.push(session); },
  } as vdbc.CoreVendorDriver;
  return state;
}

async function timed<T>(action: () => Promise<T>, limitMs: number): Promise<{ ms: number; value?: T; error?: unknown }> {
  const started = Date.now();
  let timer: NodeJS.Timeout | null = null;
  const watchdog = new Promise<"watchdog">((resolve) => { timer = setTimeout(() => resolve("watchdog"), limitMs); });
  const run = action().then((value) => ({ value }), (error: unknown) => ({ error }));
  const outcome = await Promise.race([run, watchdog]);
  if (timer !== null) clearTimeout(timer);
  assert.notEqual(outcome, "watchdog", `the call did not settle within ${limitMs} ms`);
  return { ms: Date.now() - started, ...(outcome as { value?: T; error?: unknown }) };
}

function info(kind: vdbc.ResultKind = "ROWS"): vdbc.StatementInfo {
  return { index: 0, label: "s0", construct: "VectorSearch", kind, parameters: [], findings: [], provenance: [] } as unknown as vdbc.StatementInfo;
}

async function call(connection: vdbc.Connection, options: { timeoutMs?: number | null; kind?: vdbc.ResultKind;
  signal?: AbortSignal } = {}): Promise<unknown> {
  const driver = (connection as unknown as { driverOf(): unknown }).driverOf();
  const context = { timeoutMs: options.timeoutMs ?? null, nativeScore: false, signal: options.signal ?? new AbortController().signal,
    env: () => undefined };
  return (connection as unknown as { callDriver(...a: unknown[]): Promise<unknown> })
    .callDriver(driver, {}, {}, context, info(options.kind));
}

const code = (error: unknown): string => (error as vdbc.VdbcError).code;
const detail = (error: unknown): string | null => (error as vdbc.VdbcError).diagnostics[0]?.detail ?? null;

test("a statement that never returns gets VT000 at the connection deadline", async () => {
  const f = fake(["execute"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.statementMs": 300 } });
  const { ms, error } = await timed(() => call(connection), 300 + BOUND_MS + 3000);
  assert.equal(code(error), "VT000");
  assert.equal((error as vdbc.VdbcError).transient, true);
  assert.equal(detail(error), "vecdsl.deadline");
  assert.ok(ms >= 290 && ms <= 300 + BOUND_MS, `${ms} ms`);
});

test("no timeout set is not unbounded, even when the driver says vendor", async () => {
  const f = fake(["execute"], "vendor");
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.statementMs": 200 } });
  const { ms, error } = await timed(() => call(connection), 200 + BOUND_MS + 3000);
  assert.equal(code(error), "VT000");
  assert.ok(ms <= 200 + BOUND_MS, `${ms} ms`);
});

test("a vendor-enforced timeout gets its grace, then the core stops", async () => {
  const f = fake(["execute"], "vendor");
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  const { ms, error } = await timed(() => call(connection, { timeoutMs: 100 }), 100 + 2000 + BOUND_MS + 3000);
  assert.equal(code(error), "VT000");
  assert.ok(ms >= 100 + 2000 - 50 && ms <= 100 + 2000 + BOUND_MS, `${ms} ms`);
});

test("the driver's signal is aborted when the core abandons the call", async () => {
  let seen: AbortSignal | null = null;
  const f = fake([]);
  (f.driver as { execute: unknown }).execute = (_s: unknown, _p: unknown, _b: unknown, context: vdbc.ExecutionContext) => {
    seen = context.signal;
    return hang(7);
  };
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  await timed(() => call(connection, { timeoutMs: 100 }), 100 + BOUND_MS + 3000);
  assert.ok(seen !== null && (seen as AbortSignal).aborted, "an SDK that honours the signal stops its request");
});

test("close() returns after an abandoned call and closes the owned client under it", async () => {
  const f = fake(["execute"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.closeMs": 500 } });
  await timed(() => call(connection, { timeoutMs: 100 }), 100 + BOUND_MS + 3000);
  const { ms, error } = await timed(() => connection.close(), 500 + BOUND_MS + 3000);
  assert.equal(error, undefined);
  assert.ok(connection.closed && ms <= 500 + BOUND_MS, `${ms} ms`);
  assert.equal(f.closed.length, 1);
});

test("close() returns when the driver's close never settles", async () => {
  const f = fake(["close"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.closeMs": 300 } });
  const { ms, error } = await timed(() => connection.close(), 300 + BOUND_MS + 3000);
  assert.equal(error, undefined);
  assert.ok(ms <= 300 + BOUND_MS, `${ms} ms`);
});

test("the next call waits for an abandoned one only within its own deadline", async () => {
  const f = fake(["execute"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  await timed(() => call(connection, { timeoutMs: 100 }), 100 + BOUND_MS + 3000);
  const second = await timed(() => call(connection, { timeoutMs: 200 }), 200 + BOUND_MS + 3000);
  assert.equal(code(second.error), "VT000");
  assert.match(String((second.error as Error).message), /did not start/);
  assert.equal(f.calls.filter((c) => c === "execute").length, 1, "no second vendor call on a busy client");
  f.hanging.clear();
  f.release();
  const third = await timed(() => call(connection, { timeoutMs: 2000 }), 2000 + BOUND_MS + 3000);
  assert.equal(third.value, 7);
});

test("an abandoned write makes the next statement re-validate (VN001 when not valid)", async () => {
  const f = fake(["execute"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  const first = await timed(() => call(connection, { timeoutMs: 100, kind: "COUNT" }), 100 + BOUND_MS + 3000);
  assert.equal(code(first.error), "VT000");
  assert.match(String((first.error as Error).message), /may or may not be applied/);
  f.hanging.clear();
  f.release();
  f.valid = false;
  const second = await timed(() => call(connection, { timeoutMs: 1000 }), 1000 + BOUND_MS + 3000);
  assert.equal(code(second.error), "VN001");
  assert.equal(detail(second.error), "vecdsl.deadline.dirty");
  f.valid = true;
  const third = await timed(() => call(connection, { timeoutMs: 1000 }), 1000 + BOUND_MS + 3000);
  assert.equal(third.value, 7);
});

test("cancel of a call that ignores it gets VT002 after the grace", async () => {
  const f = fake(["execute"], "core", true);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  const controller = new AbortController();
  setTimeout(() => controller.abort(new Error("cancel() was called")), 200);
  const { ms, error } = await timed(() => call(connection, { signal: controller.signal }), 200 + 2000 + BOUND_MS + 3000);
  assert.equal(code(error), "VT002");
  assert.equal(detail(error), "vecdsl.cancelled");
  assert.ok(ms <= 200 + 2000 + BOUND_MS, `${ms} ms`);
});

test("connect that never settles gets VT001, and a late session is closed", async () => {
  const f = fake(["open"]);
  const { ms, error } = await timed(() => vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.connectMs": 300 } }),
    300 + BOUND_MS + 3000);
  assert.equal(code(error), "VT001");
  assert.ok(ms <= 300 + BOUND_MS, `${ms} ms`);
  f.hanging.clear();
  f.release();
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(f.closed.length, 1, "the session opened after the deadline is closed by the core");
});

test("wrap that never settles gets VT001", async () => {
  const f = fake(["wrap"]);
  const { ms, error } = await timed(() => vdbc.wrap({}, "pinecone", { driver: f.driver, options: { "deadline.connectMs": 200 } }),
    200 + BOUND_MS + 3000);
  assert.equal(code(error), "VT001");
  assert.ok(ms <= 200 + BOUND_MS, `${ms} ms`);
});

test("deadline options are checked and are not passed to the driver", async () => {
  const seen: unknown[] = [];
  const f = fake([]);
  const open = f.driver.open.bind(f.driver);
  (f.driver as { open: unknown }).open = (url: string, options: Record<string, unknown>, env: unknown) => {
    seen.push({ ...options });
    return (open as (...a: unknown[]) => Promise<vdbc.Session>)(url, options, env);
  };
  await (await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.statementMs": 50, region: "eu" } })).close();
  assert.deepEqual(seen, [{ region: "eu" }]);
  await assert.rejects(vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.statementMs": 0 } }),
    (error: unknown) => code(error) === "VN000");
});

test("isValid that never answers is false within its timeout", async () => {
  const f = fake(["isValid"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver });
  const { ms, value } = await timed(() => connection.isValid(200), 200 + BOUND_MS + 3000);
  assert.equal(value, false);
  assert.ok(ms <= 200 + BOUND_MS, `${ms} ms`);
  const closing = await timed(() => connection.close(), 2000 + BOUND_MS + 3000);
  assert.equal(closing.error, undefined);
});

test("isValid without a timeout uses the connection deadline", async () => {
  const f = fake(["isValid"]);
  const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: f.driver, options: { "deadline.validMs": 250 } });
  const { ms, value } = await timed(() => connection.isValid(), 250 + BOUND_MS + 3000);
  assert.equal(value, false);
  assert.ok(ms <= 250 + BOUND_MS, `${ms} ms`);
});

// ---------------------------------------------------------------- prepare (the toolchain process)

const SILENT = `
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
const answer = JSON.parse(readFileSync(process.argv[2], "utf8"));
for await (const line of createInterface({ input: process.stdin })) {
  const request = JSON.parse(line);
  if (request.method === "initialize") process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id: request.id, result: answer }) + "\\n");
}
`;

function silentCommand(): string[] {
  const folder = mkdtempSync(join(tmpdir(), "vdbc-bc-silent-"));
  const script = join(folder, "silent.mjs");
  writeFileSync(script, SILENT, "utf8");
  const targets = coverage.vendors().map((id) => ({ id, coverageSha256: coverage.load(id)?.fileSha256 }));
  const answer = { protocol: "1", toolchain: "0.1.0", language: "1.1", build: "silent", ir: { writes: ["1.1"], reads: ["1.1"] }, targets };
  const file = join(folder, "answer.json");
  writeFileSync(file, JSON.stringify(answer), "utf8");
  return [process.execPath, script, file];
}

test("a request the toolchain never answers stops at the deadline and the process is stopped", async () => {
  const bridge = new Toolchain();
  bridge.configure({ command: silentCommand(), jar: null, startTimeoutMs: 30_000 });
  await bridge.initialize();
  const { ms, error } = await timed(() => bridge.request("prepare", { text: "x" }, Date.now() + 400), 400 + BOUND_MS + 3000);
  assert.ok(error instanceof ToolchainFailure && error.detail === "vecdsl.deadline", String(error));
  assert.ok(ms <= 400 + BOUND_MS, `${ms} ms`);
  await bridge.shutdown();
});

test("prepare on a silent toolchain raises VT000, and a second prepare is bounded by its own deadline", async () => {
  applyCoreOptions({ command: silentCommand(), cacheDir: mkdtempSync(join(tmpdir(), "vdbc-bc-cache-")) }, null);
  const text = "script s\ncreate collection c { primary id field id type int } if-not-exists\n";
  // level Core connections (no driver for pinecone is registered here), one deadline each
  const slow = await vdbc.connect("vecdsl:pinecone:x", { options: { "deadline.prepareMs": 3000 } });
  const quick = await vdbc.connect("vecdsl:pinecone:x", { options: { "deadline.prepareMs": 300 } });
  const first = timed(() => slow.prepare(text), 3000 + BOUND_MS + 5000);
  await new Promise((resolve) => setTimeout(resolve, 500));
  const second = await timed(() => quick.prepare(text), 300 + BOUND_MS + 3000);
  assert.equal(code(second.error), "VT000");
  assert.ok(second.ms <= 300 + BOUND_MS, `${second.ms} ms`);
  const outcome = await first;
  assert.equal(code(outcome.error), "VT000", String(outcome.error));
  assert.equal(detail(outcome.error), "vecdsl.deadline");
  assert.ok(outcome.ms <= 3000 + BOUND_MS, `${outcome.ms} ms`);
});

test("a statement after a blocked event loop does not go out on a connection the server closed meanwhile", async () => {
  // the server runs in a process of its own and ends a connection after a second, as Qdrant ends an idle one after five
  const server = spawn(process.execPath, ["-e", `
    const server = require("node:net").createServer((socket) => { socket.on("error", () => {}); setTimeout(() => socket.end(), 1000); });
    server.listen(0, "127.0.0.1", () => console.log(server.address().port));
  `], { stdio: ["ignore", "pipe", "inherit"] });
  try {
    const port = await new Promise<number>((resolve) => { server.stdout.once("data", (data: Buffer) => { resolve(Number(String(data))); }); });
    const state = fake([]);
    let socket = connect(port, "127.0.0.1");
    // a client with one kept connection: it opens another when it knows that the server closed the first
    (state.driver as { execute: unknown }).execute = async () => (socket.destroyed ? "a new connection" : "the kept connection");
    const connection = await vdbc.connect("vecdsl:pinecone:x", { driver: state.driver });
    for (let round = 0; round < 3; round += 1) {
      socket = connect(port, "127.0.0.1");
      await once(socket.resume(), "connect");
      assert.equal(await call(connection), "the kept connection");
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1_500); // the application computes without a pause
      assert.equal(await call(connection), "a new connection");
    }
    await connection.close();
  } finally {
    server.kill();
  }
});
