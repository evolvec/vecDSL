#!/usr/bin/env node
// The TypeScript host adapter of the VDBC TCK (vdbc-tck/ADAPTER.md, protocol 1): it performs each case against the
// `@vecdsl/driver` core and reports what it observed; the unchanged runner compares the observations with the kit's
// expected values. A port of the Core part of vdbc-tck/tools/python_adapter.py.
//
// Usage (from the repository root, after `npm ci && npm run build` in vdbc-typescript/core):
//   python vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" --level core
//
// The toolchain is found as the core finds it (vdbc-typescript/core/README.md): set VECDSL_CLI_JAR to the vecdsl-cli
// jar, or pass --host-option jar=<path>. Other host options: cacheDir=<folder> (the module cache, default a fresh
// temporary folder per run), evidence=<folder> (where the adapter writes the toolchain lifecycle log, default
// vdbc-tck/work), observed=<file> (JSON Lines of the observed results of every results case).
//
// Checks without kit data (T-TC-1 to T-TC-3, T-PREP-6, T-GEN-2, T-ERR-2, T-ERR-3, T-HOST-1, T-INS-1 to T-INS-4,
// T-SEC-4) are verified here and answered pass or fail with the adapter's reason. Child Node processes are used where a
// check needs a fresh host process (one toolchain process per host process).
//
// Level Execute: the TypeScript drivers that are built (vdbc-typescript/drivers/<vendor>, `npm ci && npm
// run build` there) are registered at start; Execute checks of their vendors run through ./execute.mjs, the
// counterpart of the Python adapter's Execute part, with the run's --url:
//   python vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" --level execute \
//     --target duckdb --url vecdsl:duckdb::memory:
// An Execute case of a vendor without a built driver is answered skip with the reason.
//
// Server targets: with --url naming a Qdrant or PostgreSQL server, the adapter takes the server's inventory
// before each case and drops what the case created after it, with vdbc-tck/tcklib/servers.py run by
// ./server_reset.py (host option python=<interpreter>, else VECDSL_TCK_PYTHON, else .venv-vdbc, else python):
//   python vdbc-tck/run_tck.py --host typescript --adapter "node vdbc-typescript/tck/adapter.mjs" --level execute \
//     --target qdrant --url vecdsl:qdrant:http://localhost:6333
// Chroma and Weaviate: server targets as well (vecdsl:chroma:http://localhost:8000,
// vecdsl:weaviate:http://localhost:8080, gRPC on 50051), their branches in ./execute_chroma_weaviate.mjs.
// MongoDB and Vespa: server targets as well (vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true,
// vecdsl:vespa:http://127.0.0.1:8090 with the config server on 19071), their branches in ./execute_mongodb_vespa.mjs.
// OpenSearch and Redis: server targets as well (vecdsl:opensearch:http://localhost:9201,
// vecdsl:redis:redis://localhost:6379), their branches in ./execute_opensearch_redis.mjs.
import { spawn, spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync, appendFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { tmpdir } from "node:os";
import { basename, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import * as execute from "./execute.mjs";
import * as mongodbVespa from "./execute_mongodb_vespa.mjs";

const PROTOCOL = 1;
const ADAPTER = "vecdsl-typescript";
const ROOT = process.cwd();
const CORE = join(ROOT, "vdbc-typescript", "core");
const DIST = join(CORE, "dist");
const CORE_URL = pathToFileURL(join(DIST, "index.js")).href;
const BRIDGE_URL = pathToFileURL(join(DIST, "toolchain.js")).href;
const EVENTS_URL = pathToFileURL(join(DIST, "events.js")).href;
if (process.env.VECDSL_CLI_JAR) process.env.VECDSL_CLI_JAR = resolve(ROOT, process.env.VECDSL_CLI_JAR);

let vdbc = null;
let IMPORT_ERROR = null;
try {
  vdbc = await import(CORE_URL);
} catch (error) {
  IMPORT_ERROR = `the @vecdsl/driver core cannot be loaded from ${DIST} (npm ci && npm run build in vdbc-typescript/core): ${error}`;
}
// Every connection of a case gets Vespa's configUrl from VECDSL_VESPA_CONFIG_URL when it is set, as the
// Python adapter applies server_options at each of its connects (the default is the URL's host with 19071)
if (vdbc !== null) vdbc = mongodbVespa.withServerOptions(vdbc);
/** The TypeScript drivers registered at start, and why the others are not. */
const DRIVERS = vdbc !== null ? await execute.registerDrivers(vdbc, ROOT) : { registered: [], missing: {} };

const SELF_CHECKS = ["T-TC-1", "T-TC-2", "T-TC-3", "T-PREP-6", "T-GEN-1", "T-GEN-2", "T-ERR-2", "T-ERR-3", "T-HOST-1", "T-INS-1",
  "T-INS-2", "T-INS-3", "T-INS-4", "T-SEC-4"];
const STEP_CHECKS = ["G3-1", "G3-2", "G3-3", "T-LVL-2", "T-VER-1", "T-REG-1", "T-PREP-1", "T-PREP-2", "T-PREP-3",
  "T-PREP-4", "T-PREP-5", "T-SEC-1", "T-BIND-1", "T-BIND-2", "T-BIND-3", "T-BIND-4", "T-BIND-5", "T-RS-2", "T-PROV-1",
  "T-PROV-2", "T-CAP-1", "T-CAP-2", "T-CAP-3"];
const NOT_YET = {
  "T-API-2": "not applicable to TypeScript (stubtest of the Python sketch); the TypeScript counterpart is tsc --strict "
    + "of vdbc-typescript/core/test/conformance.ts",
};
const SPEC_CODES = {
  VP000: false, VV000: false, VV001: false, VV002: false, VC001: false, VC002: false, VC003: false, VC004: false,
  VC005: false, VC006: false, VC007: false, VB001: false, VB002: false, VB003: false, VB004: false, VB005: false,
  VE000: false, VE001: true, VE002: false, VE003: false, VN000: true, VN001: true, VN002: false, VN003: false,
  VN004: false, VT000: true, VT001: true, VT002: true, VS000: false, VS001: false, VI000: false,
};
const TARGETS_LINE = /^targets\s*\[([^\]]*)\]\s*$/;
let JAR = process.env.VECDSL_CLI_JAR ?? null;
/** Host option observed=<file>: the observed results of every results case (T-RS-1, T-EXEC-1) are appended to the file as
 * JSON Lines, so runs can be compared value by value (run-to-run differences). */
let OBSERVED = null;
/** Every VDBC error any case raised: [code, class name, transient, category]. */
const RAISED = [];

function log(message) {
  process.stderr.write(message + "\n");
}

// ---------------------------------------------------------------------------------------------- views

function targetsOf(text) {
  for (const line of text.split(/\r?\n/)) {
    const match = TARGETS_LINE.exec(line.trim());
    if (match) return match[1].split(",").map((t) => t.trim()).filter(Boolean);
  }
  return [];
}

/** The text with its targets line replaced by `targets [ t ]` (removed for null), line numbers kept. */
function withTargets(text, target) {
  const lines = text.split(/(?<=\n)/);
  const clause = target !== null ? `targets [ ${target} ]` : "";
  for (let i = 0; i < lines.length; i++) {
    const body = lines[i].replace(/\r?\n$/, "");
    if (TARGETS_LINE.test(body.trim())) {
      lines[i] = clause + lines[i].slice(body.length);
      return lines.join("");
    }
  }
  if (target === null) return text;
  for (let i = 0; i < lines.length; i++) {
    const body = lines[i].replace(/\r?\n$/, "");
    if (body.startsWith("script ")) {
      lines[i] = `${body} ${clause}` + lines[i].slice(body.length);
      return lines.join("");
    }
  }
  return text;
}

function labelOf(index, label) {
  return label !== null && label !== undefined ? label : `#${index + 1}`;
}

function diagnosticView(d) {
  return {
    severity: d.severity, code: d.code, detail: d.detail, source: d.source, message: d.message,
    statement: d.statementIndex === null ? null : { index: d.statementIndex, label: d.statementLabel },
    construct: d.construct, line: d.range ? d.range.line : null, column: d.range ? d.range.column : null,
  };
}

function raisedView(error) {
  if (vdbc !== null && error instanceof vdbc.VdbcError) {
    const recorded = error instanceof vdbc.ExecutionError && error.cause instanceof vdbc.VdbcError ? error.cause : error;
    RAISED.push([recorded.code, recorded.constructor.name, recorded.transient, recorded.category]);
    const first = error.diagnostics[0] ?? null;
    const statement = first !== null && first.statementIndex !== null ? { index: first.statementIndex, label: first.statementLabel } : null;
    const view = {
      code: error.code, category: error.category, message: error.message, transient: error.transient, statement,
      parameter: error.parameter ?? null, diagnostics: error.diagnostics.map(diagnosticView), class: error.constructor.name,
    };
    if (error instanceof vdbc.ExecutionError) {
      view.failedIndex = error.failedIndex;
      view.failedLabel = error.failedLabel;
      view.completed = error.completed.map((r) => labelOf(r.index, r.label));
    }
    if (error.cause !== undefined && error.cause !== null) {
      view.cause = { type: error.cause?.constructor?.name ?? typeof error.cause, message: String(error.cause?.message ?? error.cause) };
    }
    if (first !== null && first.vendor !== null) {
      view.vendor = { code: first.vendor.code, message: first.vendor.message, exceptionType: first.vendor.exceptionType };
    }
    return view;
  }
  return {
    code: null, category: null, message: `${error?.constructor?.name ?? "Error"}: ${error?.message ?? error}`,
    transient: null, statement: null, parameter: null, diagnostics: [],
    traceback: String(error?.stack ?? "").split("\n").slice(0, 4),
  };
}

function constructsView(entries) {
  return entries.map(([c, s, p]) => (p ? [c, s, "pending"] : [c, s]));
}

function provenanceView(statement) {
  const entries = statement.provenance.map((e) => [e.construct, e.status, Boolean(e.generationPending)]);
  return {
    label: labelOf(statement.index, statement.label), statement: statement.construct, constructs: constructsView(entries),
    sha256: [...new Set(statement.provenance.map((e) => e.coverage.indexSha256))].sort(),
  };
}

function reportView(report) {
  const statements = report.statements.map((s) => {
    const entries = [];
    for (const [bucket, pending] of [[s.native, false], [s.concealed, false], [s.unsupported, false], [s.pending, true],
      [s.notApplicable, false]]) {
      // a row in the concealed list is concealed for this statement even when the row itself is native
      for (const row of bucket) entries.push([row.construct, bucket === s.concealed ? 'concealed' : row.status, pending]);
    }
    return { label: labelOf(s.index, s.label), statement: s.construct, constructs: constructsView(entries), runnable: s.runnable };
  });
  return { runnable: report.runnable, statements };
}

function scoreView(prepared) {
  const found = [];
  for (const statement of prepared.statements()) {
    const info = prepared._scoreInfo(statement.index);
    if (info === null) continue;
    found.push({
      index: statement.index, label: statement.label,
      score: { form: info.form, higherIsBetter: info.higherIsBetter, range: info.range !== null ? [...info.range] : null },
      metric: info.metric,
    });
  }
  return found;
}

function preparedViews(prepared, observe) {
  const views = { diagnostics: prepared.diagnostics().map(diagnosticView) };
  if (observe.includes("irHash")) views.irHash = prepared._irHash();
  if (observe.includes("provenance")) views.provenance = prepared.statements().map(provenanceView);
  if (observe.includes("parameters")) {
    views.parameters = prepared.parameters().map((p) => ({ name: p.name, type: p.type, hasDefault: p.hasDefault, default: p.default }));
  }
  if (observe.includes("statements")) {
    views.statements = prepared.statements().map((s) => ({
      index: s.index, label: labelOf(s.index, s.label), construct: s.construct, kind: s.kind, parameters: [...s.parameters],
    }));
  }
  if (observe.includes("scoreInfo")) views.scoreInfo = scoreView(prepared);
  return views;
}

function capabilitiesView(caps, observe) {
  const views = { capabilities: { vendor: caps.target(), features: caps.features() === null ? null : "declared" } };
  const summary = caps.coverage();
  if (observe.includes("rows")) {
    views.rows = caps.rows().map((r) => ({ construct: r.construct, status: r.status, pending: r.pending, reason: r.reason }));
  }
  if (observe.includes("coverage")) {
    views.coverage = {
      vendor: summary.vendor, source: summary.source, sha256: summary.sha256, rows: summary.rows,
      counts: { ...summary.byStatus, pending: summary.pending },
    };
  }
  return views;
}

/** A JSON value of a case converted to the host type of the parameter (ADAPTER.md, "Values"). */
function toHost(value) {
  if (value !== null && typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === 1
    && value.$host === "non-json") {
    return function nonJson() { return 0; };
  }
  return value;
}

function toJson(value) {
  if (value instanceof Float32Array || value instanceof Float64Array) return Array.from(value);
  if (typeof value === "bigint") return Number(value);
  return value;
}

// ---------------------------------------------------------------------------------------------- the step runner

class Session {
  constructor(inputs) {
    this.inputs = inputs;
    this.connection = null;
    this.prepared = null;
    this.tmpFolder = null;
    this.cwd = null;
  }

  tmp() {
    if (this.tmpFolder === null) this.tmpFolder = mkdtempSync(join(tmpdir(), "vdbc-tck-case-"));
    return this.tmpFolder;
  }

  expand(url) {
    if (url.includes("{connection}")) url = url.replaceAll("{connection}", String(this.inputs.connection ?? ""));
    return url.includes("{tmp}") ? url.replaceAll("{tmp}", this.tmp().replaceAll("\\", "/")) : url;
  }

  programText() {
    const program = this.inputs.program;
    if (!program) return null;
    if ("text" in program) return String(program.text);
    // read as the Python adapter reads it (universal newlines): a checkout with CRLF line ends gives the same text
    return readFileSync(join(ROOT, program.path), "utf8").replace(/\r\n/g, "\n");
  }

  target() {
    if (this.inputs.target) return String(this.inputs.target);
    const listed = targetsOf(this.programText() ?? "");
    return listed.length > 0 ? listed[0] : "duckdb";
  }

  async connect() {
    if (this.connection === null) {
      const url = this.inputs.connection ?? "core";
      this.connection = url === "core" ? vdbc._coreConnection(this.target()) : await vdbc.connect(this.expand(url));
    }
    return this.connection;
  }

  fixture(files, cwd) {
    const folder = join(this.tmp(), "fixture");
    mkdirSync(join(folder, cwd), { recursive: true });
    for (const file of files) cpSync(join(ROOT, file), join(folder, basename(file)));
    this.cwd = process.cwd();
    process.chdir(join(folder, cwd));
  }

  async close() {
    if (this.connection !== null) {
      try {
        await this.connection.close();
      } catch (error) {
        log(`close failed: ${error}`);
      }
    }
    if (this.cwd !== null) process.chdir(this.cwd);
    if (this.tmpFolder !== null) {
      // Windows: an embedded engine may still hold a file of the folder for a moment (LanceDB, DuckDB); a folder that
      // cannot be removed is left in the temporary folder and logged, never a failure of the case
      try {
        rmSync(this.tmpFolder, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 });
      } catch (error) {
        log(`the case folder ${this.tmpFolder} could not be removed: ${error}`);
      }
    }
  }
}

