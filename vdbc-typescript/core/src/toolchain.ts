// The toolchain process: one `vecdsl serve` per Node process, reached over JSON-RPC on standard streams
// (vecdsl-cli/PROTOCOL.md; SPEC 3.2; D15). A port of vdbc-python/core/src/vecdsl/_toolchain.py.
//
// The process is started on the first request, reused by every connection of the process, and started again on the
// next request after it exited. Requests are served one at a time (the server's generation lock), so the bridge holds a
// lock for the whole exchange of one request; concurrent prepare calls are serialized in arrival order. A request in
// flight when the process exits fails with ToolchainFailure, which the core reports as VI000.
//
// The command is resolved in this order (D19, SPEC 6.1, item 6):
// 1. the core option `toolchain.command`, when set;
// 2. the environment variable VECDSL_TOOLCHAIN, when set: the folder of an installed or unpacked toolchain package
//    (`@vecdsl/toolchain-<platform>-<arch>`, or anything whose main module exports `serveCommand()`); a folder that is
//    not one is refused (vecdsl.toolchain.not-found), it never falls through;
// 3. the package `@vecdsl/toolchain`, when it can be resolved and has the platform package of this machine (its
//    `serveCommand()` gives the command); then the platform package `@vecdsl/toolchain-<platform>-<arch>` by itself
//    (installed without the meta package). Both are looked up from the core's own folder and from the working
//    directory;
// 4. `java` from JAVA_HOME, then from the PATH, each accepted only for Java 21 or later, running
//    `-jar <vecdsl-cli jar> serve`, where the jar is the core option `toolchain.jar` or the environment variable
//    VECDSL_CLI_JAR;
// 5. otherwise ToolchainFailure (vecdsl.toolchain.not-found), whose message names the `@vecdsl/toolchain` packages and
//    the options, and says what each step found.
import { spawn, spawnSync, type ChildProcessWithoutNullStreams } from "node:child_process";
import { appendFileSync, existsSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { isAbsolute, join, resolve as resolvePath } from "node:path";
import { pathToFileURL } from "node:url";

/** The detail of a request stopped at the deadline of its caller (D33). */
export const DEADLINE_DETAIL = "vecdsl.deadline";

export const MIN_JAVA = 21;
export const DEFAULT_START_TIMEOUT_MS = 60_000;
export const PROTOCOL_VERSION = "1";
export const LOG_ENV = "VECDSL_TOOLCHAIN_LOG";
export const JAR_ENV = "VECDSL_CLI_JAR";
export const BUNDLED_PACKAGE = `@vecdsl/toolchain-${process.platform}-${process.arch}`;
export const META_PACKAGE = "@vecdsl/toolchain";
export const TOOLCHAIN_ENV = "VECDSL_TOOLCHAIN";

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Answer = { [key: string]: Json };

/** The toolchain could not be found, started or reached, or it failed a request. The core raises VI000. */
export class ToolchainFailure extends Error {
  readonly detail: string;
  /** The JSON-RPC error code when the process answered with an error (-32000: a step of the toolchain failed). */
  readonly rpcCode: number | null;

  constructor(message: string, detail = "vecdsl.toolchain", rpcCode: number | null = null, cause?: unknown) {
    super(message, cause === undefined ? undefined : { cause });
    this.name = "ToolchainFailure";
    this.detail = detail;
    this.rpcCode = rpcCode;
  }
}

/** The resolved core options that concern the toolchain process. */
export interface Settings {
  readonly command: readonly string[] | null;
  readonly jar: string | null;
  readonly startTimeoutMs: number;
}

/** One request as the bridge served it: start and end (process.hrtime, ns), and the process that served it. */
export interface Served {
  readonly method: string;
  readonly pid: number;
  readonly beginNs: bigint;
  readonly endNs: bigint;
  readonly ok: boolean;
}

export type LifecycleListener = (name: "toolchain.start" | "toolchain.exit", data: { pid: number; status?: number | null; origin?: string }) => void;

class Process {
  readonly child: ChildProcessWithoutNullStreams;
  readonly stderr: string[] = [];
  initialize: Answer = {};
  nextId = 0;
  ended = false;
  private buffer = "";
  private readonly lines: string[] = [];
  private waiter: ((line: string | null) => void) | null = null;

  constructor(child: ChildProcessWithoutNullStreams) {
    this.child = child;
    child.stdout.on("data", (chunk: Buffer) => {
      this.buffer += chunk.toString("utf8");
      let end: number;
      while ((end = this.buffer.indexOf("\n")) >= 0) {
        let line = this.buffer.slice(0, end);
        this.buffer = this.buffer.slice(end + 1);
        if (line.endsWith("\r")) line = line.slice(0, -1);
        this.push(line);
      }
    });
    child.stdout.on("end", () => this.finish());
    child.stdout.on("error", () => this.finish());
    child.on("error", () => this.finish());
    child.stdin.on("error", () => undefined);
    const log = process.env[LOG_ENV];
    let pending = "";
    child.stderr.on("data", (chunk: Buffer) => {
      pending += chunk.toString("utf8");
      let end: number;
      while ((end = pending.indexOf("\n")) >= 0) {
        const line = pending.slice(0, end).replace(/\r$/, "");
        pending = pending.slice(end + 1);
        this.stderr.push(line);
        if (this.stderr.length > 400) this.stderr.shift();
        if (log) {
          try { appendFileSync(log, line + "\n", "utf8"); } catch { /* the log is best effort */ }
        }
      }
    });
  }

  private push(line: string): void {
    if (this.waiter) {
      const waiter = this.waiter;
      this.waiter = null;
      waiter(line);
    } else {
      this.lines.push(line);
    }
  }

  private finish(): void {
    if (this.ended) return;
    this.ended = true;
    if (this.buffer.length > 0) {
      const rest = this.buffer.replace(/\r$/, "");
      this.buffer = "";
      this.push(rest);
    }
    if (this.waiter) {
      const waiter = this.waiter;
      this.waiter = null;
      waiter(null);
    }
  }

  /** Keep the Node process alive while a request is in flight; let it exit while the toolchain is idle. */
  hold(held: boolean): void {
    for (const handle of [this.child, this.child.stdin, this.child.stdout, this.child.stderr] as unknown as
      { ref?: () => void; unref?: () => void }[]) {
      try {
        if (held) handle.ref?.(); else handle.unref?.();
      } catch { /* a closed handle */ }
    }
  }

  /** The next line of standard output, or null at its end; rejects after timeoutMs. */
  next(timeoutMs: number | null): Promise<string | null> {
    if (this.lines.length > 0) return Promise.resolve(this.lines.shift() as string);
    if (this.ended) return Promise.resolve(null);
    return new Promise((resolve, reject) => {
      let timer: NodeJS.Timeout | null = null;
      this.waiter = (line) => {
        if (timer) clearTimeout(timer);
        resolve(line);
      };
      if (timeoutMs !== null) {
        timer = setTimeout(() => {
          this.waiter = null;
          reject(new ToolchainFailure("timeout", "vecdsl.toolchain.timeout"));
        }, timeoutMs);
        timer.unref?.();
      }
    });
  }

  get exited(): boolean {
    return this.child.exitCode !== null || this.child.signalCode !== null || this.ended;
  }

  get status(): number | null {
    return this.child.exitCode;
  }

  /** Resolves when the process has exited (or at once when it has). */
  waitExit(): Promise<void> {
    if (this.child.exitCode !== null || this.child.signalCode !== null) return Promise.resolve();
    return new Promise((resolve) => this.child.once("exit", () => resolve()));
  }
}

const JAVA_VERSION = /version "(\d+)(?:\.(\d+))?/;
const JAVA_HOME_PROPERTY = /^\s*java\.home\s*=\s*(.+?)\s*$/m;

/** The major version of a `java` executable, or null when it cannot be run. */
export function javaMajor(java: string): number | null {
  const done = spawnSync(java, ["-version"], { encoding: "utf8", timeout: 60_000 });
  if (done.error) return null;
  const match = JAVA_VERSION.exec((done.stderr ?? "") + (done.stdout ?? ""));
  if (!match) return null;
  let major = Number(match[1]);
  if (major === 1 && match[2]) major = Number(match[2]);
  return major;
}

/** The JVM's own executable behind `java` (`<java.home>/bin/java[.exe]`): on Windows the `java` on the PATH is often a
 * launcher that starts the JVM as a child, which a kill would leave running. Falls back to `java`. */
export function javaExecutable(java: string): string {
  const done = spawnSync(java, ["-XshowSettings:properties", "-version"], { encoding: "utf8", timeout: 60_000 });
  if (done.error) return java;
  const match = JAVA_HOME_PROPERTY.exec((done.stderr ?? "") + (done.stdout ?? ""));
  if (!match) return java;
  for (const name of ["java.exe", "java"]) {
    const candidate = join(match[1] as string, "bin", name);
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return java;
}

function onPath(name: string): string | null {
  const separator = process.platform === "win32" ? ";" : ":";
  const extensions = process.platform === "win32" ? (process.env.PATHEXT ?? ".EXE").split(";") : [""];
  for (const folder of (process.env.PATH ?? "").split(separator)) {
    if (!folder) continue;
    for (const extension of extensions) {
      const candidate = join(folder, name + extension.toLowerCase());
      const upper = join(folder, name + extension);
      for (const path of [candidate, upper]) {
        try {
          if (statSync(path).isFile()) return path;
        } catch { /* not here */ }
      }
    }
  }
  return null;
}

function javaCandidates(): [string, string][] {
  const found: [string, string][] = [];
  const home = process.env.JAVA_HOME;
  if (home) {
    for (const name of ["java.exe", "java"]) {
      const path = join(home, "bin", name);
      if (existsSync(path)) {
        found.push(["JAVA_HOME", path]);
        break;
      }
    }
  }
  const path = onPath("java");
  if (path) found.push(["PATH", path]);
  return found;
}

type ServeModule = { serveCommand?: () => readonly string[] };

/** Where the toolchain packages are looked up: the core's own folder, then the working directory. */
export function packageBases(): string[] {
  return [import.meta.url, pathToFileURL(join(process.cwd(), "noop.js")).href];
}

function commandOf(module: ServeModule, name: string): string[] {
  if (typeof module.serveCommand !== "function") throw new ToolchainFailure(`the package ${name} has no serveCommand()`);
  return module.serveCommand().map(String);
}

/** Load a package by name from the first base that resolves it, or null when none does. */
function loadPackage(name: string, bases: readonly string[]): ServeModule | null {
  for (const base of bases) {
    const require = createRequire(base);
    let resolved: string;
    try {
      resolved = require.resolve(name);
    } catch {
      continue;
    }
    return require(resolved) as ServeModule;
  }
  return null;
}

function environmentCommand(): [string[], string] | null {
  const folder = process.env[TOOLCHAIN_ENV];
  if (!folder) return null;
  const path = resolvePath(folder);
  let module: ServeModule;
  try {
    if (!statSync(path).isDirectory()) throw new Error("not a folder");
    module = createRequire(join(path, "noop.js"))(path) as ServeModule;
  } catch (error) {
    throw new ToolchainFailure(`the environment variable ${TOOLCHAIN_ENV} names ${folder}, which is not the folder of a `
      + `vecDSL toolchain package (${BUNDLED_PACKAGE} or another with serveCommand()): `
      + `${error instanceof Error ? error.message.split("\n")[0] : String(error)}`, "vecdsl.toolchain.not-found", null, error);
  }
  let command: string[];
  try {
    command = commandOf(module, path);
  } catch (error) {
    if (error instanceof ToolchainFailure) throw new ToolchainFailure(error.message, "vecdsl.toolchain.not-found");
    throw new ToolchainFailure(`the toolchain package that ${TOOLCHAIN_ENV} names (${folder}) refused: ${String(error)}`,
      "vecdsl.toolchain.not-found", null, error);
  }
  return [command, `environment ${TOOLCHAIN_ENV} (${path})`];
}

/** Step 3: the meta package, then the platform package. `notes` collects why an installed package was not used. */
function packageCommand(bases: readonly string[], notes: string[]): [string[], string] | null {
  const meta = loadPackage(META_PACKAGE, bases);
  if (meta !== null) {
    try {
      const command = commandOf(meta, META_PACKAGE);
      const resolved = (meta as { resolve?: () => { package?: string; version?: string } | null }).resolve?.() ?? null;
      const which = resolved?.package ? ` (${resolved.package} ${resolved.version ?? ""})`.replace(" )", ")") : "";
      return [command, `package ${META_PACKAGE}${which}`];
    } catch (error) {
      const code = (error as { code?: unknown }).code;
      if (typeof code !== "string" || !code.startsWith("VECDSL_TOOLCHAIN_")) throw error;
      notes.push(`${META_PACKAGE} is installed but not usable: ${(error as Error).message}`);
    }
  }
  const platform = loadPackage(BUNDLED_PACKAGE, bases);
  if (platform !== null) return [commandOf(platform, BUNDLED_PACKAGE), `package ${BUNDLED_PACKAGE}`];
  return null;
}

/** The command that starts `vecdsl serve`, and how it was found. `bases` are for tests (default packageBases()). */
export function resolveCommand(settings: Settings, bases: readonly string[] = packageBases()): [string[], string] {
  if (settings.command && settings.command.length > 0) return [[...settings.command], "option toolchain.command"];
  const fromEnvironment = environmentCommand();
  if (fromEnvironment) return fromEnvironment;
  const rejected: string[] = [];
  const bundled = packageCommand(bases, rejected);
  if (bundled) return bundled;
  const jar = settings.jar ?? process.env[JAR_ENV] ?? null;
  for (const [origin, java] of javaCandidates()) {
    const major = javaMajor(java);
    if (major === null || major < MIN_JAVA) {
      rejected.push(`${java} from ${origin} is Java ${major ?? "unknown"}`);
      continue;
    }
    if (!jar) {
      rejected.push(`${java} from ${origin} is usable, but no vecdsl-cli jar is named`);
      break;
    }
    if (!existsSync(jar)) throw new ToolchainFailure(`the vecdsl-cli jar ${jar} does not exist`);
    const command = [javaExecutable(java)];
    if (major >= 24) command.push("--sun-misc-unsafe-memory-access=allow");
    command.push("-jar", isAbsolute(jar) ? jar : resolvePath(jar), "serve");
    return [command, `java from ${origin} (Java ${major}) with ${jar}`];
  }
  if (!rejected.some((line) => line.includes(" from JAVA_HOME ") || line.includes(" from PATH "))) {
    rejected.push("no java in JAVA_HOME or on the PATH");
  }
  throw new ToolchainFailure(
    `the vecDSL toolchain was not found: install the ${META_PACKAGE} package (it brings ${BUNDLED_PACKAGE}), or set `
    + `the environment variable ${TOOLCHAIN_ENV} or the core option `
    + `toolchain.command, or provide Java ${MIN_JAVA} or later (JAVA_HOME or the PATH) and name the vecdsl-cli jar `
    + `with the option toolchain.jar or the environment variable ${JAR_ENV} (${rejected.join("; ")})`,
    "vecdsl.toolchain.not-found");
}

/** The bridge to the toolchain process. One instance per Node process (`BRIDGE`). */
export class Toolchain {
  private process: Process | null = null;
  private tail: Promise<void> = Promise.resolve();
  private settingsValue: Settings = { command: null, jar: null, startTimeoutMs: DEFAULT_START_TIMEOUT_MS };
  private readonly listeners: LifecycleListener[] = [];
  private validator: ((answer: Answer) => void) | null = null;
  starts = 0;
  readonly served: Served[] = [];
  /** A hook called after a request line is written; tests use it to stop the process mid-request. */
  afterSend: ((child: ChildProcessWithoutNullStreams) => void | Promise<void>) | null = null;

  configure(settings: Settings): void {
    this.settingsValue = settings;
  }

  get settings(): Settings {
    return this.settingsValue;
  }

  onEvent(listener: LifecycleListener): void {
    this.listeners.push(listener);
  }

  /** A check of the `initialize` answer; it throws ToolchainFailure to refuse the toolchain. */
  setValidator(validate: (answer: Answer) => void): void {
    this.validator = validate;
  }

  private emit(name: "toolchain.start" | "toolchain.exit", data: { pid: number; status?: number | null; origin?: string }): void {
    for (const listener of [...this.listeners]) {
      try { listener(name, data); } catch { /* a listener never changes the outcome */ }
    }
  }

  /** The pid of the running process, or null. */
  get pid(): number | null {
    const process = this.process;
    if (process === null || process.exited) return null;
    return process.child.pid ?? null;
  }

  /** The running child process (tests kill it). */
  get child(): ChildProcessWithoutNullStreams | null {
    return this.process?.child ?? null;
  }

  stderrLines(): string[] {
    return this.process ? [...this.process.stderr] : [];
  }

  /** One exchange at a time: the lock is a FIFO chain of promises. With `end` (a Date.now() value), a caller that
   * has not got its turn by then rejects with detail `vecdsl.deadline`, and its turn is passed on when it comes (D33). */
  private async locked<T>(work: () => Promise<T>, end: number | null = null): Promise<T> {
    let release!: () => void;
    const previous = this.tail;
    this.tail = new Promise<void>((resolve) => { release = resolve; });
    if (end === null) {
      await previous;
    } else {
      let timer: NodeJS.Timeout | null = null;
      const expired = new Promise<"expired">((resolve) => { timer = setTimeout(() => resolve("expired"), Math.max(0, end - Date.now())); });
      const turn = await Promise.race([previous.then(() => "turn" as const), expired]);
      if (timer !== null) clearTimeout(timer);
      if (turn === "expired") {
        void previous.then(() => release());
        throw new ToolchainFailure("the toolchain was busy with another request until the deadline", DEADLINE_DETAIL);
      }
    }
    try {
      return await work();
    } finally {
      release();
    }
  }

  // ------------------------------------------------------------------------------------------ process lifecycle

  private async start(end: number | null = null): Promise<Process> {
    const [command, origin] = resolveCommand(this.settingsValue);
    let child: ChildProcessWithoutNullStreams;
    try {
      child = spawn(command[0] as string, command.slice(1), { stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
    } catch (error) {
      throw new ToolchainFailure(`the toolchain process could not be started (${origin}: ${String(error)})`,
        "vecdsl.toolchain.start", null, error);
    }
    const spawned = await new Promise<Error | null>((resolve) => {
      child.once("spawn", () => resolve(null));
      child.once("error", (error) => resolve(error));
    });
    if (spawned !== null) {
      throw new ToolchainFailure(`the toolchain process could not be started (${origin}: ${spawned.message})`,
        "vecdsl.toolchain.start", null, spawned);
    }
    const process = new Process(child);
    this.starts++;
    const pid = child.pid ?? -1;
    this.emit("toolchain.start", { pid, origin });
    let answer: Answer;
    let timeout = this.settingsValue.startTimeoutMs;
    const byDeadline = end !== null && end - Date.now() < timeout;
    if (byDeadline) timeout = Math.max(0, (end as number) - Date.now());
    try {
      answer = await this.exchange(process, "initialize", null, timeout);
    } catch (error) {
      if (byDeadline && error instanceof ToolchainFailure && error.detail === "vecdsl.toolchain.timeout") {
        kill(process);
        await process.waitExit();
        this.emit("toolchain.exit", { pid, status: process.status });
        throw new ToolchainFailure("the toolchain did not start before the deadline of the request", DEADLINE_DETAIL,
          null, error);
      }
      await stop(process);
      this.emit("toolchain.exit", { pid, status: process.status });
      throw error;
    }
    if (answer.protocol !== PROTOCOL_VERSION) {
      await stop(process);
      this.emit("toolchain.exit", { pid, status: process.status });
      throw new ToolchainFailure(`the toolchain speaks protocol ${JSON.stringify(answer.protocol)}, the core speaks `
        + `${JSON.stringify(PROTOCOL_VERSION)}`, "vecdsl.toolchain.protocol");
    }
    if (this.validator !== null) {
      try {
        this.validator(answer);
      } catch (error) {
        await stop(process);
        this.emit("toolchain.exit", { pid, status: process.status });
        throw error;
      }
    }
    process.initialize = answer;
    return process;
  }

  private async ensure(end: number | null = null): Promise<Process> {
    let process = this.process;
    if (process !== null && process.exited) {
      this.emit("toolchain.exit", { pid: process.child.pid ?? -1, status: process.status });
      this.process = process = null;
    }
    if (process === null) {
      process = await this.start(end);
      this.process = process;
    }
    return process;
  }

  /** The `initialize` answer of the running process, starting it when needed. */
  initialize(end: number | null = null): Promise<Answer> {
    return this.locked(async () => ({ ...(await this.ensure(end)).initialize }), end);
  }

  /** Send one request and return its result. Rejects with ToolchainFailure for an error answer or a lost process. */
  request(method: string, params: { [key: string]: Json } | null = null, end: number | null = null): Promise<Answer> {
    return this.locked(async () => {
      const process = await this.ensure(end);
      const begin = globalThis.process.hrtime.bigint();
      let ok = false;
      try {
        let result: Answer;
        try {
          result = await this.exchange(process, method, params, end === null ? null : Math.max(0, end - Date.now()));
        } catch (error) {
          if (end !== null && error instanceof ToolchainFailure && error.detail === "vecdsl.toolchain.timeout") {
            // D33: a request unanswered at its caller's deadline stops the process; the next request starts a new one
            kill(process);
            if (this.process === process) this.process = null;
            throw new ToolchainFailure(`the toolchain did not answer ${method} before the deadline; the process was `
              + "stopped and the next request starts a new one", DEADLINE_DETAIL, null, error);
          }
          throw error;
        }
        ok = true;
        return result;
      } finally {
        this.served.push({ method, pid: process.child.pid ?? -1, beginNs: begin, endNs: globalThis.process.hrtime.bigint(), ok });
        if (process.exited) {
          process.hold(true);
          await process.waitExit();
          process.hold(false);
          this.emit("toolchain.exit", { pid: process.child.pid ?? -1, status: process.status });
          if (this.process === process) this.process = null;
        }
      }
    }, end);
  }

  /** Stop the process cleanly, if one runs. */
  shutdown(): Promise<void> {
    return this.locked(async () => {
      const process = this.process;
      this.process = null;
      if (process === null) return;
      try {
        await this.exchange(process, "shutdown", null, 30_000);
      } catch { /* stopped below */ }
      await stop(process);
      this.emit("toolchain.exit", { pid: process.child.pid ?? -1, status: process.status });
    });
  }

  private async exchange(process: Process, method: string, params: { [key: string]: Json } | null,
    timeoutMs: number | null): Promise<Answer> {
    process.hold(true);
    try {
      return await this.exchangeHeld(process, method, params, timeoutMs);
    } finally {
      process.hold(false);
    }
  }

  private async exchangeHeld(process: Process, method: string, params: { [key: string]: Json } | null,
    timeoutMs: number | null): Promise<Answer> {
    process.nextId++;
    const id = process.nextId;
    const message: { [key: string]: Json } = { jsonrpc: "2.0", id, method };
    if (params !== null) message.params = params;
    const line = JSON.stringify(message) + "\n";
    if (process.exited || !process.child.stdin.writable) {
      throw new ToolchainFailure(`the toolchain process exited before the request ${method} was sent`,
        "vecdsl.toolchain.exited");
    }
    try {
      await new Promise<void>((resolve, reject) => {
        process.child.stdin.write(line, "utf8", (error) => (error ? reject(error) : resolve()));
      });
    } catch (error) {
      throw new ToolchainFailure(`the toolchain process exited before the request ${method} was sent`,
        "vecdsl.toolchain.exited", null, error);
    }
    if (this.afterSend !== null) await this.afterSend(process.child);
    const deadline = timeoutMs === null ? null : Date.now() + timeoutMs;
    for (;;) {
      let raw: string | null;
      try {
        raw = await process.next(deadline === null ? null : Math.max(0, deadline - Date.now()));
      } catch {
        throw new ToolchainFailure(`the toolchain process did not answer ${method} within `
          + `${Math.round((timeoutMs ?? 0) / 1000)} s`, "vecdsl.toolchain.timeout");
      }
      if (raw === null) {
        await process.waitExit();
        const tail = process.stderr.slice(-3).join(" | ");
        throw new ToolchainFailure(`the toolchain process exited (status ${process.status}) during the request ${method}`
          + (tail ? `: ${tail}` : ""), "vecdsl.toolchain.exited");
      }
      if (raw.trim() === "") continue;
      let answer: unknown;
      try {
        answer = JSON.parse(raw);
      } catch (error) {
        throw new ToolchainFailure(`the toolchain process wrote a line that is not JSON: ${JSON.stringify(raw.slice(0, 120))}`,
          "vecdsl.toolchain.protocol", null, error);
      }
      if (typeof answer !== "object" || answer === null || Array.isArray(answer)) continue;
      const object = answer as { [key: string]: Json };
      if (object.id !== id) continue;
      if ("error" in object) {
        const value = (object.error ?? {}) as { [key: string]: Json };
        const code = typeof value.code === "number" ? value.code : null;
        throw new ToolchainFailure(`${method}: ${String(value.message)} (JSON-RPC ${String(value.code)})`,
          "vecdsl.toolchain.error", code);
      }
      const result = object.result;
      return typeof result === "object" && result !== null && !Array.isArray(result) ? result : {};
    }
  }
}

async function stop(process: Process): Promise<void> {
  process.hold(true);
  try { process.child.stdin.end(); } catch { /* closed already */ }
  const exited = process.waitExit();
  const timer = setTimeout(() => { try { process.child.kill("SIGKILL"); } catch { /* gone */ } }, 10_000);
  timer.unref?.();
  await exited;
  clearTimeout(timer);
}

function kill(process: Process): void {
  try { process.child.kill("SIGKILL"); } catch { /* gone */ }
}

export const BRIDGE = new Toolchain();

