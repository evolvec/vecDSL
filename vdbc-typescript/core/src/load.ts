// Loading a generated TypeScript module (SPEC 3.1, item 2; D1, D22): the core loads the program file of a cached or
// ahead-of-time module and binds each statement of the program to its generated method. The counterpart of
// vdbc-python/core/src/vecdsl/_load.py.
//
// What the core reads from the generated module, and nothing else:
//
// 1. The manifest (`vecdsl-manifest.json`): the four key parts and the SHA-256 of every file. The files are verified
//    again immediately before the load, so a module changed on disk after `prepare` is never loaded.
// 2. The runtime library the program imports (`vecdsl<Vendor>Runtime.ts`, written by the generator next to the
//    program), and the shared result-shape module `vecdslShapes.ts` where the target's runtime imports it. The core
//    never loads the generated copy: the vendor driver ships the library (SPEC 9.1) and hands the core its source text
//    and its loaded module (`VendorDriver.runtime()`); the core loads the program only when the source has the
//    bytes of the generated copy (line ends aside), so the code a driver runs is exactly the code `vecdsl gen` writes.
// 3. The program's `run` function, read as text and never executed: its result object lists one call per top-level
//    statement in document order (`<key>: await program.<method>(values.<name>!, ...)`), its `aliases` object maps each
//    vecDSL parameter to the TypeScript name of the value, and `const program = await <Class>.open(client)` names the
//    class whose methods are the statements' generated methods.
//
// The generated program is TypeScript for a CommonJS project (its tsconfig says `module: commonjs`). The core removes
// its types with Node's own `module.stripTypeScriptTypes` (mode "transform", Node 22.13 and later; no compiler is a
// dependency of the core), rewrites its top-level `import` and `export` declarations to CommonJS, and evaluates it
// with a `require` that gives the driver's runtime library for `./vecdsl<Vendor>Runtime`, Node's built-in modules for
// `node:` specifiers, and the driver's own `require` for the vendor SDK. Nothing is written to disk.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { builtinModules, createRequire } from "node:module";
import * as nodeModule from "node:module";
import { dirname, join } from "node:path";
import { runInThisContext } from "node:vm";
import { Key, RUNTIME_FILE, manifestFiles, programFiles, verified, type Module } from "./cache.js";

export class LoadFailure extends Error {
  /** The diagnostic's detail code. */
  readonly detail: string;

  constructor(message: string, detail = "vecdsl.core.load") {
    super(message);
    this.name = "LoadFailure";
    this.detail = detail;
  }
}

/** A runtime library a vendor driver ships (SPEC 9.1): the generated file's name, the text the driver installed, and
 * the module the driver loaded from it. */
export interface RuntimeLibrary {
  readonly file: string;
  readonly source: string;
  readonly module: unknown;
}

/** What a driver gives the core to load generated programs (an addition to the SPI of vdbc.d.ts). */
export interface RuntimeSupport {
  readonly libraries: readonly RuntimeLibrary[];
  /** Resolves the bare specifiers a generated program imports (the vendor SDK), from the driver's own folder. */
  readonly require?: (specifier: string) => unknown;
}

/** One statement's call in the generated `run`: the method and its arguments in order, as vecDSL parameter names. */
export interface Call {
  readonly key: string;
  readonly method: string;
  readonly arguments: readonly string[];
}

export interface Loaded {
  readonly programClass: new (client: unknown) => Record<string, unknown>;
  readonly calls: readonly Call[];
  readonly programFile: string;
  /** Runtime library file -> SHA-256 of the generated file the core compared with the driver's. */
  readonly runtimes: Readonly<Record<string, string>>;
  readonly exports: Readonly<Record<string, unknown>>;
}

const LOADED = new Map<string, Record<string, unknown>>();

