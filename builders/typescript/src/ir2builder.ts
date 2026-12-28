/**
 * ir2builder for TypeScript (BUILDERS.md, section 8): an IR document to a TypeScript module that builds its program.
 *
 *     vecdsl-ir2builder program.ir.json [-o program.ts] [--style short|nodes] [--name program] [--title "..."]
 *     vecdsl ir program.vecDSL | vecdsl-ir2builder -
 *
 * The module imports what it uses from `@vecdsl/builder` and exports the `Script` as a constant; it passes
 * `tsc --strict`. Running it and calling `toIr(program)` gives back the input's program without its derived parts
 * (`$norm`, spans, literals), which the TCK checks for every sample. Style `nodes` writes factories only; style
 * `short` (default) writes literals and slots with `lit`, `vector`, `param`, `env`, which build the same nodes.
 * Enumeration values are written as their string literals (`"cosine"`), which the literal types check.
 *
 * Generic over the generated table: no node, member or enumeration is named here.
 */
import "./nodes.js";
import { schema } from "./runtime.js";

const WIDTH = 110;
const IDENTIFIER = /^[A-Za-z_$][\w$]*$/;

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
type JsonObject = { [key: string]: Json };

function isDefault(value: Json | undefined, code: string): boolean {
  if (value === undefined) return true;
  if (code.startsWith("?")) return value === null;
  if (code.startsWith("[")) return value === null || (Array.isArray(value) && value.length === 0);
  if (code.startsWith("x:") || code.startsWith("m:")) {
    return value === null || (typeof value === "object" && Object.keys(value).length === 0);
  }
  if (code === "b") return value === false || value === null;
  return false;
}

function key(name: string): string {
  return IDENTIFIER.test(name) ? name : JSON.stringify(name);
}

class Writer {
  readonly imports = new Set<string>();

  constructor(private readonly style: "short" | "nodes") {}

  expr(value: Json | undefined, code: string, indent: number): string {
    if (value === null || value === undefined) return "null";
    if (code.startsWith("?")) return this.expr(value, code.slice(1), indent);
    if (code.startsWith("[")) {
      return this.call("[", "]", (value as Json[]).map((item) => this.expr(item, code.slice(1), indent + 2)), indent);
    }
    if (code.startsWith("x:")) {
      const entries = Object.entries(value as JsonObject).map(([vendor, blocks]) => `${key(vendor)}: ${this.call("[",
        "]", (blocks as Json[][]).map((block) => this.call("[", "]", block.map((item) => this.expr(item,
          code.slice(2), indent + 6)), indent + 4)), indent + 2)}`);
      return this.call("{ ", " }", entries, indent, "{", "}");
    }
    if (code.startsWith("m:")) {
      const entries = Object.entries(value as JsonObject).map(([k, v]) => `${JSON.stringify(k)}: ${this.expr(v,
        code.slice(2), indent + 2)}`);
      return this.call("{ ", " }", entries, indent, "{", "}");
    }
    if (code.startsWith("u:")) return this.node(value as JsonObject, indent, code);
    if (code === "b") return value ? "true" : "false";
    if (code === "i" || code === "n") return String(value);
    return JSON.stringify(value);
  }

  private short(node: JsonObject, code: string, indent: number): string | null {
    if (this.style !== "short" || code !== "u:Literal.any") return null;
    const tag = String(node.$type);
    const info = schema().nodes[tag];
    if (info === undefined) return null;
    for (const [k, c] of info.fields) {
      if (!["value", "items", "param", "variable"].includes(k) && !isDefault(node[k], c)) return null;
    }
    if (tag === "ListLit") {
      const items = node.items as JsonObject[] | null;
      if (!items || items.length === 0) return null;
      if (!items.every((i) => i.$type === "NumberLit" && typeof i.value === "number")) return null;
      this.imports.add("vector");
      return this.call("vector(", ")", items.map((i) => String(i.value)), indent);
    }
    if ((tag === "NumberLit" || tag === "StringLit" || tag === "BoolLit") && node.value !== null
      && node.value !== undefined) {
      this.imports.add("lit");
      return `lit(${tag === "StringLit" ? JSON.stringify(node.value) : String(node.value)})`;
    }
    if (tag === "NullLit") {
      this.imports.add("lit");
      return "lit(null)";
    }
    if (tag === "ParamRef" && typeof node.param === "string") {
      this.imports.add("param");
      return `param(${JSON.stringify(node.param)})`;
    }
    if (tag === "EnvRef" && typeof node.variable === "string") {
      this.imports.add("env");
      return `env(${JSON.stringify(node.variable)})`;
    }
    return null;
  }

  node(node: JsonObject, indent: number, code = ""): string {
    const shortened = this.short(node, code, indent);
    if (shortened !== null) return shortened;
    if (typeof node !== "object" || node === null || typeof node.$type !== "string") {
      throw new Error(`expected an IR node for ${code.slice(2)}, got ${JSON.stringify(node)?.slice(0, 40)}`);
    }
    const info = schema().nodes[node.$type];
    if (info === undefined || info.tag === null) throw new Error(`unknown $type ${node.$type}`);
    this.imports.add(info.factory);
    const args: string[] = [];
    for (const [k, c, required] of info.fields) {
      const value = node[k];
      if (!required && isDefault(value, c)) continue;
      args.push(`${key(k)}: ${this.expr(value, c, indent + 2)}`);
    }
    if (args.length === 0) return `${info.factory}()`;
    return this.call(`${info.factory}({ `, " })", args, indent, `${info.factory}({`, "})");
  }

  call(opening: string, closing: string, args: readonly string[], indent: number, open = opening,
       close = closing): string {
    const flat = opening + args.join(", ") + closing;
    if (!flat.includes("\n") && indent + flat.length <= WIDTH) return flat;
    const pad = " ".repeat(indent + 2);
    return open.trimEnd() + "\n" + args.map((a) => `${pad}${a},\n`).join("") + " ".repeat(indent) + close.trimStart();
  }
}

/** Options of `toSource`. */
export interface SourceOptions {
  readonly style?: "short" | "nodes";
  readonly variable?: string;
  readonly title?: string;
  readonly from?: string;
}

/** The TypeScript module that builds the program of an IR document. */
export function toSource(document: unknown, options: SourceOptions = {}): string {
  const style = options.style ?? "short";
  if (typeof document !== "object" || document === null || !("program" in document)) {
    throw new Error("not an IR document: no member 'program' (a diagnostics document has none)");
  }
  const program = (document as { program: JsonObject }).program;
  const variable = options.variable ?? "program";
  const writer = new Writer(style);
  const body = writer.node(program, 0, "u:Script");
  const programType = schema().program;
  const names = [...writer.imports].sort();
  const title = options.title ?? `The program ${String(program.name ?? "")} as builder code`;
  const lines = [`// ${title} (generated by ir2builder, style ${style}).`];
  const specifiers = [...names, `type ${programType}`];
  const from = options.from ?? "@vecdsl/builder";
  const single = `import { ${specifiers.join(", ")} } from "${from}";`;
  if (single.length <= WIDTH) {
    lines.push(single);
  } else {
    lines.push("import {");
    let line = " ";
    for (const name of specifiers) {
      if (line.length + name.length + 2 > WIDTH) {
        lines.push(line.trimEnd());
        line = " ";
      }
      line += ` ${name},`;
    }
    lines.push(line.trimEnd());
    lines.push(`} from "${from}";`);
  }
  lines.push("", `export const ${variable}: ${programType} = ${body};`, "");
  return lines.join("\n");
}
