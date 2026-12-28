// T-EXEC-8 and T-CONN-6 in the TypeScript adapter (D33): core-owned deadlines measured through a real
// driver. The cases are vdbc-tck/tcklib/deadlines.py's; the steps and bounds are those of the Python adapter's
// vdbc-tck/tools/deadline_checks.py. ./execute.mjs registers the two checks with one hook line each and hands over its
// helpers; for a server target the TCP proxy is vdbc-tck/tools/stall_proxy.py, started with the Python of the server
// reset (host option python=, VECDSL_TCK_PYTHON, .venv-vdbc, else python).
import { spawn } from "node:child_process";
import { join } from "node:path";
import { createInterface } from "node:readline";

export const CHECKS = ["T-EXEC-8", "T-CONN-6"];
const BOUND_MS = 3000;
const VENDOR_GRACE_MS = 2000;
const CLOSE_GRACE_MS = 2000;
const STALL = { "deadline.statementMs": 3000, "deadline.closeMs": 3000, "deadline.validMs": 2000, "deadline.connectMs": 3000 };
const TRANSIENT_STOPS = ["VT000", "VT001", "VN000", "VN001", "VE001"];

class StallProxy {
  /** `connect` holds the ConnectOptions of the case; a `grpcPort` among its options is proxied too (`--also`). */
  static async start(h, url, mode, connect) {
    const proxy = new StallProxy();
    const grpc = connect?.options?.grpcPort;
    const also = Number.isInteger(grpc) ? ["--also", String(grpc)] : [];
    proxy.child = spawn(h.python, [join(h.ctx.ROOT, "vdbc-tck", "tools", "stall_proxy.py"), "--url", url, "--mode", mode, ...also],
      { stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
    proxy.lines = createInterface({ input: proxy.child.stdout })[Symbol.asyncIterator]();
    const first = await proxy.lines.next();
    proxy.answer = first.done ? { error: "the proxy did not start" } : JSON.parse(first.value);
    const mapped = proxy.answer.also?.[String(grpc)];
    proxy.connect = mapped === undefined ? connect : { ...connect, options: { ...connect.options, grpcPort: mapped } };
    return proxy;
  }

  get url() {
    return this.answer.url ?? null;
  }

  async freeze() {
    this.child.stdin.write("freeze\n");
    await this.lines.next();
  }

  async stop() {
    try { this.child.stdin.end(); } catch { /* gone */ }
    await new Promise((resolve) => {
      if (this.child.exitCode !== null) return resolve();
      const timer = setTimeout(() => { try { this.child.kill(); } catch { /* gone */ } resolve(); }, 10_000);
      this.child.once("exit", () => { clearTimeout(timer); resolve(); });
    });
  }
}

const since = (started) => performance.now() - started;

async function timedClose(connection) {
  const started = performance.now();
  await connection.close();
  return since(started);
}

function record(h, error) {
  h.ctx.RAISED.push([error.code, error?.constructor?.name ?? typeof error, error.transient, error.category]);
}

export async function checkExec8(url, caseId, h) {
  const target = h.vendorOf(url);
  return caseId.startsWith("slow") ? slow(url, target, h) : stall(url, target, h);
}

async function slow(url, target, h) {
  return h.withFresh(url, async (fresh) => {
    fresh.chdir({ "big.jsonl": h.slowRows() });
    const connection = await fresh.connect("db", { options: { "deadline.closeMs": STALL["deadline.closeMs"] } });
    const mode = connection.capabilities().features().timeout;
    const prepared = await connection.prepare(h.program("tck_slow"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    prepared.setTimeout(100);
    const started = performance.now();
    let failure = null;
    try {
      await prepared.execute("bulkLoad");
    } catch (error) {
      if (!(error instanceof h.ctx.vdbc.VdbcError)) throw error;
      record(h, error);
      failure = error;
    }
    const elapsed = since(started);
    if (failure === null) return ["fail", "the import finished within 100 ms; the check needs a slower statement"];
    const closing = await timedClose(connection);
    const limit = 100 + (mode === "vendor" ? VENDOR_GRACE_MS : 0) + BOUND_MS;
    const closeLimit = STALL["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS;
    const detail = failure.diagnostics?.[0]?.detail ?? null;
    const ok = failure.code === "VT000" && failure.transient === true && elapsed <= limit && closing <= closeLimit;
    return [ok ? "pass" : "fail", `${target} (features().timeout ${mode}): a bulk import of 100000 rows with setTimeout(100) `
      + `raised ${failure.code} (detail ${detail}, transient ${failure.transient}) after ${elapsed.toFixed(0)} ms (bound ${limit} ms); `
      + `close() returned after ${closing.toFixed(0)} ms (bound ${closeLimit} ms)`];
  });
}

async function stall(url, target, h) {
  if (!h.isServer(url)) return ["skip", `${target} is embedded: there is no network to stall (slow@ covers it)`];
  const proxy = await StallProxy.start(h, url, "forward", h.connectOptions(url, { options: { ...STALL } }));
  let failure = null;
  let elapsed = 0;
  let closing = 0;
  let first = null;
  try {
    if (proxy.url === null) return ["skip", `the URL names no host and port to proxy: ${proxy.answer.error}`];
    const connection = await h.ctx.vdbc.connect(proxy.url, proxy.connect);
    const prepared = await connection.prepare(h.program(h.readonlyProgram(target)));
    first = prepared.statements()[0].label;
    await prepared.execute(first); // the client's connection to the server goes through the proxy now
    await proxy.freeze();
    const started = performance.now();
    try {
      await prepared.execute(first);
      elapsed = since(started);
      await connection.close();
      return ["skip", `${target}: ${first} completed in ${elapsed.toFixed(0)} ms with the proxy frozen: the SDK reached the `
        + "server on a port the proxy does not carry"];
    } catch (error) {
      if (!(error instanceof h.ctx.vdbc.VdbcError)) throw error;
      record(h, error);
      elapsed = since(started);
      failure = error;
    }
    closing = await timedClose(connection);
  } finally {
    await proxy.stop();
  }
  const limit = STALL["deadline.statementMs"] + BOUND_MS;
  const closeLimit = STALL["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS;
  const detail = failure.diagnostics?.[0]?.detail ?? null;
  const ok = TRANSIENT_STOPS.includes(failure.code) && failure.transient === true && elapsed <= limit && closing <= closeLimit;
  return [ok ? "pass" : "fail", `${target}: ${first} with the server's answers stopped (no setTimeout, deadline.statementMs `
    + `${STALL["deadline.statementMs"]}) raised ${failure.code} (detail ${detail}) after ${elapsed.toFixed(0)} ms (bound ${limit} ms); `
    + `close() returned after ${closing.toFixed(0)} ms (bound ${closeLimit} ms)`];
}

export async function checkConn6(url, caseId, h) {
  const target = h.vendorOf(url);
  if (caseId.startsWith("bounded")) return bounded(url, target, h);
  if (!h.isServer(url)) return ["skip", `${target} is embedded: there is no server to hold the connection (bounded@ covers it)`];
  const proxy = await StallProxy.start(h, url, "blackhole", h.connectOptions(url, { options: { ...STALL } }));
  let opened = 0;
  let checked = 0;
  let closing = 0;
  let valid = null;
  try {
    if (proxy.url === null) return ["skip", `the URL names no host and port to proxy: ${proxy.answer.error}`];
    let started = performance.now();
    let connection;
    try {
      connection = await h.ctx.vdbc.connect(proxy.url, proxy.connect);
    } catch (error) {
      if (!(error instanceof h.ctx.vdbc.VdbcError)) throw error;
      record(h, error);
      const elapsed = since(started);
      const limit = STALL["deadline.connectMs"] + BOUND_MS;
      const ok = TRANSIENT_STOPS.includes(error.code) && error.transient === true && elapsed <= limit;
      return [ok ? "pass" : "fail", `${target}: connect to a server that never answers raised ${error.code} after `
        + `${elapsed.toFixed(0)} ms (bound ${limit} ms)`];
    }
    opened = since(started);
    started = performance.now();
    valid = await connection.isValid();
    checked = since(started);
    closing = await timedClose(connection);
  } finally {
    await proxy.stop();
  }
  if (valid === true) {
    return ["skip", `${target}: connect and isValid() succeeded through a proxy that never answers: the SDK reached the server `
      + "on a port the proxy does not carry (a gRPC or config port named apart from the URL)"];
  }
  const validLimit = STALL["deadline.validMs"] + BOUND_MS;
  const closeLimit = STALL["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS;
  const ok = valid === false && checked <= validLimit && closing <= closeLimit;
  return [ok ? "pass" : "fail", `${target}: connect to a server that never answers returned after ${opened.toFixed(0)} ms (the `
    + `SDK connects lazily); isValid() was ${valid} after ${checked.toFixed(0)} ms (bound ${validLimit} ms); close() returned `
    + `after ${closing.toFixed(0)} ms (bound ${closeLimit} ms)`];
}

async function bounded(url, target, h) {
  return h.withFresh(url, async (fresh) => {
    let started = performance.now();
    const connection = await fresh.connect("db", { options: { ...STALL } });
    const opened = since(started);
    started = performance.now();
    const valid = await connection.isValid(1000);
    const checked = since(started);
    const closing = await timedClose(connection);
    const limits = [STALL["deadline.connectMs"] + BOUND_MS, 1000 + BOUND_MS, STALL["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS];
    const ok = valid === true && opened <= limits[0] && checked <= limits[1] && closing <= limits[2];
    return [ok ? "pass" : "fail", `${target}: connect ${opened.toFixed(0)} ms (bound ${limits[0]}), isValid(1000) ${valid} after `
      + `${checked.toFixed(0)} ms (bound ${limits[1]}), close() ${closing.toFixed(0)} ms (bound ${limits[2]})`];
  });
}
