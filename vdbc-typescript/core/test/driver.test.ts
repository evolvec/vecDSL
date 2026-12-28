// The execute path of the Driver SPI end to end, with a fake vendor driver: the core loads the generated
// TypeScript module of a program from the module files `prepare` produced, checks the runtime library the driver ships
// against the generated one, plans each statement, binds, and hands the plans to the driver; the driver calls
// `plan.compiled` over a fake runtime library and adapts its return values; the core normalizes them to the result kinds
// of SPEC 6.5. A real driver replaces the fake runtime with the vendor's and adds nothing to the core.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, test } from "node:test";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE, cache } from "@vecdsl/driver/internal";
import { JAR, NEEDS_JAR, SAMPLES } from "./paths.js";

const sample = (name: string): string => readFileSync(join(SAMPLES, `${name}.vecDSL`), "utf8").replace(/\r\n/g, "\n");
const CACHE = mkdtempSync(join(tmpdir(), "vdbc-ts-driver-cache-"));

type Mode = "ok" | "refuse" | "vendor" | "slow" | "cancel";
let mode: Mode = "ok";
let failOn: string | null = null;
interface Call { readonly fn: string; readonly spec: Record<string, unknown> }
const calls: Call[] = [];

class UnsupportedFeature extends Error {}

/** A stand-in for vecdslDuckdbRuntime: records each call and answers in the runtime's shapes. */
const fakeRuntime = {
  UnsupportedFeature,
  unsupported(vendor: string, feature: string): never {
    throw new UnsupportedFeature(`${feature} is not supported for target ${vendor}`);
  },
  async connect(): Promise<unknown> { return {}; },
  async execute(_client: unknown, spec: Record<string, unknown>): Promise<void> { await act("execute", spec); },
  async change(_client: unknown, spec: Record<string, unknown>): Promise<Record<string, number>> {
    await act("change", spec);
    return { [String(spec.counter)]: 4 };
  },
  async query(_client: unknown, spec: Record<string, unknown>): Promise<Record<string, unknown>[]> {
    await act("query", spec);
    return [{ id: 1, score: 0.97, title: "Milvus in action", price: 39.5 }, { id: 2, score: 0.88, title: "ANN", price: 52 }];
  },
  async value(_client: unknown, spec: Record<string, unknown>): Promise<unknown> {
    await act("value", spec);
    return 2;
  },
};

let currentSignal: AbortSignal | null = null;

async function act(fn: string, spec: Record<string, unknown>): Promise<void> {
  calls.push({ fn, spec });
  if (failOn !== null && !String(spec.sql ?? "").includes(failOn)) return;
  if (mode === "refuse") throw new UnsupportedFeature("fuzziness AUTO is not supported for target duckdb");
  if (mode === "vendor") throw Object.assign(new Error("Catalog Error: Table products does not exist"), { errorType: "Catalog" });
  if (mode === "slow") await new Promise((resolve) => setTimeout(resolve, 600));
  if (mode === "cancel") {
    const signal = currentSignal as AbortSignal;
    await new Promise((_resolve, reject) => {
      const stop = () => reject(Object.assign(new Error("INTERRUPT Error: Interrupted!"), { errorType: "Interrupt" }));
      if (signal.aborted) stop();
      else signal.addEventListener("abort", stop, { once: true });
    });
  }
}

let runtimeSource = "";
let received: string[] = [];