async function perform(caseMessage) {
  const inputs = caseMessage.inputs;
  const observe = [...(caseMessage.observe ?? [])];
  const session = new Session(inputs);
  const steps = [];
  const observed = { steps };
  try {
    for (const step of inputs.steps ?? []) {
      const op = step.op;
      const entry = { op, ok: false, raised: null };
      steps.push(entry);
      try {
        if (op === "fixture") {
          session.fixture([...(step.files ?? [])], String(step.cwd ?? "."));
        } else if (op === "connect") {
          if (session.connection !== null) await session.connection.close();
          session.connection = await vdbc.connect(session.expand(step.url), step.options ? { options: step.options } : {});
        } else if (op === "prepare" || op === "prepareIr") {
          const options = step.options ?? {};
          const prepareOptions = { concealed: options.concealed ?? "allow", nativeScore: Boolean(options.nativeScore ?? false) };
          const connection = await session.connect();
          if (op === "prepare") {
            let text = session.programText();
            if ("targets" in step) text = withTargets(text ?? "", step.targets);
            session.prepared = await connection.prepare(text, prepareOptions);
          } else {
            const document = JSON.parse(readFileSync(join(ROOT, step.ir), "utf8"));
            session.prepared = await connection.prepareIr(document, prepareOptions);
          }
          Object.assign(entry, preparedViews(session.prepared, observe));
        } else if (op === "bind") {
          session.prepared.bind(step.name, toHost(step.value));
        } else if (op === "bindings") {
          const values = session.prepared._effectiveBindings(step.statement);
          entry.bindings = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, toJson(v)]));
        } else if (op === "execute") {
          const options = step.options ?? {};
          if (options.timeoutMs !== undefined && options.timeoutMs !== null) session.prepared.setTimeout(Number(options.timeoutMs));
          const executeOptions = { onError: options.onError ?? "stop" };
          const executed = step.statement !== undefined && step.statement !== null
            ? await session.prepared.execute(step.statement, undefined, executeOptions)
            : await session.prepared.execute(executeOptions);
          if (observe.includes("results") || observe.includes("execution")) {
            const view = await resultsView(executed);
            observed.results = view;
            entry.results = view;
          }
        } else if (op === "rollback") {
          await (await session.connect()).rollback();
        } else if (op === "commit") {
          await (await session.connect()).commit();
        } else if (op === "check") {
          const report = await vdbc.capabilities(session.target()).check(session.programText() ?? "");
          entry.report = reportView(report);
        } else if (op === "capabilities") {
          Object.assign(entry, capabilitiesView(vdbc.capabilities(session.target()), observe));
        } else {
          throw new Error(`unknown step ${JSON.stringify(op)}`);
        }
        entry.ok = true;
      } catch (error) {
        entry.raised = raisedView(error);
        if (op === "prepare" || op === "prepareIr") entry.diagnostics = [];
        if (op === "execute" && vdbc !== null && error instanceof vdbc.ExecutionError) {
          observed.results = {
            statements: await Promise.all(error.completed.map(resultView)),
            errors: [{ index: error.failedIndex, label: error.failedLabel, code: error.code }],
          };
        }
        break;
      }
    }
  } finally {
    await session.close();
  }
  return observed;
}

