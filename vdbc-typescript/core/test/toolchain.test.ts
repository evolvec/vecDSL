// The toolchain bridge (SPEC 3.2; D15; vecdsl-cli/PROTOCOL.md): framing, ids, errors, restart, CRLF and the one-at-a-time
// lock, against the real jar and against a stand-in server for the framing cases the jar never produces.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { after, describe, test } from "node:test";
import { Toolchain, ToolchainFailure, javaMajor, resolveCommand } from "@vecdsl/driver/internal";
import { FAKE_SERVE, JAR, NEEDS_JAR, SAMPLES } from "./paths.js";

function java(): string {
  const home = process.env.JAVA_HOME;
  return home ? join(home, "bin", "java") : "java";
}

function realBridge(): Toolchain {
  const bridge = new Toolchain();
  bridge.configure({ command: [java(), "-jar", JAR as string, "serve"], jar: null, startTimeoutMs: 120_000 });
  return bridge;
}

function fakeBridge(mode: string, startTimeoutMs = 10_000): Toolchain {
  const bridge = new Toolchain();
  bridge.configure({ command: [process.execPath, FAKE_SERVE, mode], jar: null, startTimeoutMs });
  return bridge;
}

const sample = (name: string): string => readFileSync(join(SAMPLES, `${name}.vecDSL`), "utf8").replace(/\r\n/g, "\n");

