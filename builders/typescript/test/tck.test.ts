// The builder TCK in TypeScript (BUILDERS.md, section 9), with node:test.
//   npm test        (builds dist/ and build/, then runs this file)
// The toolchain is VECDSL_CLI_JAR, else vecdsl-cli/target/vecdsl-cli.jar of the repository, run as `vecdsl serve`.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, describe, test } from "node:test";
import { pathToFileURL } from "node:url";
import {
  BuilderError, count, irHash, numberLit, programIdentity, queryInput, script, toIr, vectorField, vectorSearch,
  outputSpec, payloadField, type Script,
} from "@vecdsl/builder";
import { toSource } from "@vecdsl/builder/ir2builder";
import {
  EXAMPLES, PACKAGE, ROOT, SAMPLES, SAMPLE_NAMES, STRESS, TYPING, Toolchain, ToolchainError, exampleTitle, jarPath,
  parseSamples, targetOf, type Parsed,
} from "./toolchain.js";

const TRICKY = 'café 😀 \\ "q" \'s\' \t\n `ticks` ${x} """ end \u0001  ';
const WORK = join(PACKAGE, "build", "tck-work");
const TSC = join(PACKAGE, "node_modules", "typescript", "bin", "tsc");
const jar = jarPath();

let toolchain: Toolchain;
let parsed: Map<string, Parsed>;

function tsc(args: string[]): { status: number; output: string } {
  const done = spawnSync(process.execPath, [TSC, ...args], { cwd: PACKAGE, encoding: "utf8" });
  return { status: done.status ?? 1, output: (done.stdout ?? "") + (done.stderr ?? "") };
}

/** Compiles the modules of a work folder (tsc --strict, NodeNext) to `out/`. */
function compileFolder(folder: string): void {
  writeFileSync(join(folder, "tsconfig.json"), JSON.stringify({
    compilerOptions: { target: "ES2022", lib: ["ES2022"], module: "NodeNext", moduleResolution: "NodeNext",
      strict: true, noUnusedLocals: true, rootDir: ".", outDir: "out", types: [] },
    include: ["*.ts"],
  }, null, 2));
  const done = tsc(["-p", join(folder, "tsconfig.json")]);
  assert.equal(done.status, 0, done.output);
}

async function load(file: string): Promise<Script> {
  const module = (await import(pathToFileURL(file).href)) as { program: Script };
  return module.program;
}

function errors(answer: Record<string, unknown>): unknown[] {
  return (answer.diagnostics as { severity: string }[]).filter((d) => d.severity === "error");
}

describe("builder TCK (typescript)", { skip: jar === null ? "the toolchain is needed: set VECDSL_CLI_JAR" : false },
  () => {
    before(async () => {
      toolchain = new Toolchain(jar as string);
      await toolchain.request("initialize");
      parsed = await parseSamples(toolchain);
      for (const style of ["short", "nodes"] as const) {
        const folder = join(WORK, style);
        mkdirSync(folder, { recursive: true });
        for (const name of SAMPLE_NAMES) {
          writeFileSync(join(folder, `${name}.ts`), toSource((parsed.get(name) as Parsed).ir, { style }), "utf8");
        }
        compileFolder(folder);
      }
    });

    after(async () => {
      await toolchain?.close();
    });

    describe("canonical form: the TypeScript canonical JSON gives the toolchain's IR hash", () => {
      for (const name of SAMPLE_NAMES) {
        test(name, () => {
          const p = parsed.get(name) as Parsed;
          assert.equal(irHash(p.ir), p.hash);
        });
      }
    });

    for (const style of ["short", "nodes"] as const) {
      describe(`round trip (${style}): text, vecdsl serve, ir2builder, tsc, run, toIr`, () => {
        for (const name of SAMPLE_NAMES) {
          test(name, async () => {
            const program = await load(join(WORK, style, "out", `${name}.js`));
            const document = toIr(program);
            assert.equal(document["vecdsl-ir"], "1.1");
            assert.deepEqual(document.spans, {});
            assert.deepEqual(document.literals, {});
            const p = parsed.get(name) as Parsed;
            assert.equal(programIdentity(document), programIdentity(p.ir));
            const sent = JSON.parse(JSON.stringify(document)) as Record<string, unknown>;
            const answer = await toolchain.request("prepare", { target: targetOf(name), ir: sent });
            assert.deepEqual(errors(answer), []);
            assert.equal(answer.irHash, p.hash);
          });
        }
      });
    }

    describe("committed examples are current and build their samples", () => {
      for (const name of SAMPLE_NAMES) {
        test(name, async () => {
          const expected = toSource((parsed.get(name) as Parsed).ir, { style: "short", title: exampleTitle(name) });
          assert.equal(readFileSync(join(EXAMPLES, `${name}.ts`), "utf8"), expected,
            "regenerate: npm run regen-examples");
          const program = await load(join(PACKAGE, "build", "examples", "samples", `${name}.js`));
          assert.equal(programIdentity(toIr(program)), programIdentity((parsed.get(name) as Parsed).ir));
        });
      }
      test("quickstart builds a program the toolchain accepts", async () => {
        const program = await load(join(PACKAGE, "build", "examples", "quickstart.js"));
        const answer = await toolchain.request("prepare", { target: "duckdb",
          ir: JSON.parse(JSON.stringify(toIr(program))) as unknown });
        assert.deepEqual(errors(answer), []);
      });
    });

    test("stress program is refused from both entry points", async () => {
      const fromText = await toolchain.request("prepare", { target: "duckdb", text: readFileSync(STRESS, "utf8") });
      assert.equal(fromText.ir, null);
      assert.deepEqual((fromText.diagnostics as Record<string, unknown>[]).map((d) => [d.severity, d.code, d.message]),
        [["error", "org.eclipse.xtext.diagnostics.Diagnostic.Linking",
          "Couldn't resolve reference to VectorCollection 'items'."]]);
      const built = script({ name: "stress", description: "tab\t and quote",
        methods: [count({ name: "n", collection: "items" })] });
      await assert.rejects(toolchain.request("prepare", { target: "duckdb", ir: JSON.parse(JSON.stringify(
        toIr(built))) as unknown }), (error: unknown) => error instanceof ToolchainError
        && /IR reference 'items' does not name exactly one VectorCollection/.test(error.message));
    });

    test("strings survive ir2builder", async () => {
      const program = script({ name: "stress", description: TRICKY,
        methods: [count({ name: "n", collection: "items" })] });
      const folder = join(WORK, "strings");
      mkdirSync(folder, { recursive: true });
      writeFileSync(join(folder, "stress_strings.ts"), toSource(toIr(program)), "utf8");
      compileFolder(folder);
      const again = await load(join(folder, "out", "stress_strings.js"));
      assert.deepEqual(again, program);
      assert.equal(again.description, TRICKY);
    });
  });