async function resultView(result) {
  const view = { index: result.index, label: result.label, construct: result.construct, kind: result.kind };
  if (result.kind === "ROWS") {
    const hits = [...result.rows._all()];
    view.rows = hits.map((h) => ({ key: h.key, score: h.score, fields: JSON.parse(JSON.stringify(h.fields)) }));
    view.keyField = hits.length > 0 ? hits[0].keyField : null;
  } else if (result.kind === "COUNT") {
    view.count = result.count;
    view.counts = { ...result.counts };
    if (result.generatedKeys.length > 0) view.generatedKeys = [...result.generatedKeys];
  } else if (result.kind === "VALUE") {
    view.value = JSON.parse(JSON.stringify(result.value ?? null));
  } else if (result.kind === "DONE") {
    view.applied = result.applied;
  } else if (result.kind === "BATCH") {
    view.results = await Promise.all(result.items.map(resultView));
  } else {
    view.reason = result.reason;
  }
  view.provenance = constructsView(result.provenance.map((e) => [e.construct, e.status, Boolean(e.generationPending)]));
  return view;
}

async function resultsView(executed) {
  if (vdbc !== null && executed instanceof vdbc.ExecutionResult) {
    const entries = await executed.entries();
    return {
      statements: await Promise.all((await executed.results()).map(resultView)),
      errors: entries.filter((e) => e.failed).map((e) => ({ index: e.index, label: e.label, code: e.error.code })),
    };
  }
  return { statements: [await resultView(executed)], errors: [] };
}

// ---------------------------------------------------------------------------------------------- self checks

/** Run a script (an ES module) in a fresh Node process (a host process of its own) and read the JSON it prints last. */
async function child(script, env = {}, timeoutMs = 600_000, cwd = ROOT, nodeArgs = []) {
  const environment = { ...process.env, ...(JAR ? { VECDSL_CLI_JAR: JAR } : {}), ...env };
  for (const [key, value] of Object.entries(environment)) if (value === undefined) delete environment[key];
  return new Promise((resolvePromise, reject) => {
    const proc = spawn(process.execPath, [...nodeArgs, "--input-type=module", "-e", script],
      { cwd, env: environment, stdio: ["ignore", "pipe", "pipe"] });
    let out = "";
    let err = "";
    proc.stdout.on("data", (chunk) => { out += chunk; });
    proc.stderr.on("data", (chunk) => { err += chunk; });
    const timer = setTimeout(() => proc.kill("SIGKILL"), timeoutMs);
    proc.on("close", (status) => {
      clearTimeout(timer);
      const lines = out.split("\n").filter((l) => l.trim());
      if (status !== 0 || lines.length === 0) {
        reject(new Error(`child process failed (status ${status}): ${err.slice(-1500)}`));
        return;
      }
      try {
        resolvePromise(JSON.parse(lines[lines.length - 1]));
      } catch (error) {
        reject(new Error(`child process printed no JSON: ${lines[lines.length - 1].slice(0, 300)}`));
      }
    });
  });
}

const CHILD_PRELUDE = `
import { readFileSync } from "node:fs";
import { join } from "node:path";
const vdbc = await import(${JSON.stringify(CORE_URL)});
const { BRIDGE } = await import(${JSON.stringify(BRIDGE_URL)});
const EVENTS = [];
vdbc.addListener({ includeProgramText: false, onEvent(event) { EVENTS.push([event.name, String(event.timestampNs), event.target, [...event.codes], event.size]); } });
const LOG = [];
function note(text) { LOG.push(new Date().toISOString().slice(11, 19) + " " + text); }
function program(name) { return readFileSync(join("spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\\r\\n/g, "\\n"); }
`;

const TC1 = CHILD_PRELUDE + `
const first = vdbc._coreConnection("duckdb");
await first.prepare(program("duckdb_demo"));
const pid1 = BRIDGE.pid;
note("prepare on connection 1 (duckdb): toolchain process " + pid1 + " started, starts=" + BRIDGE.starts);
const second = vdbc._coreConnection("qdrant");
await second.prepare(program("qdrant_demo"));
note("prepare on connection 2 (qdrant): toolchain process " + BRIDGE.pid + ", starts=" + BRIDGE.starts);
await vdbc.prepare(program("lancedb_demo"), "lancedb");
note("detached prepare (lancedb): toolchain process " + BRIDGE.pid + ", starts=" + BRIDGE.starts);
const third = vdbc._coreConnection("milvus");
await third.prepare(program("milvus_demo"));
const pid4 = BRIDGE.pid;
note("prepare on connection 3 (milvus): toolchain process " + pid4 + ", starts=" + BRIDGE.starts);
const started = EVENTS.filter((e) => e[0] === "toolchain.start");
console.log(JSON.stringify({ starts: BRIDGE.starts, pids: [...new Set(BRIDGE.served.map((s) => s.pid))].sort(), pid1, pid4,
  startEvents: started.length, log: LOG }));
`;

const TC2 = CHILD_PRELUDE + `
// the toolchain process does not keep Node alive while it is idle; the waits for a killed process here need a timer
const keepAlive = setInterval(() => undefined, 1000);
const LIFE = [];
BRIDGE.onEvent((name, data) => LIFE.push([name, data.pid]));
const connection = vdbc._coreConnection("duckdb");
await connection.prepare(program("duckdb_demo"));
const pid1 = BRIDGE.pid;
note("toolchain process " + pid1 + " started by the first prepare (starts=" + BRIDGE.starts + ")");
const idle = BRIDGE.child;
await new Promise((resolve) => { idle.once("exit", resolve); idle.kill("SIGKILL"); });
note("toolchain process " + pid1 + " killed while idle and waited for");
await connection.prepare(program("duckdb_full"));
const pid2 = BRIDGE.pid;
note("next prepare restarted it: process " + pid2 + " (starts=" + BRIDGE.starts + ")");
await BRIDGE.initialize();
note("before the in-flight step the bridge runs process " + BRIDGE.pid + " (the restarted one: " + (BRIDGE.pid === pid2) + ")");
BRIDGE.afterSend = async (proc) => {
  BRIDGE.afterSend = null; // one kill: a restart's initialize request is never the target
  await new Promise((resolve) => { proc.once("exit", resolve); proc.kill("SIGKILL"); });
  note("toolchain process " + proc.pid + " killed after the request was sent, and waited for");
};
let inFlight = null;
const qdrant = vdbc._coreConnection("qdrant");
try {
  await qdrant.prepare(program("qdrant_demo"));
} catch (error) {
  inFlight = { code: error.code, class: error.constructor.name, message: error.message };
  note("the prepare in flight raised " + error.code + " (" + error.constructor.name + "): " + error.message);
}
BRIDGE.afterSend = null;
await qdrant.prepare(program("qdrant_demo"));
const pid3 = BRIDGE.pid;
note("next prepare restarted it again: process " + pid3 + " (starts=" + BRIDGE.starts + ")");
note("lifecycle events with process ids: " + JSON.stringify(LIFE));
console.log(JSON.stringify({ pids: [pid1, pid2, pid3], starts: BRIDGE.starts, inFlight,
  exitEvents: EVENTS.filter((e) => e[0] === "toolchain.exit").length,
  startEvents: EVENTS.filter((e) => e[0] === "toolchain.start").length, log: LOG }));
clearInterval(keepAlive);
`;

const TC3 = CHILD_PRELUDE + `
const a = vdbc._coreConnection("duckdb");
const b = vdbc._coreConnection("qdrant");
await a.prepare(program("duckdb_demo"));
note("warm-up prepare served by process " + BRIDGE.pid);
EVENTS.length = 0;
BRIDGE.served.length = 0;
const outcomes = {};
async function run(name, connection, sample) {
  try {
    const statement = await connection.prepare(program(sample));
    outcomes[name] = { ok: true, statements: statement.statements().length };
  } catch (error) {
    outcomes[name] = { ok: false, error: String(error) };
  }
}
await Promise.all([run("a", a, "duckdb_full"), run("b", b, "qdrant_full")]);
const prepares = EVENTS.filter((e) => e[0] === "prepare.start" || e[0] === "prepare.end").map((e) => [e[0], e[1], e[2]]);
for (const [name, stamp, target] of prepares) note("event " + name + " " + target + " at " + stamp);
const served = BRIDGE.served.map((s) => [s.method, String(s.beginNs), String(s.endNs)]);
for (const [method, begin, end] of served) note("toolchain request " + method + " served from " + begin + " to " + end);
const serveLog = BRIDGE.stderrLines().filter((line) => line.includes(" prepare "));
console.log(JSON.stringify({ outcomes, events: prepares, served, serveLog: serveLog.slice(-8), starts: BRIDGE.starts, log: LOG }));
`;