function normalized(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

function sha256(text: string): string {
  return createHash("sha256").update(text, "utf8").digest("hex");
}

// ---------------------------------------------------------------- reading run()

/** The program class and the calls of the generated `run` function, in document order. */
export function readRun(source: string): { className: string; calls: Call[] } {
  const start = source.search(/^export async function run\(/m);
  if (start < 0) throw new LoadFailure("the generated program has no run function");
  const end = source.indexOf("\n}\n", start);
  const run = source.slice(start, end < 0 ? undefined : end);
  const opened = /const program = await ([A-Za-z_$][\w$]*)\.open\(client\);/.exec(run);
  const result = /return \{([\s\S]*?)\};/.exec(run);
  if (!opened || !result) throw new LoadFailure("the generated run function has no program class or no result object");
  const aliases = new Map<string, string>();
  const table = /const aliases: Record<string, string> = \{([^}]*)\};/.exec(source);
  if (table) {
    for (const pair of (table[1] as string).matchAll(/"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"/g)) {
      aliases.set(JSON.parse(`"${pair[2] as string}"`) as string, JSON.parse(`"${pair[1] as string}"`) as string);
    }
  }
  // One entry per line, or all of them on one line when they fit.
  const calls: Call[] = [];
  let rest = (result[1] as string).trim();
  while (rest !== "") {
    const call = /^("?)([^":\s]+)\1:\s*await program\.([A-Za-z_$][\w$]*)\(([^()]*)\)\s*(?:,\s*|$)/.exec(rest);
    if (!call) throw new LoadFailure(`an entry of the generated run function is not a call of a statement's method: ${rest.split("\n")[0] as string}`);
    rest = rest.slice(call[0].length);
    const args: string[] = [];
    const list = (call[4] as string).trim();
    if (list !== "") {
      for (const argument of list.replace(/,$/, "").split(",")) {
        const value = /^\s*values\.([A-Za-z_$][\w$]*)!?\s*$/.exec(argument);
        if (!value) throw new LoadFailure(`the call of ${call[2] as string} in the generated run function passes ${argument.trim()}`);
        const name = value[1] as string;
        args.push(aliases.get(name) ?? name);
      }
    }
    calls.push({ key: call[2] as string, method: call[3] as string, arguments: args });
  }
  return { className: opened[1] as string, calls };
}

// ---------------------------------------------------------------- TypeScript to CommonJS

type Strip = (code: string, options: { mode: "strip" | "transform"; sourceMap?: boolean }) => string;

function stripTypes(code: string, file: string): string {
  const strip = (nodeModule as unknown as { stripTypeScriptTypes?: Strip }).stripTypeScriptTypes;
  if (typeof strip !== "function") {
    throw new LoadFailure(`Node ${process.version} has no module.stripTypeScriptTypes (Node 22.13 or later), so the `
      + `generated program ${file} cannot be loaded`, "vecdsl.core.import");
  }
  // The function is experimental in Node 22 and announces it once with a warning; the core asks for it, so the
  // warning is not passed on (any other warning is).
  const emit = process.emitWarning;
  process.emitWarning = ((warning: string | Error, ...rest: unknown[]) => {
    const text = typeof warning === "string" ? warning : warning.message;
    if (/stripTypeScriptTypes/.test(text)) return;
    (emit as (...args: unknown[]) => void).call(process, warning, ...rest);
  }) as typeof process.emitWarning;
  try {
    return strip(code, { mode: "transform", sourceMap: false });
  } catch (error) {
    throw new LoadFailure(`the generated program ${file} could not be read as TypeScript: ${String(error)}`,
      "vecdsl.core.import");
  } finally {
    process.emitWarning = emit;
  }
}