describe("typing: the four cases are tsc --strict errors on the expected lines", () => {
  const cases = readdirSync(TYPING).filter((f) => f.endsWith(".ts")).sort();
  test("four cases", () => assert.equal(cases.length, 4));
  for (const file of cases) {
    test(file, () => {
      const path = join(TYPING, file);
      const expected = new Map<number, string>();
      readFileSync(path, "utf8").split(/\r?\n/).forEach((line, index) => {
        const at = line.indexOf("// E: ");
        if (at >= 0) expected.set(index + 1, line.slice(at + 6).trim());
      });
      assert.ok(expected.size > 0);
      const done = tsc(["--noEmit", "--strict", "--target", "ES2022", "--module", "NodeNext", "--moduleResolution",
        "NodeNext", "--types", "node", "--pretty", "false", path]);
      assert.equal(done.status, 2, done.output);
      const found = new Map<number, string>();
      let last = 0;
      for (const line of done.output.split(/\r?\n/)) {
        const match = /^(.+?\.ts)\((\d+),(\d+)\): error (TS\d+: .*)$/.exec(line);
        if (match) {
          last = Number(match[2]);
          found.set(last, (found.get(last) ?? "") + match[4] + "\n");
        } else if (last && line.startsWith(" ")) {
          found.set(last, (found.get(last) ?? "") + line.trim() + "\n");
        }
      }
      assert.deepEqual([...found.keys()].sort((a, b) => a - b), [...expected.keys()].sort((a, b) => a - b),
        done.output);
      for (const [line, needle] of expected) {
        assert.ok((found.get(line) ?? "").includes(needle), `line ${line}: ${found.get(line)}`);
      }
    });
  }
});

describe("run time: the same mistakes from untyped code are BuilderErrors", () => {
  const untyped = (f: (...args: never[]) => unknown, arg: unknown) => () => (f as (a: unknown) => unknown)(arg);
  test("wrong enumeration literal", () => {
    assert.throws(untyped(vectorField, { name: "e", type: "float_vector", metric: "cosin" }),
      (e: unknown) => e instanceof BuilderError && /VectorField\.metric: expected a literal of EMetric/.test(e.message));
  });
  test("missing required member", () => {
    assert.throws(untyped(vectorSearch, { collection: "products", input: queryInput({ kind: "vector",
      value: numberLit({ value: 1 }) }), output: outputSpec() }),
    (e: unknown) => e instanceof BuilderError && /VectorSearch\.topK: required/.test(e.message));
  });
  test("a node the union does not admit", () => {
    assert.throws(untyped(vectorSearch, { collection: "products", topK: 3, input: queryInput({ kind: "vector",
      value: numberLit({ value: 1 }) }), output: payloadField({ name: "x", type: "int" }) }),
    (e: unknown) => e instanceof BuilderError && /VectorSearch\.output: expected a node of OutputSpec\.any/
      .test(e.message));
  });
  test("a string where a literal is expected, a number where a reference is expected", () => {
    assert.throws(untyped(queryInput, { kind: "vector", value: "0.9, 0.1" }),
      (e: unknown) => e instanceof BuilderError && /QueryInput\.value: expected a node of Literal\.any/.test(e.message));
    assert.throws(untyped(count, { collection: 42 }),
      (e: unknown) => e instanceof BuilderError && /Count\.collection: expected a qualified name/.test(e.message));
    assert.throws(untyped(count, { collection: "a..b" }), BuilderError);
  });
});