async function checkTc(check, evidence) {
  const script = { "T-TC-1": TC1, "T-TC-2": TC2, "T-TC-3": TC3 }[check];
  const cacheFolder = mkdtempSync(join(tmpdir(), "vdbc-tck-tc-"));
  const logPath = join(evidence, `toolchain-${check}.serve.typescript.log`);
  rmSync(logPath, { force: true });
  const env = { XDG_CACHE_HOME: cacheFolder, LOCALAPPDATA: cacheFolder, VECDSL_TOOLCHAIN_LOG: logPath, VECDSL_EVENTS: undefined };
  let result;
  try {
    result = await child(script, env);
  } finally {
    rmSync(cacheFolder, { recursive: true, force: true });
  }
  appendFileSync(join(evidence, "toolchain-lifecycle-typescript.log"), `== ${check}\n${(result.log ?? []).join("\n")}\n`, "utf8");
  if (check === "T-TC-1") {
    const ok = result.starts === 1 && result.startEvents === 1 && result.pids.length === 1 && result.pid1 === result.pid4;
    return [ok ? "pass" : "fail", `four prepares on three connections and the registry: ${result.starts} toolchain start(s), `
      + `process ids ${JSON.stringify(result.pids)}`];
  }
  if (check === "T-TC-2") {
    const pids = result.pids;
    const inFlight = result.inFlight ?? {};
    const ok = new Set(pids).size === 3 && result.starts === 3 && inFlight.code === "VI000" && inFlight.class === "InternalError";
    return [ok ? "pass" : "fail", `killed while idle, the next prepare restarted it; killed in flight, the prepare raised `
      + `${inFlight.code} (${inFlight.class}); processes ${JSON.stringify(pids)}, ${result.starts} starts`];
  }
  const outcomes = result.outcomes;
  const events = result.events.map((e) => e[0]);
  const served = result.served.map(([m, b, e]) => [m, BigInt(b), BigInt(e)]);
  let sequential = true;
  for (let i = 0; i + 1 < served.length; i++) if (served[i][2] > served[i + 1][1]) sequential = false;
  const alternating = JSON.stringify(events) === JSON.stringify(["prepare.start", "prepare.end", "prepare.start", "prepare.end"]);
  const ok = Object.values(outcomes).every((o) => o.ok) && Object.keys(outcomes).length === 2 && alternating && sequential;
  return [ok ? "pass" : "fail", `two concurrent prepares: ${JSON.stringify(Object.keys(outcomes).filter((k) => outcomes[k].ok).sort())} `
    + `succeeded; events ${JSON.stringify(events)}; ${served.length} toolchain requests, served one after the other: ${sequential}`];
}

function conformanceSamples() {
  const folder = join(ROOT, "spec", "conformance");
  return readdirSync(folder).sort()
    .filter((name) => existsSync(join(folder, name, "ir.json")) && existsSync(join(folder, name, "program.vecDSL")))
    .map((name) => join(folder, name));
}

function indexTargets() {
  return readdirSync(join(ROOT, "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index")).filter((n) => n.endsWith(".json"))
    .map((n) => n.slice(0, -5)).sort();
}

const LITERAL = String.raw`("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')`;
const REFUSAL = new RegExp(String.raw`\brt\.unsupported\(\s*` + LITERAL + String.raw`\s*,\s*` + LITERAL + String.raw`\s*\)`, "g");
const RUNTIME_FILE = /^vecdsl(?:[A-Z][A-Za-z0-9]*Runtime|Shapes)\.ts$/;

/** Every refusal call the generators wrote into the generated TypeScript program files of every sample, for every
 * target, is a VC003 finding of the core, and executing its statement is refused before any vendor call. */