const IMPORT = /^import\s+([\s\S]*?)\s+from\s+("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*');?[ \t]*$/gm;
const BARE_IMPORT = /^import\s+("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*');?[ \t]*$/gm;
const EXPORT = /^export\s+(async\s+function\*?|function\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)/gm;

function bindings(clause: string, specifier: string, counter: { n: number }): string {
  const source = `__vdbc_require(${specifier})`;
  const parts: string[] = [];
  let rest = clause.trim();
  const defaultMatch = /^([A-Za-z_$][\w$]*)\s*(?:,\s*|$)/.exec(rest);
  if (defaultMatch && !rest.startsWith("{") && !rest.startsWith("*")) {
    rest = rest.slice(defaultMatch[0].length).trim();
    parts.push(`const ${defaultMatch[1] as string} = __vdbc_default(${source});`);
  }
  if (rest.startsWith("*")) {
    const ns = /^\*\s+as\s+([A-Za-z_$][\w$]*)$/.exec(rest);
    if (!ns) throw new LoadFailure(`an import of the generated program cannot be read: import ${clause} from ${specifier}`);
    parts.push(`const ${ns[1] as string} = ${source};`);
  } else if (rest.startsWith("{")) {
    const inner = rest.replace(/^\{|\}$/g, "");
    const names = inner.split(",").map((n) => n.trim()).filter((n) => n !== "" && !n.startsWith("type "));
    const mapped = names.map((n) => {
      const alias = /^([A-Za-z_$][\w$]*)\s+as\s+([A-Za-z_$][\w$]*)$/.exec(n);
      return alias ? `${alias[1] as string}: ${alias[2] as string}` : n;
    });
    counter.n++;
    if (mapped.length > 0) parts.push(`const { ${mapped.join(", ")} } = ${source};`);
  } else if (rest !== "") {
    throw new LoadFailure(`an import of the generated program cannot be read: import ${clause} from ${specifier}`);
  }
  return parts.join(" ");
}

/** The CommonJS form of a module whose types were removed: top-level imports become `const` bindings of
 * `__vdbc_require`, top-level exported declarations lose `export` and are assigned to `exports` at the end. */
export function toCommonJs(code: string, file: string): string {
  const counter = { n: 0 };
  let out = code.replace(IMPORT, (_all, clause: string, specifier: string) => {
    if (/^type\s/.test(clause.trim())) return "";
    return bindings(clause, specifier, counter);
  });
  out = out.replace(BARE_IMPORT, (_all, specifier: string) => `__vdbc_require(${specifier});`);
  const exported: string[] = [];
  out = out.replace(EXPORT, (_all, declaration: string, name: string) => {
    exported.push(name);
    return `${declaration} ${name}`;
  });
  if (/^\s*(import|export)\b/m.test(out)) {
    const line = (/^\s*((?:import|export)\b.*)$/m.exec(out) as RegExpExecArray)[1] as string;
    throw new LoadFailure(`the generated program ${file} has a declaration the core cannot load: ${line.slice(0, 120)}`,
      "vecdsl.core.import");
  }
  return `${out}\n${exported.map((name) => `exports.${name} = ${name};`).join("\n")}\n`;
}

function defaultOf(module: unknown): unknown {
  if (module !== null && (typeof module === "object" || typeof module === "function")
    && Object.prototype.hasOwnProperty.call(module, "default")) {
    return (module as { default: unknown }).default;
  }
  return module;
}

const BUILTIN = new Set(builtinModules);
const NODE_REQUIRE = createRequire(import.meta.url);

function evaluate(code: string, file: string, folder: string,
  resolve: (specifier: string) => unknown): Record<string, unknown> {
  const exports: Record<string, unknown> = {};
  const module = { exports, id: file, filename: file, loaded: false };
  const requireFunction = Object.assign((specifier: string) => resolve(specifier), { main: undefined });
  const wrapper = runInThisContext(
    `(function (exports, require, module, __filename, __dirname, __vdbc_require, __vdbc_default) {${code}\n})`,
    { filename: file });
  try {
    (wrapper as (...args: unknown[]) => void)(exports, requireFunction, module, file, folder, resolve, defaultOf);
  } catch (error) {
    throw new LoadFailure(`the generated program ${file} failed while it was loaded: ${String(error)}`,
      "vecdsl.core.import");
  }
  module.loaded = true;
  return module.exports;
}

// ---------------------------------------------------------------- loading

function runtimeCheck(folder: string, files: readonly string[], support: RuntimeSupport | null): Map<string, RuntimeLibrary> {
  const found = new Map<string, RuntimeLibrary>();
  for (const path of files) {
    const name = path.slice(path.lastIndexOf("/") + 1);
    const generated = normalized(readFileSync(join(folder, path), "utf8"));
    const library = support?.libraries.find((entry) => entry.file === name);
    if (!library) {
      throw new LoadFailure(`the runtime library ${name} that the generated program imports is not installed; the `
        + "vendor driver ships it (SPEC 9.1)", "vecdsl.core.runtime");
    }
    const installed = normalized(library.source);
    if (installed !== generated) {
      throw new LoadFailure(`the installed runtime library ${name} (SHA-256 ${sha256(installed).slice(0, 16)}) differs `
        + `from the one the toolchain generated (SHA-256 ${sha256(generated).slice(0, 16)}): the driver and the `
        + "toolchain do not belong together", "vecdsl.core.runtime");
    }
    found.set(name, library);
  }
  return found;
}

/** Verify the module's files against its manifest, check the runtime library, load the program file. */
export function load(module: Module, key: Key, support: RuntimeSupport | null): Loaded {
  const manifest = verified(module.folder, key);
  if (manifest === null) {
    throw new LoadFailure("the generated module no longer matches its manifest (a file changed or the key differs); "
      + "prepare the program again", "vecdsl.core.manifest");
  }
  const typescript = manifestFiles(manifest).map((e) => e.path).filter((path) => path.endsWith(".ts"));
  const runtimes = typescript.filter((path) => RUNTIME_FILE.test(path.slice(path.lastIndexOf("/") + 1)));
  const programs = programFiles(manifest);
  if (programs.length !== 1) {
    throw new LoadFailure(`the generated module has ${programs.length} program files, the core loads exactly one`);
  }
  const programPath = join(module.folder, programs[0] as string);
  const source = readFileSync(programPath, "utf8");
  const libraries = runtimeCheck(module.folder, runtimes, support);
  const { className, calls } = readRun(source);
  const identity = sha256(source) + [...libraries.values()].map((l) => sha256(normalized(l.source))).join("");
  let exports = LOADED.get(identity);
  if (exports === undefined) {
    const code = toCommonJs(stripTypes(source, programs[0] as string), programs[0] as string);
    const resolve = (specifier: string): unknown => {
      if (specifier.startsWith("./") || specifier.startsWith("../")) {
        const stem = specifier.slice(specifier.lastIndexOf("/") + 1).replace(/\.(ts|js)$/, "");
        const library = libraries.get(`${stem}.ts`);
        if (library) return library.module;
        throw new LoadFailure(`the generated program imports ${specifier}, which is no runtime library of the driver`,
          "vecdsl.core.import");
      }
      if (specifier.startsWith("node:") || BUILTIN.has(specifier)) return NODE_REQUIRE(specifier);
      if (support?.require) return support.require(specifier);
      throw new LoadFailure(`the generated program imports ${specifier}, and the driver resolves no package`,
        "vecdsl.core.import");
    };
    try {
      exports = evaluate(code, programPath, dirname(programPath), resolve);
    } catch (error) {
      if (error instanceof LoadFailure) throw error;
      throw new LoadFailure(`the generated program ${programs[0] as string} could not be loaded: ${String(error)}`,
        "vecdsl.core.import");
    }
    LOADED.set(identity, exports);
  }
  const programClass = exports[className];
  if (typeof programClass !== "function") throw new LoadFailure(`the generated program has no class ${className}`);
  const prototype = (programClass as { prototype: Record<string, unknown> }).prototype;
  for (const call of calls) {
    if (typeof prototype[call.method] !== "function") {
      throw new LoadFailure(`the generated class ${className} has no method ${call.method}`);
    }
  }
  const checked: Record<string, string> = {};
  for (const path of runtimes) checked[path.slice(path.lastIndexOf("/") + 1)] = sha256(normalized(readFileSync(join(module.folder, path), "utf8")));
  return {
    programClass: programClass as new (client: unknown) => Record<string, unknown>, calls, programFile: programs[0] as string,
    runtimes: checked, exports,
  };
}

/** The generated method of one statement (`StatementPlan.compiled`, SPEC 9.3): builds the generated program class over
 * the runtime client the driver gives and calls the statement's method with the bound values, in the order of the
 * method's parameters. */
export function compiled(loaded: Loaded, call: Call): (runtimeClient: unknown, bindings: Readonly<Record<string, unknown>>) => Promise<unknown> {
  const run = async (runtimeClient: unknown, bindings: Readonly<Record<string, unknown>>): Promise<unknown> => {
    const program = new loaded.programClass(runtimeClient);
    const method = program[call.method] as (...args: unknown[]) => unknown;
    return await method.apply(program, call.arguments.map((name) => bindings[name]));
  };
  Object.defineProperty(run, "name", { value: call.method });
  return run;
}