test("N14: numbers are JSON numbers; 40 is written 40", () => {
  assert.equal(JSON.stringify(numberLit({ value: 40.0 })), '{"$type":"NumberLit","value":40}');
});

// Prepare equality (BUILDERS.md, section 9): for each sample on its own target, the TypeScript core's
// `prepare(text)` and `prepareIr(builder document)` give the same IR hash, diagnostics (but for their source positions:
// the text the toolchain prints from an IR document is not the sample file), statements with their findings and
// provenance, parameters and IR program member. The core is loaded from its build in the repository
// (vdbc-typescript/core/dist), not as a dependency of this package.
const CORE = join(ROOT, "vdbc-typescript", "core", "dist", "index.js");

interface CoreDiagnostic {
  severity: string; code: string; detail: string | null; source: string; message: string; statementIndex: number | null;
  statementLabel: string | null; construct: string | null; irPath: string | null; range: unknown;
}
interface CoreProgram {
  diagnostics(): readonly CoreDiagnostic[];
  ir(): { program: unknown };
  _irHash(): string;
  parameters(): readonly { name: string; type: string; hasDefault: boolean; default: unknown }[];
  statements(): readonly {
    index: number; label: string | null; construct: string; kind: string; parameters: readonly string[];
    findings: readonly CoreDiagnostic[]; provenance: readonly { construct: string; irPath: string; status: string }[];
  }[];
}
interface CoreModule {
  prepare(text: string, target: string, toolchain?: { jar?: string }): Promise<CoreProgram>;
  prepareIr(document: unknown, target: string, toolchain?: { jar?: string }): Promise<CoreProgram>;
  PrepareError: new (...args: never[]) => Error & { code: string; diagnostics: readonly CoreDiagnostic[] };
}

const coreSkip = !existsSync(CORE) ? "the TypeScript core is not built: npm ci && npm run build in vdbc-typescript/core"
  : jar === null ? "the toolchain is needed: set VECDSL_CLI_JAR" : false;

describe("prepare equality (TypeScript core)", { skip: coreSkip }, () => {
  let core: CoreModule;
  before(async () => {
    core = (await import(pathToFileURL(CORE).href)) as CoreModule;
  });
  const diagnostics = (p: CoreProgram) => p.diagnostics().map((d) => [d.severity, d.code, d.detail, d.source, d.message,
    d.statementIndex, d.statementLabel, d.construct, d.irPath, d.range === null]);
  const statements = (p: CoreProgram) => p.statements().map((s) => [s.index, s.label, s.construct, s.kind, [...s.parameters],
    s.findings.map((d) => [d.code, d.message]), s.provenance.map((e) => [e.construct, e.irPath, e.status])]);
  const parameters = (p: CoreProgram) => p.parameters().map((x) => [x.name, x.type, x.hasDefault, JSON.stringify(x.default)]);
  for (const name of SAMPLE_NAMES) {
    test(name, async () => {
      const target = targetOf(name);
      const text = readFileSync(join(SAMPLES, `${name}.vecDSL`), "utf8");
      const program = await load(join(PACKAGE, "build", "examples", "samples", `${name}.js`));
      const document = JSON.parse(JSON.stringify(toIr(program))) as unknown;
      const fromText = await core.prepare(text, target, { jar: jar as string });
      const fromBuilder = await core.prepareIr(document, target, { jar: jar as string });
      assert.equal(fromBuilder._irHash(), fromText._irHash());
      assert.equal(fromBuilder._irHash(), (parsed.get(name) as Parsed).hash);
      assert.deepEqual(diagnostics(fromBuilder), diagnostics(fromText));
      assert.deepEqual(statements(fromBuilder), statements(fromText));
      assert.deepEqual(parameters(fromBuilder), parameters(fromText));
      assert.deepEqual(fromBuilder.ir().program, fromText.ir().program);
    });
  }
  test("stress program: both entry points reject it with VV001 and the validator's message", async () => {
    const built = script({ name: "stress", description: "tab\t and quote", methods: [count({ name: "n", collection: "items" })] });
    const fromText = core.prepare(readFileSync(STRESS, "utf8"), "duckdb", { jar: jar as string });
    const fromBuilder = core.prepareIr(JSON.parse(JSON.stringify(toIr(built))) as unknown, "duckdb", { jar: jar as string });
    for (const attempt of [fromText, fromBuilder]) {
      await assert.rejects(attempt, (e: unknown) => e instanceof core.PrepareError && e.code === "VV001"
        && e.diagnostics[0]?.message === "Couldn't resolve reference to VectorCollection 'items'.");
    }
  });
});