async function checkPrep6() {
  const targets = indexTargets();
  let calls = 0, findings = 0, refused = 0, skippedStatements = 0, programs = 0;
  const problems = [];
  const unplannedList = [];
  const samples = conformanceSamples();
  for (const sample of samples) {
    const text = readFileSync(join(sample, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
    for (const target of targets) {
      const programText = withTargets(text, target === "duckdb" ? null : target);
      // Every environment variable resolves, so that the binding part of the pre-flight check passes and the refusal
      // is what execution reports.
      const connection = vdbc._coreConnection(target, () => "set");
      let prepared;
      try {
        prepared = await connection.prepare(programText);
      } catch (error) {
        problems.push(`${basename(sample)}@${target}: prepare raised ${error.code}`);
        await connection.close();
        continue;
      }
      programs++;
      const module = prepared._state().module;
      if (module === null) {
        unplannedList.push(`${basename(sample)}@${target}`);
        await connection.close();
        continue;
      }
      let inFiles = 0;
      for (const entry of module.manifest.files ?? []) {
        const name = String(entry.path).split("/").pop();
        if (!name.endsWith(".ts") || RUNTIME_FILE.test(name)) continue;
        inFiles += [...readFileSync(join(module.folder, entry.path), "utf8").matchAll(REFUSAL)].length;
      }
      const found = prepared.diagnostics().filter((d) => d.code === "VC003");
      calls += inFiles;
      findings += found.length;
      if (inFiles !== found.length) problems.push(`${basename(sample)}@${target}: ${inFiles} refusal calls, ${found.length} VC003 findings`);
      for (const statement of new Set(found.map((d) => d.statementIndex))) {
        if (statement === null) {
          problems.push(`${basename(sample)}@${target}: a VC003 finding names no statement`);
          continue;
        }
        const info = prepared.statement(statement);
        const first = info.findings.find((d) => ["VC001", "VC002", "VC003"].includes(d.code));
        try {
          await prepared.execute(statement);
          problems.push(`${basename(sample)}@${target} ${info.label}: execute did not raise`);
        } catch (error) {
          if (info.kind === "SKIPPED") {
            skippedStatements++;
            if (error.code !== "VC005") problems.push(`${basename(sample)}@${target} ${info.label}: a connection statement raised ${error.code}`);
          } else if (error.code !== first.code) {
            problems.push(`${basename(sample)}@${target} ${info.label}: execute raised ${error.code}, expected ${first.code}`);
          } else {
            refused++;
          }
        }
      }
      await connection.close();
    }
  }
  let reason = `${programs} programs prepared of ${samples.length * targets.length} (samples x targets): ${calls} refusal calls in `
    + `the generated TypeScript program files, ${findings} VC003 findings at prepare; ${refused} statements refused in the `
    + `pre-flight check, ${skippedStatements} connection statements (never executed, no vendor call)`;
  if (unplannedList.length > 0) {
    reason += `; ${unplannedList.length} programs have no generated module because the toolchain's generator failed (a VI000 `
      + `finding at prepare, execution refused): ${unplannedList.join(", ")}`;
  }
  if (problems.length > 0) return ["fail", `${reason}; problems: ${problems.slice(0, 5).join("; ")}`];
  return ["pass", reason];
}

/** T-GEN-1: for every sample of org.ftn.vecDSL.tests/samples without its targets line (as the samples job
 * gives it to the generators) and every target, the module the core prepares holds exactly the files `vecdsl gen
 * --target all --lang ts` writes for that target, byte for byte (the core's own vecdsl-manifest.json and
 * vecdsl-refusals.json aside). One jar run per sample (28), one prepare per sample and target (392) in a child process.
 * A pair the core refuses at prepare has no module and is counted, not compared. */
const GEN1 = CHILD_PRELUDE + `
import { mkdtempSync, readdirSync, statSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { spawnSync } from "node:child_process";
const OWN = new Set(["vecdsl-manifest.json", "vecdsl-refusals.json"]);
function files(folder, prefix = "") {
  const found = [];
  for (const name of readdirSync(folder).sort()) {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) found.push(...files(path, prefix + name + "/"));
    else found.push(prefix + name);
  }
  return found;
}
const jar = process.env.VECDSL_CLI_JAR;
const samples = join("org.ftn.vecDSL.tests", "samples");
const work = mkdtempSync(join(tmpdir(), "vdbc-tck-gen1-"));
const out = { samples: 0, pairs: 0, compared: 0, files: 0, refused: [], problems: [] };
try {
  for (const name of readdirSync(samples).filter((n) => n.endsWith(".vecDSL")).sort()) {
    out.samples++;
    const text = readFileSync(join(samples, name), "utf8").replace(/\\r\\n/g, "\\n").split("\\n")
      .filter((line) => !/^targets \\[[^\\]]*\\]$/.test(line)).join("\\n");
    const source = join(work, name);
    writeFileSync(source, text, "utf8");
    const generated = join(work, name + ".gen");
    const run = spawnSync("java", ["-jar", jar, "gen", source, "--target", "all", "--lang", "ts", "-o", generated], { encoding: "utf8" });
    if (run.status !== 0) { out.problems.push(name + ": vecdsl gen exit " + run.status + " " + (run.stderr || "").slice(-200)); continue; }
    for (const target of readdirSync(generated).filter((t) => statSync(join(generated, t)).isDirectory()).sort()) {
      out.pairs++;
      let prepared;
      try {
        prepared = await vdbc._coreConnection(target).prepare(text);
      } catch (error) {
        out.refused.push(name + "@" + target + " " + (error.code ?? error.constructor.name));
        continue;
      }
      const folder = prepared._state().module?.folder;
      if (!folder) { out.refused.push(name + "@" + target + " no module"); continue; }
      const mine = files(folder).filter((f) => !OWN.has(f));
      const theirs = files(join(generated, target)).map((f) => target + "/" + f);
      if (JSON.stringify(mine) !== JSON.stringify(theirs)) {
        out.problems.push(name + "@" + target + ": files differ: module " + JSON.stringify(mine.filter((f) => !theirs.includes(f)))
          + ", gen " + JSON.stringify(theirs.filter((f) => !mine.includes(f))));
        continue;
      }
      for (const file of mine) {
        out.files++;
        if (!readFileSync(join(folder, file)).equals(readFileSync(join(generated, file)))) out.problems.push(name + "@" + target + ": " + file + " differs");
      }
      out.compared++;
    }
  }
} finally {
  rmSync(work, { recursive: true, force: true });
}
console.log(JSON.stringify(out));
`;

async function checkGen1() {
  {
    const result = await child(GEN1, { VECDSL_EVENTS: undefined,
      VECDSL_CLI_JAR: JAR ?? join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar") }, 1_800_000);
    const reason = `${result.samples} samples, ${result.pairs} pairs of sample and target: ${result.compared} modules equal to `
      + `\`vecdsl gen --lang ts\` (${result.files} files), ${result.refused.length} refused at prepare`
      + (result.refused.length > 0 ? ` (${result.refused.slice(0, 3).join("; ")})` : "");
    if (result.problems.length > 0 || result.compared === 0) {
      return ["fail", `${reason}; ${result.problems.length} problems: ${result.problems.slice(0, 4).join("; ")}`.slice(0, 600)];
    }
    return ["pass", reason];
  }
}

/** T-GEN-2: a layout-only change hits the module cache and calls no generator; another target or another key part
 * misses; an ahead-of-time module whose manifest matches is loaded without the generator, one whose manifest differs
 * in a key part is not. Run in a child process with a fresh cache. */
const GEN2 = CHILD_PRELUDE + `
import { mkdtempSync, mkdirSync, writeFileSync, cpSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
const cache = await import(${JSON.stringify(pathToFileURL(join(DIST, "cache.js")).href)});
const cacheDir = mkdtempSync(join(tmpdir(), "vdbc-tck-gen2-cache-"));
const aotDir = mkdtempSync(join(tmpdir(), "vdbc-tck-gen2-aot-"));
const connection = await vdbc.connect("vecdsl:duckdb::memory:", { toolchain: { cacheDir, aotDir } });
const generated = () => BRIDGE.served.filter((s) => s.method === "prepare").length;
const out = {};
const text = program("duckdb_demo");
let before = BRIDGE.served.length;
const first = await connection.prepare(text);
out.first = { cache: EVENTS.filter((e) => e[0] === "prepare.end").pop()[3].slice(-1)[0], requests: BRIDGE.served.length - before };
before = BRIDGE.served.length;
const relaid = text.split("\\n").map((line) => line.replace(/^(\\s*)/, "$1  ")).join("\\n") + "\\n\\n// layout only\\n";
const second = await connection.prepare(relaid);
out.layout = { cache: EVENTS.filter((e) => e[0] === "prepare.end").pop()[3].slice(-1)[0], requests: BRIDGE.served.length - before,
  sameHash: first._irHash() === second._irHash() };
before = BRIDGE.served.length;
const other = vdbc._coreConnection("lancedb");
await other.prepare(text.replace(/^targets.*$/m, ""));
out.target = { cache: EVENTS.filter((e) => e[0] === "prepare.end").pop()[3].slice(-1)[0], requests: BRIDGE.served.length - before };
const state = first._state();
const key = new cache.Key(state.irHash, state.target, "typescript", state.toolchain, state.build);
out.keyParts = {
  same: cache.lookup(cacheDir, key) !== null,
  toolchain: cache.lookup(cacheDir, new cache.Key(state.irHash, state.target, "typescript", state.toolchain + "-other", state.build)) !== null,
  host: cache.lookup(cacheDir, new cache.Key(state.irHash, state.target, "python", state.toolchain, state.build)) !== null,
  build: cache.lookup(cacheDir, new cache.Key(state.irHash, state.target, "typescript", state.toolchain, state.build + "-other")) !== null,
};
// ahead of time: the module's folder becomes an AOT module; the cache is emptied so only the AOT directory can serve it
const aotModule = join(aotDir, "duckdb_demo");
cpSync(state.module.folder, aotModule, { recursive: true });
for (const name of readdirSync(cacheDir)) cpSync(join(cacheDir, name), join(tmpdir(), "vdbc-tck-gen2-moved-" + name), { recursive: true });
const { rmSync } = await import("node:fs");
for (const name of readdirSync(cacheDir)) rmSync(join(cacheDir, name), { recursive: true, force: true });
before = BRIDGE.served.length;
await connection.prepare(text);
out.aot = { cache: EVENTS.filter((e) => e[0] === "prepare.end").pop()[3].slice(-1)[0], requests: BRIDGE.served.length - before };
// a manifest that differs in a key part (the toolchain version) is not loaded
for (const name of readdirSync(cacheDir)) rmSync(join(cacheDir, name), { recursive: true, force: true });
const manifestPath = join(aotModule, "vecdsl-manifest.json");
const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
manifest.toolchain = manifest.toolchain + "-other";
writeFileSync(manifestPath, JSON.stringify(manifest, null, 1));
before = BRIDGE.served.length;
await connection.prepare(text);
out.aotOther = { cache: EVENTS.filter((e) => e[0] === "prepare.end").pop()[3].slice(-1)[0], requests: BRIDGE.served.length - before };
rmSync(cacheDir, { recursive: true, force: true });
rmSync(aotDir, { recursive: true, force: true });
console.log(JSON.stringify(out));
`;

async function checkGen2() {
  const result = await child(GEN2, { VECDSL_EVENTS: undefined });
  const ok = result.first.cache === "cache.miss" && result.first.requests === 2
    && result.layout.cache === "cache.hit" && result.layout.requests === 1 && result.layout.sameHash
    && result.target.cache === "cache.miss" && result.target.requests === 2
    && result.keyParts.same && !result.keyParts.toolchain && !result.keyParts.host && !result.keyParts.build
    && result.aot.cache === "cache.aot" && result.aot.requests === 1
    && result.aotOther.cache === "cache.miss" && result.aotOther.requests === 2;
  return [ok ? "pass" : "fail", `first prepare ${result.first.cache} (${result.first.requests} toolchain requests); layout-only `
    + `change ${result.layout.cache} (${result.layout.requests} request, no generation, same IR hash ${result.layout.sameHash}); `
    + `another target ${result.target.cache}; cache lookup with another toolchain version, host or build: `
    + `${result.keyParts.toolchain || result.keyParts.host || result.keyParts.build ? "found" : "miss"}; ahead-of-time module `
    + `${result.aot.cache} (${result.aot.requests} request, no generation); ahead-of-time manifest with another toolchain `
    + `version ${result.aotOther.cache} (${result.aotOther.requests} requests)`];
}

/** Raise every VDBC error the core can raise at level Core and check its code, class, category and transient flag
 * against SPEC 8.2 and 11; every error the run raised before is checked too. */
async function checkErr2() {
  const expectedClass = {
    VP: "PrepareError", VV: "PrepareError", VC004: "PrepareError", VC005: "CapabilityError", VC001: "CapabilityError",
    VC002: "CapabilityError", VC003: "CapabilityError", VC006: "CapabilityError", VC007: "CapabilityError",
    VB: "BindingError", VN: "ConnectionError", VS: "StateError", VI: "InternalError", VE: "VendorError", VT: "TimeoutError",
  };
  const categories = { VP: "parse", VV: "validation", VC: "capability", VB: "binding", VN: "connection", VS: "state",
    VI: "internal", VE: "vendor", VT: "timeout" };
  const provoked = {};
  const attempt = async (name, action) => {
    try {
      await action();
      provoked[name] = null;
    } catch (error) {
      if (!(error instanceof vdbc.VdbcError)) throw error;
      provoked[name] = error;
    }
  };
  const text = (name) => readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
  const tck = (name) => readFileSync(join(ROOT, "vdbc-tck", "programs", name), "utf8").replace(/\r\n/g, "\n");
  const duck = vdbc._coreConnection("duckdb");
  await attempt("VP000", () => duck.prepare("script broken\nx: drop\n"));
  await attempt("VV000", () => duck.prepare(text("wf_recall_one")));
  await attempt("VV001", () => duck.prepare(text("linking_unknown_field")));
  await attempt("VV002", () => duck.prepareIr(JSON.parse(tck("T-VER-1/ir-2.0.json"))));
  await attempt("VC004", () => vdbc._coreConnection("milvus").prepare(tck("T-PREP-1/program.vecDSL")));
  await attempt("VC005", () => vdbc.connect("vecdsl:novendor:x"));
  await attempt("VC005 execute", async () => (await duck.prepare(text("duckdb_demo"))).execute("createProducts"));
  await attempt("VC002", async () => (await vdbc._coreConnection("qdrant").prepare(tck("T-PREP-4/program.vecDSL"))).execute("grouped"));
  await attempt("VC006", async () => (await duck.prepare(tck("T-PREP-5/program.vecDSL"), { concealed: "deny" })).execute("similar"));
  await attempt("VC007 rollback", () => duck.rollback());
  await attempt("VC007 continue", async () => (await duck.prepare(text("duckdb_demo"))).execute({ onError: "continue" }));
  await attempt("VC007 native score", () => duck.prepare(text("duckdb_demo"), { nativeScore: true }));
  await attempt("VB001", async () => (await duck.prepare(tck("T-BIND-1/program.vecDSL"))).bind("nope", 1));
  await attempt("VB002", async () => (await duck.prepare(tck("T-BIND-2/program.vecDSL"))).bind("n", 1.5));
  await attempt("VB003", async () => (await duck.prepare(tck("T-BIND-3/program.vecDSL"))).execute("similar"));
  await attempt("VB005", async () => (await duck.prepare(tck("T-BIND-4/program.vecDSL"))).bind("queryVector", [0.1]));
  await attempt("VN000", () => vdbc.connect("not-a-url"));
  await attempt("VN002", () => vdbc.connect("vecdsl:qdrant:http://localhost:6333", { options: { apiKey: "secret" } }));
  await attempt("VN002 url", () => vdbc.connect("vecdsl:qdrant:http://user:secret@localhost:6333"));
  const closed = vdbc._coreConnection("duckdb");
  await closed.close();
  await attempt("VS000", () => closed.prepare(text("duckdb_demo")));
  let refusal = null;
  search:
  for (const sample of conformanceSamples()) {
    for (const target of ["qdrant", "redis", "pinecone"]) {
      const prepared = await vdbc._coreConnection(target).prepare(withTargets(readFileSync(join(sample, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n"), target));
      for (const statement of prepared.statements()) {
        const codes = statement.findings.filter((d) => ["VC001", "VC002", "VC003"].includes(d.code)).map((d) => d.code);
        if (codes.length > 0 && codes[0] === "VC003" && statement.kind !== "SKIPPED") {
          refusal = [prepared, statement.index];
          break search;
        }
      }
    }
  }
  if (refusal !== null) await attempt("VC003", () => refusal[0].execute(refusal[1]));
  const internalResult = await child(`
const vdbc = await import(${JSON.stringify(CORE_URL)});
try {
  await vdbc.prepare("script s\\n", "duckdb", { command: ["/nonexistent/vecdsl", "serve"] });
  console.log(JSON.stringify({ code: null }));
} catch (e) {
  console.log(JSON.stringify({ code: e.code, class: e.constructor.name, transient: e.transient, category: e.category, message: e.message }));
}`, { VECDSL_EVENTS: undefined });
  const problems = [];
  const seen = [];
  for (const [name, error] of Object.entries(provoked)) {
    if (error === null) {
      problems.push(`${name}: nothing raised`);
      continue;
    }
    seen.push([error.code, error.constructor.name, error.transient, error.category]);
    if (!name.startsWith(error.code)) problems.push(`${name}: raised ${error.code}`);
  }
  if (internalResult.code !== "VI000") problems.push(`missing toolchain: raised ${internalResult.code}`);
  else seen.push([internalResult.code, internalResult.class, internalResult.transient, internalResult.category]);
  for (const [code, cls, transient, category] of [...seen, ...RAISED]) {
    if (!(code in SPEC_CODES)) {
      problems.push(`${code} is not a code of SPEC 8.2`);
      continue;
    }
    if (transient !== SPEC_CODES[code]) problems.push(`${code} has transient ${transient}`);
    const want = expectedClass[code] ?? expectedClass[code.slice(0, 2)];
    if (want && cls !== want) problems.push(`${code} raised as ${cls}, expected ${want}`);
    if (category !== categories[code.slice(0, 2)]) problems.push(`${code} has category ${category}`);
  }
  for (const cls of ["PrepareError", "CapabilityError", "BindingError", "VendorError", "ConnectionError", "TimeoutError",
    "StateError", "InternalError", "ExecutionError"]) {
    if (!(vdbc[cls].prototype instanceof vdbc.VdbcError)) problems.push(`${cls} does not derive from VdbcError`);
  }
  if (!(vdbc.VdbcError.prototype instanceof Error)) problems.push("VdbcError does not derive from Error");
  const codes = [...new Set([...seen, ...RAISED].map((s) => s[0]))].sort();
  if (refusal === null) problems.push("no statement with a VC003 finding was found to execute");
  const reason = `${Object.keys(provoked).length + 1} errors provoked and ${RAISED.length} raised by earlier cases; codes `
    + `${codes.join(", ")}; each in SPEC 8.2 with its transient flag, category and the class vdbc.d.ts gives its category`;
  return problems.length > 0 ? ["fail", `${reason}; problems: ${problems.slice(0, 6).join("; ")}`] : ["pass", reason];
}

async function checkErr3() {
  let checked = 0;
  const problems = [];
  const texts = [
    ["duckdb", readFileSync(join(ROOT, "spec/conformance/wf_recall_one/program.vecDSL"), "utf8").replace(/\r\n/g, "\n")],
    ["duckdb", readFileSync(join(ROOT, "spec/conformance/syntax_params_order/program.vecDSL"), "utf8").replace(/\r\n/g, "\n")],
    ["qdrant", readFileSync(join(ROOT, "vdbc-tck/programs/T-PREP-4/program.vecDSL"), "utf8").replace(/\r\n/g, "\n")],
    ["oracledb", withTargets(readFileSync(join(ROOT, "spec/conformance/milvus_demo/program.vecDSL"), "utf8").replace(/\r\n/g, "\n"), "oracledb")],
  ];
  for (const [target, text] of texts) {
    let diagnostics;
    try {
      diagnostics = [...(await vdbc._coreConnection(target).prepare(text)).diagnostics()];
    } catch (error) {
      diagnostics = [...error.diagnostics];
    }
    for (const d of diagnostics) {
      const lsp = d.toLspDiagnostic();
      checked++;
      const start = lsp.range.start;
      if (d.range === null || start.line !== d.range.line - 1 || start.character !== d.range.column - 1) {
        problems.push(`${d.code}: range ${JSON.stringify(lsp.range)} for ${JSON.stringify(d.range)}`);
      }
      if (lsp.code !== d.detail || lsp.source !== "vecdsl" || lsp.data.vdbc !== d.code) {
        problems.push(`${d.code}: code ${lsp.code}, source ${lsp.source}, data ${JSON.stringify(lsp.data)}`);
      }
      if (d.coverage !== null && lsp.data.coverage.construct !== d.coverage.construct) problems.push(`${d.code}: coverage row missing from data`);
      const projected = d.toIrDiagnostic();
      if (projected.code !== d.detail || projected.line !== d.range.line) problems.push(`${d.code}: projection 1 ${JSON.stringify(projected)}`);
    }
  }
  const reason = `${checked} diagnostics projected to LSP (zero-based range, code = detail, source vecdsl, data.vdbc)`;
  return problems.length > 0 ? ["fail", `${reason}; ${problems.slice(0, 4).join("; ")}`] : ["pass", reason];
}

async function checkHost() {
  const versions = await vdbc.capabilities("duckdb").versions();
  if (versions.host !== process.versions.node) return ["fail", `versions().host is ${versions.host}, Node is ${process.versions.node}`];
  // An older Node, when one is installed (nvm, a node20 binary); otherwise the guard is run with process.versions.node
  // replaced by 20.11.1 before the core is loaded.
  const older = ["node20", "node18"].map((name) => spawnSync(name, ["--version"], { encoding: "utf8" })).find((r) => r.status === 0);
  let completed;
  let how;
  if (older) {
    completed = spawnSync(older.stdout.trim().startsWith("v20") ? "node20" : "node18", ["--input-type=module", "-e", `await import(${JSON.stringify(CORE_URL)});`], { encoding: "utf8" });
    how = `an installed Node ${older.stdout.trim()} refused to load the core`;
  } else {
    const simulated = `Object.defineProperty(process, "versions", { value: { ...process.versions, node: "20.11.1" } });
await import(${JSON.stringify(CORE_URL)});`;
    completed = spawnSync(process.execPath, ["--input-type=module", "-e", simulated], { encoding: "utf8" });
    how = "no Node below 22 is installed here, so the load guard was run with process.versions.node set to 20.11.1; it refused";
  }
  const lines = (completed.stderr ?? "").trim().split("\n").filter((l) => /^Error: .*requires Node 22 or later/.test(l));
  const refused = completed.status !== 0 && lines.length > 0;
  if (!refused) return ["fail", `the core loaded below the minimum: ${(completed.stderr ?? "").slice(-300)}`];
  return ["pass", `versions().host = ${versions.host}; ${how}: ${lines[0].trim()}`];
}

function collector(includeProgramText = false) {
  const events = [];
  return { includeProgramText, events, onEvent(event) { events.push(event); } };
}

async function checkIns1() {
  const connection = vdbc._coreConnection("duckdb");
  const listener = collector();
  connection.addListener(listener);
  const prepared = await connection.prepare(readFileSync(join(ROOT, "spec/conformance/duckdb_demo/program.vecDSL"), "utf8").replace(/\r\n/g, "\n"));
  try {
    await prepared.execute("createProducts");
  } catch { /* VC005 at level Core */ }
  await connection.close();
  const names = listener.events.map((e) => e.name);
  const wanted = ["prepare.start", "prepare.end", "execute.start", "error", "connection.close"];
  return [JSON.stringify(names) === JSON.stringify(wanted) ? "pass" : "fail", `events of prepare, execute and close: ${JSON.stringify(names)}`];
}

async function checkIns2() {
  const folder = mkdtempSync(join(tmpdir(), "vdbc-tck-ins2-"));
  let result;
  let files;
  try {
    result = await child(`
import { readFileSync } from "node:fs";
import { join } from "node:path";
const vdbc = await import(${JSON.stringify(CORE_URL)});
const { BRIDGE } = await import(${JSON.stringify(BRIDGE_URL)});
const events = await import(${JSON.stringify(EVENTS_URL)});
await vdbc._coreConnection("duckdb").prepare(readFileSync(join(process.env.VDBC_ROOT, "spec", "conformance", "duckdb_demo", "program.vecDSL"), "utf8"));
const listeners = events.globalListeners().length;
await BRIDGE.shutdown();
console.log(JSON.stringify({ listeners }));`, { VECDSL_EVENTS: undefined, VDBC_ROOT: ROOT }, 600_000, folder);
    files = readdirSync(folder).sort();
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
  const ok = result.listeners === 0 && files.length === 0;
  return [ok ? "pass" : "fail", `a prepare with no listener registered: ${result.listeners} listeners, files written in the `
    + `working folder: ${files.length > 0 ? files.join(", ") : "none"}`];
}

async function checkIns3() {
  const manifest = JSON.parse(readFileSync(join(CORE, "package.json"), "utf8"));
  const declared = Object.keys({ ...(manifest.dependencies ?? {}), ...(manifest.optionalDependencies ?? {}), ...(manifest.peerDependencies ?? {}) });
  const otel = declared.filter((name) => name.toLowerCase().includes("opentelemetry") || name.startsWith("@opentelemetry/"));
  // Every module the core's load resolves, through a resolve hook (module.registerHooks, Node 22.15 and later); on an
  // older Node 22 the import graph of dist/ is read instead (every specifier of every module the entry point reaches).
  const result = await child(`
import * as nodeModule from "node:module";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
const seen = [];
if (typeof nodeModule.registerHooks === "function") {
  nodeModule.registerHooks({ resolve(specifier, context, nextResolve) { const r = nextResolve(specifier, context); seen.push(r.url); return r; } });
  await import(${JSON.stringify(CORE_URL)});
} else {
  const queue = [${JSON.stringify(CORE_URL)}];
  while (queue.length > 0) {
    const url = queue.shift();
    if (seen.includes(url)) continue;
    seen.push(url);
    if (!url.startsWith("file:")) continue;
    for (const m of readFileSync(fileURLToPath(url), "utf8").matchAll(/(?:^|\\n)\\s*(?:import|export)[^"']*?from\\s*["']([^"']+)["']|import\\(["']([^"']+)["']\\)|^import\\s*["']([^"']+)["']/gm)) {
      const spec = m[1] ?? m[2] ?? m[3];
      queue.push(spec.startsWith(".") ? new URL(spec, url).href : spec);
    }
  }
}
console.log(JSON.stringify({ loaded: seen.filter((url) => url.toLowerCase().includes("opentelemetry")), count: seen.length }));`,
  { VECDSL_EVENTS: undefined });
  const ok = otel.length === 0 && result.loaded.length === 0 && result.count > 0;
  return [ok ? "pass" : "fail", `declared runtime dependencies ${declared.length > 0 ? declared.join(", ") : "none"}; `
    + `${result.count} modules resolved by loading the core, OpenTelemetry modules among them: `
    + `${result.loaded.length > 0 ? result.loaded.join(", ") : "none"}`];
}

/** T-INS-4 (SPEC 13, item 5): the recorder on by VECDSL_EVENTS and in code (with and without the program-text flag) in
 * a fresh process; every line has v, session, seq, name and timestamp_ns; a prepare writes prepare.start and
 * prepare.end with cache; no line holds a sentinel of a bound value, a literal, a URL or a credential variable; the
 * program text appears only in the recorder that has the flag. */
async function checkIns4(inputs) {
  const sentinels = inputs.sentinels;
  const programText = inputs.program.text;
  const folder = mkdtempSync(join(tmpdir(), "vdbc-tck-ins4-"));
  const files = { env: join(folder, "env.jsonl"), code: join(folder, "code.jsonl"), consent: join(folder, "consent.jsonl") };
  try {
    await child(`
const vdbc = await import(${JSON.stringify(CORE_URL)});
vdbc.addListener(new vdbc.JsonLinesRecorder(${JSON.stringify(files.code)}));
const connection = await vdbc.connect(${JSON.stringify(`vecdsl:qdrant:http://${sentinels.url}:6333`)}, { options: { apiKeyEnv: ${JSON.stringify(sentinels.variable)} } });
connection.addListener(new vdbc.JsonLinesRecorder(${JSON.stringify(files.consent)}, true));
const prepared = await connection.prepare(${JSON.stringify(programText)});
prepared.bind("title", ${JSON.stringify(sentinels.bound)});
let code = null;
try { await prepared.execute(); } catch (error) { code = error.code; }
await connection.close();
console.log(JSON.stringify({ code }));`, { VECDSL_EVENTS: files.env, [sentinels.variable]: sentinels.credential });
    const problems = [];
    const read = (path) => readFileSync(path, "utf8").split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l));
    const recorded = { env: read(files.env), code: read(files.code), consent: read(files.consent) };
    for (const [name, lines] of Object.entries(recorded)) {
      if (lines.length === 0) problems.push(`${name}: no line`);
      lines.forEach((line, i) => {
        for (const key of ["v", "session", "seq", "name", "timestamp_ns"]) if (!(key in line)) problems.push(`${name} line ${i + 1}: no ${key}`);
        if (line.seq !== i + 1) problems.push(`${name} line ${i + 1}: seq ${line.seq}`);
        if (line.v !== 1) problems.push(`${name} line ${i + 1}: v ${line.v}`);
      });
      const end = lines.find((l) => l.name === "prepare.end");
      if (!lines.some((l) => l.name === "prepare.start") || !end || !("cache" in end)) problems.push(`${name}: no prepare.start, or no prepare.end with cache`);
      const raw = readFileSync(files[name], "utf8");
      for (const key of ["bound", "url", "credential"]) if (raw.includes(sentinels[key])) problems.push(`${name}: holds the ${key} sentinel`);
      const withText = lines.filter((l) => l.program_text);
      if (name === "consent") {
        if (withText.length === 0) problems.push("consent: no program text with the flag");
        for (const line of lines) {
          if (line.program_text) continue;
          if (JSON.stringify(line).includes(sentinels.literal)) problems.push(`consent: the literal outside program_text (${line.name})`);
        }
      } else {
        if (withText.length > 0) problems.push(`${name}: program text without the flag`);
        if (raw.includes(sentinels.literal)) problems.push(`${name}: holds the literal sentinel`);
      }
    }
    const sessions = new Set([...recorded.env, ...recorded.code, ...recorded.consent].map((l) => l.session));
    if (sessions.size !== 1) problems.push(`${sessions.size} session ids in one process`);
    const reason = `recorders by VECDSL_EVENTS (${recorded.env.length} lines), in code (${recorded.code.length} lines) and on the `
      + `connection with the program-text flag (${recorded.consent.length} lines); prepare.end cache `
      + `${recorded.env.find((l) => l.name === "prepare.end")?.cache}; sentinels of the bound value, URL host, credential and literal `
      + "checked in every file";
    return problems.length > 0 ? ["fail", `${reason}; problems: ${problems.slice(0, 6).join("; ")}`] : ["pass", reason];
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

async function checkSec4() {
  const sentinelText = "SENTINEL-VALUE-7f3a";
  const sentinelVector = [0.123456789, 0.987654321, 0.5, 0.25];
  const text = readFileSync(join(ROOT, "vdbc-tck/programs/T-BIND-5/program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
  const plain = collector(false);
  const consenting = collector(true);
  const connection = vdbc._coreConnection("duckdb");
  connection.addListener(plain);
  connection.addListener(consenting);
  const prepared = await connection.prepare(text);
  prepared.bind("queryText", sentinelText);
  prepared.bind("queryVector", sentinelVector);
  for (const statement of ["keywords", "similar", null]) {
    try {
      if (statement === null) await prepared.execute();
      else await prepared.execute(statement);
    } catch { /* VC005 at level Core */ }
  }
  await connection.close();
  const events = await import(EVENTS_URL);
  const dump = events.stringify(plain.events.map(events.eventJson));
  const leaked = [sentinelText, "0.123456789", "0.987654321"].filter((v) => dump.includes(v));
  const withText = consenting.events.filter((e) => e.programText);
  const withoutText = plain.events.filter((e) => e.programText);
  const ok = leaked.length === 0 && withoutText.length === 0 && withText.length > 0;
  return [ok ? "pass" : "fail", `${plain.events.length} events: bound values found ${leaked.length > 0 ? leaked.join(", ") : "none"}; `
    + `program text in ${withoutText.length} events without consent and ${withText.length} with consent`];
}

async function selfCheck(check, evidence, inputs) {
  if (check === "T-TC-1" || check === "T-TC-2" || check === "T-TC-3") return checkTc(check, evidence);
  if (check === "T-PREP-6") return checkPrep6();
  if (check === "T-GEN-1") return checkGen1();
  if (check === "T-GEN-2") return checkGen2();
  if (check === "T-ERR-2") return checkErr2();
  if (check === "T-ERR-3") return checkErr3();
  if (check === "T-HOST-1") return checkHost();
  if (check === "T-INS-1") return checkIns1();
  if (check === "T-INS-2") return checkIns2();
  if (check === "T-INS-3") return checkIns3();
  if (check === "T-INS-4") return checkIns4(inputs);
  return checkSec4();
}

// ---------------------------------------------------------------------------------------------- the loop

function vendorOf(url) {
  const match = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url);
  return match ? match[1] : url;
}

async function answerCase(message, evidence) {
  const check = message.check;
  const reply = { type: "result", check, case: message.case };
  if (IMPORT_ERROR) return { ...reply, status: "skip", reason: IMPORT_ERROR };
  const inputs = message.inputs;
  const url = String(inputs.connection ?? "core");
  if (check in NOT_YET) return { ...reply, status: "skip", reason: NOT_YET[check] };
  if (url !== "core") {
    const target = vendorOf(url);
    if (!vdbc.drivers().some((d) => d.vendor() === target)) {
      const why = DRIVERS.missing[target] ?? "the TypeScript drivers follow the core (schedule of 21 Nov)";
      return { ...reply, status: "skip", reason: `level VDBC Execute: no TypeScript vendor driver for ${JSON.stringify(target)} is `
        + `registered (@vecdsl/driver-${target}): ${why}` };
    }
  }
  if (SELF_CHECKS.includes(check)) {
    let status;
    let reason;
    try {
      [status, reason] = await selfCheck(check, evidence, inputs);
      if (check === "T-ERR-2" && url !== "core" && status === "pass") {
        const [more, extra] = await execute.checkErr2Execute(url);
        status = more;
        reason = `${reason}; ${extra}`;
      }
    } catch (error) {
      status = "fail";
      reason = `${error?.constructor?.name ?? "Error"}: ${error?.message ?? error}`;
      log(String(error?.stack ?? error));
    }
    log(`${check}: ${status}: ${reason}`);
    return { ...reply, status, reason, observed: { steps: [] } };
  }
  if (STEP_CHECKS.includes(check)) return { ...reply, status: "pass", observed: await perform(message) };
  if (url === "core") {
    return { ...reply, status: "skip", reason: "an Execute check needs a connection URL (--url)" };
  }
  if (execute.RESULT_CHECKS.includes(check) || (execute.EXECUTE_SELF.includes(check) && (inputs.steps ?? []).length > 0)) {
    const observed = await perform(message);
    const refused = observed.steps.find((step) => step.raised && execute.REFUSALS.includes(step.raised.code))?.raised ?? null;
    if (refused !== null && execute.RESULT_CHECKS.includes(check)) {
      const reason = `VDBC refuses the program in the pre-flight check, so the recorded standalone run cannot be reproduced: `
        + `${refused.code} ${refused.message}`;
      return { ...reply, status: "skip", reason: reason.slice(0, 400), observed };
    }
    // A results case on a Weaviate server that stops at a backup an earlier run left (server_limit)
    const atLimit = execute.RESULT_CHECKS.includes(check)
      ? (await import("./execute_chroma_weaviate.mjs")).serverLimit(observed, url, true) : null;
    if (atLimit !== null) return { ...reply, status: "skip", reason: atLimit.slice(0, 400), observed };
    // The statement that stopped a results case, in the adapter's log (the report shows only the missing results)
    const stopped = execute.RESULT_CHECKS.includes(check) ? observed.steps.find((step) => step.op === "execute" && step.raised)?.raised : undefined;
    if (stopped !== undefined) log(`${check} ${message.case}: statement ${stopped.failedIndex} (${stopped.failedLabel ?? ""}) raised ${stopped.code}: `
      + String(stopped.vendor?.message ?? stopped.message ?? "").slice(0, 300));
    if (OBSERVED !== null && execute.RESULT_CHECKS.includes(check)) {
      appendFileSync(OBSERVED, JSON.stringify({ check, case: message.case, results: observed.results ?? null }) + "\n", "utf8");
    }
    return { ...reply, status: "pass", observed };
  }
  if (execute.EXECUTE_SELF.includes(check)) {
    let status;
    let reason;
    try {
      [status, reason] = await execute.executeSelfCheck(check, url, evidence, String(message.case ?? ""));
    } catch (error) {
      status = "fail";
      reason = `${error?.constructor?.name ?? "Error"}: ${error?.message ?? error}`;
      log(String(error?.stack ?? error));
    }
    log(`${check}: ${status}: ${reason}`);
    return { ...reply, status, reason, observed: { steps: [] } };
  }
  return { ...reply, status: "skip", reason: "not implemented by the TypeScript adapter" };
}

/** One case; against a server (a Qdrant or PostgreSQL URL, tcklib/servers.py) the inventory before and the reset after,
 * as the Python adapter's answer_case: no case sees another's leftovers, and a run leaves the server as it found it. A
 * failing inventory or reset fails the case, never the run. */
async function answerServerCase(message, evidence) {
  const url = String(message.inputs?.connection ?? "core");
  try {
    const [reply, dropped] = await execute.withServerReset(url, () => answerCase(message, evidence));
    if (dropped.length > 0) log(`reset after ${message.check} ${message.case}: dropped ${dropped.join(", ")}`);
    return reply;
  } catch (error) {
    log(String(error?.stack ?? error));
    return { type: "result", check: message.check, case: message.case, status: "fail",
      reason: `the reset of the server between cases failed: ${error?.constructor?.name ?? "Error"}: ${error?.message ?? error}` };
  }
}

async function main() {
  let evidence = join(ROOT, "vdbc-tck", "work");
  const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of lines) {
    if (!line.trim()) continue;
    const message = JSON.parse(line);
    let reply;
    if (message.type === "hello") {
      const options = message.hostOptions ?? {};
      evidence = options.evidence ? resolve(ROOT, options.evidence) : evidence;
      OBSERVED = options.observed ? resolve(ROOT, options.observed) : null;
      execute.configureServers(options);
      mkdirSync(evidence, { recursive: true });
      writeFileSync(join(evidence, "toolchain-lifecycle-typescript.log"), "", "utf8");
      if (vdbc !== null) {
        const cacheDir = options.cacheDir ?? mkdtempSync(join(tmpdir(), "vdbc-tck-cache-"));
        const toolchain = { cacheDir };
        if (options.jar) {
          JAR = resolve(ROOT, options.jar);
          toolchain.jar = JAR;
        }
        // the core options of this process, fixed on first use; applied directly, since a connect would open a vendor
        // client, since drivers are registered
        const internal = await import(pathToFileURL(join(DIST, "internal.js")).href);
        internal.applyCoreOptions(toolchain, undefined);
      }
      reply = {
        type: "hello", protocol: PROTOCOL, adapter: ADAPTER, version: vdbc !== null ? vdbc.CORE_VERSION : "-", host: message.host,
        implements: [...STEP_CHECKS, ...SELF_CHECKS, ...(DRIVERS.registered.length > 0 ? [...execute.RESULT_CHECKS, ...execute.EXECUTE_SELF] : [])].sort(),
      };
    } else if (message.type === "case") {
      log(`case ${message.check} ${message.case}`);
      reply = await answerServerCase(message, evidence);
    } else if (message.type === "shutdown") {
      process.stdout.write(JSON.stringify({ type: "bye" }) + "\n");
      execute.stopServers();
      const { BRIDGE } = await import(BRIDGE_URL).catch(() => ({ BRIDGE: null }));
      if (BRIDGE) await BRIDGE.shutdown();
      process.exit(0);
    } else {
      reply = { type: "error", message: `unknown message type ${JSON.stringify(message.type)}` };
    }
    process.stdout.write(JSON.stringify(reply) + "\n");
  }
  return 0;
}

execute.install({ vdbc, ROOT, log, RAISED, perform, withTargets, collector });
await main();