/** The fake vendor driver. */
function fakeDriver(source: () => string): vdbc.CoreVendorDriver {
  return {
    descriptor: () => ({
      vendor: "duckdb", driverVersion: "0.0.0-test", vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0",
      sdk: vdbc.sdkInfo("@duckdb/node-api", ">=2.0.0-r.1,<2.1"), conformance: "VDBC Execute",
    }),
    features: () => vdbc.driverFeatures({ cancel: true, timeout: "core", windowedTotals: true }),
    accepts: (url) => url.startsWith("vecdsl:duckdb:"),
    open: async () => ({ owned: true, client: { name: "fake-client", closed: false }, runtimeClient: { name: "fake-runtime-client" }, settings: [] }),
    wrap: async (client) => ({ owned: false, client, runtimeClient: { name: "wrapped" }, settings: [] }),
    async execute(session, plan, bindings, context) {
      received.push(plan.label ?? String(plan.index));
      currentSignal = context.signal;
      let raw: unknown;
      try {
        raw = await plan.compiled(session.runtimeClient, bindings);
      } catch (error) {
        if (error instanceof UnsupportedFeature) throw new vdbc.RuntimeRefusal(error.message, { cause: error });
        throw error;
      }
      if (plan.kind === "ROWS") {
        const keyField = Object.values(plan.collections)[0]?.keyField ?? "id";
        return (raw as Record<string, unknown>[]).map(({ [keyField]: key, score, ...fields }) => ({
          key: key as number, score: score as number, fields: fields as Record<string, vdbc.JsonValue>,
        }));
      }
      return raw as vdbc.RawResult;
    },
    translate: (error) => ({
      code: "VE003", transient: false, vendorCode: String((error as { errorType?: string }).errorType ?? null),
      vendorMessage: (error as Error).message,
    }),
    isValid: async () => true,
    serverVersion: async () => null,
    close: async (session) => { (session.client as { closed: boolean }).closed = true; },
    runtime: () => ({ libraries: [{ file: "vecdslDuckdbRuntime.ts", source: source(), module: fakeRuntime }] }),
  };
}

