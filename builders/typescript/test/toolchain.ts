// `vecdsl serve` over JSON-RPC on standard streams (vecdsl-cli/PROTOCOL.md), one request at a time; and the paths
// the builder TCK uses.
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { createInterface, type Interface } from "node:readline";
import { fileURLToPath } from "node:url";

/** builders/typescript */
export const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
/** the repository */
export const ROOT = resolve(PACKAGE, "../..");
export const SAMPLES = join(ROOT, "org.ftn.vecDSL.tests", "samples");
export const STRESS = join(ROOT, "vecdsl-lint", "tests", "data", "stress.vecDSL");
export const EXAMPLES = join(PACKAGE, "examples", "samples");
export const TYPING = join(PACKAGE, "test", "typing");
export const SAMPLE_NAMES = readdirSync(SAMPLES).filter((f) => f.endsWith(".vecDSL"))
  .map((f) => f.slice(0, -".vecDSL".length)).sort();

export function targetOf(sample: string): string {
  return sample.split("_")[0] as string;
}

export function jarPath(): string | null {
  const configured = process.env.VECDSL_CLI_JAR;
  const candidate = configured ? configured : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
  return existsSync(candidate) ? candidate : null;
}

export function javaPath(): string {
  const home = process.env.JAVA_HOME;
  if (home) {
    for (const name of ["java", "java.exe"]) {
      const exe = join(home, "bin", name);
      if (existsSync(exe)) return exe;
    }
  }
  return "java";
}

/** A JSON-RPC error answer of the toolchain. */
export class ToolchainError extends Error {}

export class Toolchain {
  private readonly process: ChildProcessWithoutNullStreams;
  private readonly lines: Interface;
  private readonly waiting: ((line: string) => void)[] = [];
  private readonly buffered: string[] = [];
  private ids = 0;
  private queue: Promise<unknown> = Promise.resolve();

  constructor(jar: string) {
    this.process = spawn(javaPath(), ["-jar", jar, "serve"], { stdio: ["pipe", "pipe", "pipe"] });
    this.process.stderr.resume();
    this.lines = createInterface({ input: this.process.stdout });
    this.lines.on("line", (line) => {
      const next = this.waiting.shift();
      if (next) next(line);
      else this.buffered.push(line);
    });
  }

  private nextLine(): Promise<string> {
    const line = this.buffered.shift();
    if (line !== undefined) return Promise.resolve(line);
    return new Promise((resolveLine) => this.waiting.push(resolveLine));
  }

  /** One request; requests are serialized. */
  request(method: string, params?: Record<string, unknown>): Promise<Record<string, unknown>> {
    const run = async (): Promise<Record<string, unknown>> => {
      const message: Record<string, unknown> = { jsonrpc: "2.0", id: ++this.ids, method };
      if (params !== undefined) message.params = params;
      this.process.stdin.write(JSON.stringify(message) + "\n");
      const answer = JSON.parse(await this.nextLine()) as Record<string, unknown>;
      if ("error" in answer) throw new ToolchainError(JSON.stringify(answer.error));
      return answer.result as Record<string, unknown>;
    };
    const result = this.queue.then(run, run);
    this.queue = result.catch(() => undefined);
    return result;
  }

  async close(): Promise<void> {
    this.process.stdin.end();
    this.lines.close();
    await new Promise<void>((done) => {
      const timer = setTimeout(() => {
        this.process.kill();
        done();
      }, 20000);
      this.process.once("exit", () => {
        clearTimeout(timer);
        done();
      });
    });
  }
}

/** What the text gives through `vecdsl serve`: the IR document `vecdsl ir` writes and its IR hash. */
export interface Parsed {
  readonly ir: { readonly program: unknown; readonly [key: string]: unknown };
  readonly hash: string;
}

export async function parseSamples(toolchain: Toolchain): Promise<Map<string, Parsed>> {
  const { readFileSync } = await import("node:fs");
  const out = new Map<string, Parsed>();
  for (const name of SAMPLE_NAMES) {
    const answer = await toolchain.request("prepare", { target: targetOf(name), uri: `${name}.vecDSL`,
      text: readFileSync(join(SAMPLES, `${name}.vecDSL`), "utf8") });
    out.set(name, { ir: answer.ir as Parsed["ir"], hash: answer.irHash as string });
  }
  return out;
}

export function exampleTitle(name: string): string {
  return `${name}: org.ftn.vecDSL.tests/samples/${name}.vecDSL as builder code`;
}