describe("the bridge against the jar", { skip: NEEDS_JAR }, () => {
  const bridge = realBridge();
  const events: string[] = [];
  bridge.onEvent((name, data) => events.push(`${name}:${data.pid}`));
  after(() => bridge.shutdown());

  test("initialize describes the toolchain: protocol 1, build identity, 14 targets, IR versions", async () => {
    const answer = await bridge.initialize();
    assert.equal(answer.protocol, "1");
    assert.match(String(answer.build), /^sha256:[0-9a-f]{64}$/);
    assert.equal((answer.targets as unknown[]).length, 14);
    assert.deepEqual((answer.ir as { reads: string[] }).reads, ["1.0", "1.1"]);
    assert.equal(bridge.starts, 1);
    assert.equal(events.filter((e) => e.startsWith("toolchain.start")).length, 1);
  });

  test("prepare answers a result; ids increase; one process serves every request", async () => {
    const first = await bridge.request("prepare", { text: sample("duckdb_demo"), target: "duckdb" });
    assert.equal(first.admitted, true);
    assert.match(String(first.irHash), /^[0-9a-f]{64}$/);
    const second = await bridge.request("prepare", { text: sample("qdrant_demo"), target: "qdrant", host: "typescript", generate: true });
    assert.ok(Array.isArray((second.module as { files: unknown[] }).files));
    assert.equal(new Set(bridge.served.map((s) => s.pid)).size, 1);
    assert.equal(bridge.starts, 1);
  });

  test("a JSON-RPC error answer is a ToolchainFailure with its code (Invalid params -32602)", async () => {
    await assert.rejects(bridge.request("prepare", { text: "script s\n", target: "nowhere" }),
      (e: unknown) => e instanceof ToolchainFailure && e.rpcCode === -32602 && e.detail === "vecdsl.toolchain.error");
    await assert.rejects(bridge.request("nosuchmethod", {}), (e: unknown) => e instanceof ToolchainFailure && e.rpcCode === -32601);
    // the process survives a bad request
    assert.equal(bridge.starts, 1);
  });

  test("a program with errors is a result with diagnostics, not an error", async () => {
    const answer = await bridge.request("prepare", { text: "script broken\nx: drop\n", target: "qdrant", host: "python" });
    const diagnostics = answer.diagnostics as { severity: string; code: string; line: number }[];
    assert.equal(diagnostics[0]?.code, "org.eclipse.xtext.diagnostics.Diagnostic.Syntax");
    assert.equal(answer.ir, null);
  });

  test("the lock: concurrent requests are served one after the other, in arrival order", async () => {
    bridge.served.length = 0;
    const order: number[] = [];
    await Promise.all([1, 2, 3, 4].map(async (n) => {
      await bridge.request("prepare", { text: sample(n % 2 ? "duckdb_full" : "qdrant_full"), target: n % 2 ? "duckdb" : "qdrant" });
      order.push(n);
    }));
    assert.deepEqual(order, [1, 2, 3, 4]);
    for (let i = 0; i + 1 < bridge.served.length; i++) {
      assert.ok((bridge.served[i] as { endNs: bigint }).endNs <= (bridge.served[i + 1] as { beginNs: bigint }).beginNs);
    }
  });

  test("killed while idle: the next request restarts the process", async () => {
    const child = bridge.child;
    assert.ok(child);
    const keep = setInterval(() => undefined, 1000);
    await new Promise((resolve) => { child.once("exit", resolve); child.kill("SIGKILL"); });
    clearInterval(keep);
    const answer = await bridge.request("prepare", { text: sample("duckdb_demo"), target: "duckdb" });
    assert.equal(answer.admitted, true);
    assert.equal(bridge.starts, 2);
    assert.ok(events.some((e) => e.startsWith("toolchain.exit")));
  });

  test("killed in flight: the request fails (vecdsl.toolchain.exited); the next one restarts", async () => {
    bridge.afterSend = async (child) => {
      bridge.afterSend = null;
      await new Promise((resolve) => { child.once("exit", resolve); child.kill("SIGKILL"); });
    };
    await assert.rejects(bridge.request("prepare", { text: sample("duckdb_demo"), target: "duckdb" }),
      (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.exited");
    const answer = await bridge.request("prepare", { text: sample("duckdb_demo"), target: "duckdb" });
    assert.equal(answer.admitted, true);
    assert.equal(bridge.starts, 3);
  });
});

describe("framing, with a stand-in server", () => {
  test("CRLF line ends, a blank line and an answer to another id are read past", async () => {
    const bridge = fakeBridge("crlf");
    const answer = await bridge.request("prepare", { text: "x" });
    assert.deepEqual(answer.echo, { text: "x" });
    assert.equal(answer.id, 2, "initialize is id 1, the first request id 2");
    const next = await bridge.request("prepare", null);
    assert.equal(next.id, 3);
    await bridge.shutdown();
  });

  test("a line that is not JSON is a protocol failure", async () => {
    const bridge = fakeBridge("garbage");
    await assert.rejects(bridge.request("prepare", {}),
      (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.protocol");
    await bridge.shutdown();
  });

  test("an error answer of the toolchain (-32000) keeps its JSON-RPC code", async () => {
    const bridge = fakeBridge("plain");
    await assert.rejects(bridge.request("fail", {}), (e: unknown) => e instanceof ToolchainFailure && e.rpcCode === -32000);
    await bridge.shutdown();
  });

  test("a process that exits during a request fails it; the next request starts a new process", async () => {
    const bridge = fakeBridge("exit");
    await assert.rejects(bridge.request("prepare", {}),
      (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.exited" && /status 3/.test(e.message));
    await assert.rejects(bridge.request("prepare", {}), (e: unknown) => e instanceof ToolchainFailure);
    assert.equal(bridge.starts, 2);
  });

  test("no answer to initialize within startTimeoutMs is a timeout; another protocol is refused", async () => {
    const silent = fakeBridge("silent", 1500);
    await assert.rejects(silent.initialize(), (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.timeout");
    const other = fakeBridge("protocol2");
    await assert.rejects(other.initialize(), (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.protocol");
  });

  test("a validator refuses a toolchain (as the core does for another vecDSL range or coverage index)", async () => {
    const bridge = fakeBridge("plain");
    bridge.setValidator(() => { throw new ToolchainFailure("refused", "vecdsl.toolchain.coverage"); });
    await assert.rejects(bridge.initialize(), (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.coverage");
  });
});

describe("resolution of the command (D19)", () => {
  test("the option toolchain.command comes first", () => {
    const [command, origin] = resolveCommand({ command: ["x", "serve"], jar: null, startTimeoutMs: 1 });
    assert.deepEqual(command, ["x", "serve"]);
    assert.equal(origin, "option toolchain.command");
  });

  test("without java and without a jar: vecdsl.toolchain.not-found, naming the package and the options", () => {
    const saved = { PATH: process.env.PATH, JAVA_HOME: process.env.JAVA_HOME, VECDSL_CLI_JAR: process.env.VECDSL_CLI_JAR,
      VECDSL_TOOLCHAIN: process.env.VECDSL_TOOLCHAIN };
    process.env.PATH = "";
    delete process.env.JAVA_HOME;
    delete process.env.VECDSL_CLI_JAR;
    delete process.env.VECDSL_TOOLCHAIN;
    try {
      assert.throws(() => resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }),
        (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.not-found"
          && /@vecdsl\/toolchain-/.test(e.message) && /toolchain\.jar/.test(e.message) && /VECDSL_CLI_JAR/.test(e.message));
    } finally {
      process.env.PATH = saved.PATH;
      if (saved.JAVA_HOME !== undefined) process.env.JAVA_HOME = saved.JAVA_HOME;
      if (saved.VECDSL_CLI_JAR !== undefined) process.env.VECDSL_CLI_JAR = saved.VECDSL_CLI_JAR;
      if (saved.VECDSL_TOOLCHAIN !== undefined) process.env.VECDSL_TOOLCHAIN = saved.VECDSL_TOOLCHAIN;
    }
  });

  test("java 21 or later from the PATH with the jar named: java -jar <jar> serve", { skip: NEEDS_JAR }, () => {
    const major = javaMajor("java");
    assert.ok(major !== null && major >= 21, `java -version: ${spawnSync("java", ["-version"], { encoding: "utf8" }).stderr}`);
    const [command, origin] = resolveCommand({ command: null, jar: JAR, startTimeoutMs: 1 });
    assert.deepEqual(command.slice(-3), ["-jar", JAR, "serve"]);
    assert.match(origin, /^java from (JAVA_HOME|PATH) \(Java \d+\)/);
  });

  test("a named jar that does not exist is refused", () => {
    assert.throws(() => resolveCommand({ command: null, jar: "/nonexistent/vecdsl-cli.jar", startTimeoutMs: 1 }),
      (e: unknown) => e instanceof ToolchainFailure && /does not exist/.test(e.message));
  });

});

// The order explicit option, VECDSL_TOOLCHAIN, @vecdsl/toolchain, the platform package, java with the jar,
// against stand-in packages in a temporary node_modules (the bases argument of resolveCommand).
describe("resolution order with the toolchain packages", () => {
  const PLATFORM = `@vecdsl/toolchain-${process.platform}-${process.arch}`;
  const folders: string[] = [];
  const saved = { PATH: process.env.PATH, JAVA_HOME: process.env.JAVA_HOME, VECDSL_CLI_JAR: process.env.VECDSL_CLI_JAR,
    VECDSL_TOOLCHAIN: process.env.VECDSL_TOOLCHAIN };
  const restore = (): void => {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  };
  after(() => {
    restore();
    for (const folder of folders) rmSync(folder, { recursive: true, force: true });
  });

  /** A folder with node_modules holding the named stand-in packages; returns its resolution base. */
  function install(packages: Record<string, string>): string {
    const root = mkdtempSync(join(tmpdir(), "vecdsl-am-"));
    folders.push(root);
    for (const [name, body] of Object.entries(packages)) {
      const folder = join(root, "node_modules", ...name.split("/"));
      mkdirSync(folder, { recursive: true });
      writeFileSync(join(folder, "package.json"), JSON.stringify({ name, version: "0.1.0", main: "index.js" }));
      writeFileSync(join(folder, "index.js"), body);
    }
    return pathToFileURL(join(root, "noop.js")).href;
  }
  const platformBody = (word: string): string => `"use strict"; exports.VERSION = "0.1.0"; `
    + `exports.serveCommand = () => ["${word}", "serve"];`;
  const metaBody = `"use strict"; const VERSION = "0.1.0";
class ToolchainPackageError extends Error { constructor(m, c) { super(m); this.code = c; } }
function load() { try { return require("${PLATFORM}"); } catch (e) {
  throw new ToolchainPackageError("its platform package ${PLATFORM} is not installed", "VECDSL_TOOLCHAIN_MISSING"); } }
exports.serveCommand = () => load().serveCommand();
exports.resolve = () => { try { const p = load(); return { package: "${PLATFORM}", version: p.VERSION }; } catch { return null; } };`;
  const noJava = (): void => {
    process.env.PATH = "";
    delete process.env.JAVA_HOME;
    delete process.env.VECDSL_CLI_JAR;
  };

  test("toolchain.command comes before VECDSL_TOOLCHAIN and the packages", () => {
    const base = install({ "@vecdsl/toolchain": metaBody, [PLATFORM]: platformBody("meta") });
    process.env.VECDSL_TOOLCHAIN = join(fileURLPath(base), "node_modules", ...PLATFORM.split("/"));
    try {
      assert.deepEqual(resolveCommand({ command: ["x", "serve"], jar: null, startTimeoutMs: 1 }, [base])[0], ["x", "serve"]);
    } finally { restore(); }
  });

  test("VECDSL_TOOLCHAIN comes before @vecdsl/toolchain and names the folder in the origin", () => {
    const env = install({ [PLATFORM]: platformBody("from-env") });
    const base = install({ "@vecdsl/toolchain": metaBody, [PLATFORM]: platformBody("meta") });
    const folder = join(fileURLPath(env), "node_modules", ...PLATFORM.split("/"));
    process.env.VECDSL_TOOLCHAIN = folder;
    try {
      const [command, origin] = resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }, [base]);
      assert.deepEqual(command, ["from-env", "serve"]);
      assert.match(origin, /^environment VECDSL_TOOLCHAIN \(/);
    } finally { restore(); }
  });

  test("a VECDSL_TOOLCHAIN that names no toolchain package is refused, not passed over", () => {
    process.env.VECDSL_TOOLCHAIN = join(tmpdir(), "no-such-vecdsl-toolchain");
    try {
      assert.throws(() => resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }, []),
        (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.not-found"
          && /VECDSL_TOOLCHAIN/.test(e.message));
    } finally { restore(); }
  });

  test("@vecdsl/toolchain with its platform package gives the command, before java", () => {
    delete process.env.VECDSL_TOOLCHAIN;
    const base = install({ "@vecdsl/toolchain": metaBody, [PLATFORM]: platformBody("meta") });
    try {
      const [command, origin] = resolveCommand({ command: null, jar: JAR, startTimeoutMs: 1 }, [base]);
      assert.deepEqual(command, ["meta", "serve"]);
      assert.equal(origin, `package @vecdsl/toolchain (${PLATFORM} 0.1.0)`);
    } finally { restore(); }
  });

  test("the platform package alone is used when the meta package is absent", () => {
    delete process.env.VECDSL_TOOLCHAIN;
    const base = install({ [PLATFORM]: platformBody("platform") });
    try {
      const [command, origin] = resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }, [base]);
      assert.deepEqual(command, ["platform", "serve"]);
      assert.equal(origin, `package ${PLATFORM}`);
    } finally { restore(); }
  });

  test("@vecdsl/toolchain without its platform package falls through to java with the jar", { skip: NEEDS_JAR }, () => {
    delete process.env.VECDSL_TOOLCHAIN;
    const base = install({ "@vecdsl/toolchain": metaBody });
    try {
      const [command, origin] = resolveCommand({ command: null, jar: JAR, startTimeoutMs: 1 }, [base]);
      assert.deepEqual(command.slice(-3), ["-jar", JAR, "serve"]);
      assert.match(origin, /^java from (JAVA_HOME|PATH)/);
    } finally { restore(); }
  });

  test("nothing usable: the same failure as without the packages, saying what the meta package lacks", () => {
    delete process.env.VECDSL_TOOLCHAIN;
    const base = install({ "@vecdsl/toolchain": metaBody });
    noJava();
    try {
      assert.throws(() => resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }, [base]),
        (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.not-found"
          && /@vecdsl\/toolchain-/.test(e.message) && /toolchain\.jar/.test(e.message) && /VECDSL_CLI_JAR/.test(e.message)
          && /is installed but not usable/.test(e.message) && /no java in JAVA_HOME or on the PATH/.test(e.message));
    } finally { restore(); }
  });

  test("without any package, java or jar: unchanged detail and class", () => {
    delete process.env.VECDSL_TOOLCHAIN;
    noJava();
    try {
      assert.throws(() => resolveCommand({ command: null, jar: null, startTimeoutMs: 1 }, []),
        (e: unknown) => e instanceof ToolchainFailure && e.detail === "vecdsl.toolchain.not-found");
    } finally { restore(); }
  });
});

function fileURLPath(base: string): string {
  return fileURLToPath(new URL(".", base));
}