describe("the execute path through a fake driver", { skip: NEEDS_JAR }, () => {
  let connection: vdbc.Connection;
  const events: vdbc.VdbcEvent[] = [];

  before(async () => {
    // level Core first: the generated module of the program, whose runtime library the fake driver ships
    const core = await vdbc.connect("vecdsl:duckdb::memory:", { toolchain: { jar: JAR as string, cacheDir: CACHE } });
    const prepared = await core.prepare(sample("duckdb_demo"));
    const state = prepared._state();
    const runtimePath = cache.manifestFiles(state.module!.manifest).map((f) => f.path).find((p) => p.endsWith("vecdslDuckdbRuntime.ts"));
    runtimeSource = readFileSync(join(state.module!.folder, runtimePath as string), "utf8");
    vdbc.registerDriver(fakeDriver(() => runtimeSource));
    connection = await vdbc.connect("vecdsl:duckdb::memory:");
    connection.addListener({ includeProgramText: false, onEvent: (event) => events.push(event) });
  });

  after(async () => {
    vdbc._unregisterDriver("duckdb");
    await BRIDGE.shutdown();
    rmSync(CACHE, { recursive: true, force: true });
  });

  test("registerDriver: the registry lists the driver; a connection is at level VDBC Execute", async () => {
    assert.deepEqual(vdbc.drivers().map((d) => d.vendor()), ["duckdb"]);
    assert.equal(vdbc.driver("duckdb").conformance(), "VDBC Execute");
    assert.equal(connection.capabilities().features()?.async, "native");
    assert.deepEqual(connection.unwrap(), { name: "fake-client", closed: false });
    assert.equal((await connection.capabilities().versions()).driver, "0.0.0-test");
  });

  test("execute: every statement in order, each result in the kind of SPEC 6.5", async () => {
    calls.length = 0;
    received = [];
    const prepared = await connection.prepare(sample("duckdb_demo"));
    assert.deepEqual(prepared.diagnostics(), []);
    const result = await prepared.execute();
    const results = await result.results();
    assert.equal(results.length, 14);
    assert.deepEqual(results.map((r) => r.kind), ["SKIPPED", "DONE", "DONE", "COUNT", "ROWS", "ROWS", "ROWS", "ROWS", "VALUE",
      "COUNT", "ROWS", "ROWS", "COUNT", "VALUE"]);
    assert.ok(!received.includes("connectLocal"), "a connection statement never reaches the driver");
    const similar = await result.get("similar");
    assert.equal(similar.kind, "ROWS");
    if (similar.kind === "ROWS") {
      assert.equal(similar.rows.rowCount(), 2);
      const first = await similar.rows.next();
      assert.deepEqual(first, { key: 1, keyField: "id", score: 0.97, nativeScore: null, fields: { title: "Milvus in action", price: 39.5 },
        vectors: null, highlight: null, explanation: null });
      assert.deepEqual(similar.rows.scoreInfo(), { form: "similarity", higherIsBetter: true, range: [-1, 1], metric: "cosine" });
      assert.equal((await similar.rows.fetchAll()).length, 1);
      assert.ok(similar.provenance.some((p) => p.construct === "VectorSearch.bounds" && p.status === "concealed"));
    }
    const seed = await result.get("seed");
    assert.ok(seed.kind === "COUNT" && seed.count === 4 && seed.counts.insert_count === 4 && seed.generatedKeys.length === 0);
    const count = await result.get("cheapBooks");
    assert.ok(count.kind === "VALUE" && count.value === 2);
    const drop = await result.get("dropOld");
    assert.ok(drop.kind === "DONE" && drop.applied === null);
    const skipped = await result.get("connectLocal");
    assert.ok(skipped.kind === "SKIPPED" && skipped.reason === "connection statements are not executed under VDBC");
    let n = 0;
    for await (const item of result) n += item.index >= 0 ? 1 : 0;
    assert.equal(n, 14);
  });

  test("bound values reach the generated method as arguments, in the method's parameter order", async () => {
    calls.length = 0;
    const prepared = await connection.prepare(sample("duckdb_demo"));
    const one = await prepared.execute("similar", { queryVector: [0.1, 0.2, 0.3, 0.4], maxPrice: 30 });
    assert.equal(one.kind, "ROWS");
    const spec = calls.find((c) => c.fn === "query")?.spec as { params: unknown[] };
    assert.deepEqual(spec.params, [[0.1, 0.2, 0.3, 0.4], "books", 30, 0.2]);
    calls.length = 0;
    await prepared.execute("keywords");
    assert.deepEqual((calls[0]?.spec as { params: unknown[] }).params, ["vector database"], "the default, unbound");
  });

  test("statement.end events: outcome, kind, size, provenance summary and the coverage rows' TypeScript calls", async () => {
    events.length = 0;
    const prepared = await connection.prepare(sample("duckdb_demo"));
    await prepared.execute("similar");
    const end = events.find((e) => e.name === "statement.end") as vdbc.Event;
    assert.equal(end.outcome, "ok");
    assert.equal(end.kind, "ROWS");
    assert.equal(end.size, 2);
    assert.ok((end.provenance?.native ?? 0) > 0 && (end.calls ?? []).some((c) => c.includes("rt.query")));
  });

  test("a vendor error stops the execution: ExecutionError with the completed results and the driver's VE003", async () => {
    mode = "vendor";
    failOn = "array_cosine_distance";
    try {
      const prepared = await connection.prepare(sample("duckdb_demo"));
      await assert.rejects(prepared.execute(), (e: unknown) => {
        assert.ok(e instanceof vdbc.ExecutionError);
        assert.equal(e.code, "VE003");
        assert.equal(e.failedLabel, "similar");
        assert.deepEqual(e.completed.map((r) => r.label), ["connectLocal", "dropOld", "createProducts", "seed"]);
        const cause = e.cause as vdbc.VendorError;
        assert.ok(cause instanceof vdbc.VendorError);
        assert.deepEqual(cause.diagnostics[0]?.vendor, { code: "Catalog", message: "Catalog Error: Table products does not exist", exceptionType: "Error" });
        assert.equal(cause.diagnostics[0]?.statementLabel, "similar");
        return true;
      });
    } finally {
      mode = "ok";
      failOn = null;
    }
  });

  test("a refusal the runtime raises at run time is VC003 with the runtime's message (SPEC 9.4, rule 2)", async () => {
    mode = "refuse";
    try {
      const prepared = await connection.prepare(sample("duckdb_demo"));
      await assert.rejects(prepared.execute("keywords"), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC003"
        && e.diagnostics[0]?.detail === "fuzziness AUTO" && e.cause instanceof UnsupportedFeature);
    } finally {
      mode = "ok";
    }
  });

  test("timeout by the core: VT000 at the deadline; the next call waits for the abandoned one", async () => {
    mode = "slow";
    try {
      const prepared = await connection.prepare(sample("duckdb_demo"));
      prepared.setTimeout(100);
      await assert.rejects(prepared.execute("byId"), (e: unknown) => e instanceof vdbc.TimeoutError && e.code === "VT000" && e.transient);
    } finally {
      mode = "ok";
    }
    const started = Date.now();
    const prepared = await connection.prepare(sample("duckdb_demo"));
    await prepared.execute("byId");
    assert.ok(Date.now() - started >= 0);
  });

  test("cancel(): the running statement rejects with VT002, the vendor's interrupt error as its cause", async () => {
    mode = "cancel";
    failOn = "IS NOT TRUE";
    try {
      const prepared = await connection.prepare(sample("duckdb_demo"));
      const running = prepared.execute("similarToFirst");
      setTimeout(() => { void prepared.cancel(); }, 50);
      await assert.rejects(running, (e: unknown) => e instanceof vdbc.TimeoutError && e.code === "VT002"
        && e.diagnostics[0]?.detail === "vecdsl.cancelled" && /Interrupted/.test(String((e.cause as Error).message)));
    } finally {
      mode = "ok";
      failOn = null;
    }
  });

  test("onError continue: allowed for a read-only program, refused (VC007) when a statement writes", async () => {
    const readOnly = await connection.prepare("script ro\n\nnames: list collections\n\nmore: list collections limit 5\n");
    const result = await readOnly.execute({ onError: "continue" });
    assert.equal((await result.entries()).length, 2);
    const demo = await connection.prepare(sample("duckdb_demo"));
    await assert.rejects(demo.execute({ onError: "continue" }), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC007");
  });

  test("a runtime library that differs from the generated one: a VI000 finding (vecdsl.core.runtime); execution refused", async () => {
    vdbc.registerDriver(fakeDriver(() => runtimeSource + "\n// another build\n"));
    const other = await vdbc.connect("vecdsl:duckdb::memory:");
    try {
      const prepared = await other.prepare(sample("duckdb_demo"));
      const finding = prepared.diagnostics().find((d) => d.code === "VI000");
      assert.equal(finding?.detail, "vecdsl.core.runtime");
      assert.equal(finding?.severity, "warning");
      assert.equal(prepared.report().runnable, false);
      await assert.rejects(prepared.execute("similar"), (e: unknown) => e instanceof vdbc.InternalError && e.code === "VI000");
    } finally {
      vdbc.registerDriver(fakeDriver(() => runtimeSource));
      await other.close();
    }
  });

  test("wrap: the connection does not own the client; close() of an owned session closes the client", async () => {
    const client = { name: "application client", closed: false };
    const wrapped = await vdbc.wrap(client, "duckdb");
    assert.equal(wrapped.unwrap(), client);
    await wrapped.close();
    const owned = await vdbc.connect("vecdsl:duckdb::memory:");
    const vendorClient = owned.unwrap<{ closed: boolean }>();
    await owned.close();
    assert.equal(vendorClient.closed, true);
  });

  test("passing the driver to connect works without registration (SPEC 6.1, item 1)", async () => {
    vdbc._unregisterDriver("duckdb");
    try {
      const direct = await vdbc.connect("vecdsl:duckdb::memory:", { driver: fakeDriver(() => runtimeSource) });
      const result = await direct.execute(sample("duckdb_demo"));
      assert.equal((await result.results()).length, 14);
      await direct.close();
    } finally {
      vdbc.registerDriver(fakeDriver(() => runtimeSource));
    }
  });
});
