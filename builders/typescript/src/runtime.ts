/**
 * Generic runtime of the generated node layer (BUILDERS.md, sections 2 and 5).
 *
 * Nothing here knows a node, a member or an enumeration by name: `nodes.ts` installs a table (per node or
 * document-level type its members with a JSON key, a type code and whether it is required; the members of every
 * union; the literals of every enumeration), and `make` interprets it. The checks are the ones BUILDERS.md, section 5,
 * gives the builder, for callers without a type checker (JavaScript, an LLM's output): the JavaScript type of each
 * value, enumeration literals, union membership, required members and the qualified-name pattern of references.
 * Names, linking, capability and targets are the toolchain's; no validator rule is repeated here.
 *
 * Type codes (as in the Python runtime): s string, i integer, n number, b boolean, q qualified name, e:Enum,
 * u:Def (a node, document type or union), ?code nullable, [code list, x:code vendor-keyed blocks (N13),
 * m:code string-keyed map, c:value constant, k:v1|v2 inline enumeration.
 */

/** One member: JSON key, type code, required. */
export type Member = readonly [key: string, code: string, required: boolean];

/** The table `nodes.ts` generates. */
export interface Table {
  readonly irVersion: string;
  readonly program: string;
  readonly nodes: Readonly<Record<string, { readonly tag: string | null; readonly factory: string;
    readonly fields: readonly Member[] }>>;
  readonly unions: Readonly<Record<string, readonly string[]>>;
  readonly enums: Readonly<Record<string, readonly string[]>>;
}

/** A value the node layer cannot hold. The message names the type, the member and what was expected. */
export class BuilderError extends TypeError {
  constructor(message: string) {
    super(message);
    this.name = "BuilderError";
  }
}

const QNAME = /^[^.#/]+(\.[^.#/]+)*(#[1-9][0-9]*)?$/;

let table: Table | undefined;
const enumSets = new Map<string, ReadonlySet<string>>();
const unionSets = new Map<string, ReadonlySet<string>>();
const keySets = new Map<string, ReadonlySet<string>>();

/** Called once by `nodes.ts`. */
export function install(generated: Table): void {
  table = generated;
  for (const [name, values] of Object.entries(generated.enums)) enumSets.set(name, new Set(values));
  for (const [name, members] of Object.entries(generated.unions)) unionSets.set(name, new Set(members));
  for (const [name, info] of Object.entries(generated.nodes)) {
    unionSets.set(name, new Set([name]));
    keySets.set(name, new Set(info.fields.map((f) => f[0])));
  }
}

/** The installed table (for code that is generic over it: ir2builder, the TCK). */
export function schema(): Table {
  if (table === undefined) throw new Error("the node layer is not loaded");
  return table;
}

function shown(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "an array";
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (typeof value === "object") {
    const tag = (value as { $type?: unknown }).$type;
    return typeof tag === "string" ? tag : "an object";
  }
  return typeof value;
}

function fail(where: string, expected: string, value: unknown): BuilderError {
  return new BuilderError(`${where}: expected ${expected}, got ${shown(value)}`);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The default N1 gives an unwritten member of the code. */
function defaultOf(code: string): unknown {
  if (code.startsWith("?")) return null;
  if (code.startsWith("[")) return Object.freeze([]);
  if (code.startsWith("x:") || code.startsWith("m:")) return Object.freeze({});
  if (code === "b") return false;
  if (code.startsWith("c:")) return code.slice(2);
  if (code.startsWith("k:")) {
    const values = code.slice(2).split("|");
    return values[values.length - 1];
  }
  return undefined;
}

/** Checks one value against its code; returns it (lists and maps copied and frozen). */
export function check(value: unknown, code: string, where: string): unknown {
  if (code.startsWith("?")) return value === null ? null : check(value, code.slice(1), where);
  if (value === null || value === undefined) throw fail(where, describe(code), value);
  if (code.startsWith("[")) {
    if (!Array.isArray(value)) throw fail(where, "an array", value);
    return Object.freeze(value.map((item, index) => check(item, code.slice(1), `${where}[${index}]`)));
  }
  if (code.startsWith("x:")) {
    if (!isObject(value)) throw fail(where, "an object from vendor id to blocks", value);
    const out: Record<string, unknown> = {};
    for (const [vendor, blocks] of Object.entries(value)) {
      check(vendor, "e:VendorId", `${where} key`);
      if (!Array.isArray(blocks)) throw fail(`${where}[${vendor}]`, "an array of blocks", blocks);
      out[vendor] = Object.freeze(blocks.map((block, index) => check(block, "[" + code.slice(2),
        `${where}[${vendor}][${index}]`)));
    }
    return Object.freeze(out);
  }
  if (code.startsWith("m:")) {
    if (!isObject(value)) throw fail(where, "an object", value);
    const out: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(value)) out[key] = check(item, code.slice(2), `${where}[${key}]`);
    return Object.freeze(out);
  }
  if (code.startsWith("e:")) {
    const name = code.slice(2);
    const values = enumSets.get(name);
    if (typeof value !== "string" || values === undefined || !values.has(value)) {
      throw fail(where, `a literal of ${name} (${[...(values ?? [])].sort().join(", ")})`, value);
    }
    return value;
  }
  if (code.startsWith("u:")) {
    const name = code.slice(2);
    const members = unionSets.get(name);
    if (members === undefined) throw new Error(`unknown $def ${name}`);
    const docType = schema().nodes[name]?.tag === null;
    if (docType) {
      if (!isObject(value) || "$type" in value) throw fail(where, `a ${name} object`, value);
      return value;
    }
    const tag = isObject(value) ? value.$type : undefined;
    if (typeof tag !== "string" || !members.has(tag)) {
      throw fail(where, `a node of ${name} (${[...members].sort().join(", ")})`, value);
    }
    return value;
  }
  if (code.startsWith("c:")) {
    if (value !== code.slice(2)) throw fail(where, JSON.stringify(code.slice(2)), value);
    return value;
  }
  if (code.startsWith("k:")) {
    const values = code.slice(2).split("|");
    if (typeof value !== "string" || !values.includes(value)) {
      throw fail(where, values.map((v) => JSON.stringify(v)).join(" or "), value);
    }
    return value;
  }
  switch (code) {
    case "s":
      if (typeof value !== "string") throw fail(where, "a string", value);
      return value;
    case "q":
      if (typeof value !== "string" || !QNAME.test(value)) {
        throw fail(where, "a qualified name such as 'products.embedding'", value);
      }
      return value;
    case "b":
      if (typeof value !== "boolean") throw fail(where, "a boolean", value);
      return value;
    case "i":
      if (typeof value !== "number" || !Number.isInteger(value)) throw fail(where, "an integer", value);
      return value;
    case "n":
      if (typeof value !== "number" || !Number.isFinite(value)) throw fail(where, "a finite number", value);
      return value;
    default:
      throw new Error(`unknown type code ${code}`);
  }
}

function describe(code: string): string {
  const simple: Record<string, string> = { s: "a string", q: "a qualified name", b: "a boolean", i: "an integer",
    n: "a number" };
  return simple[code] ?? `a value (${code})`;
}

/**
 * Builds the IR object of a node or document-level type from its arguments: `$type` first, every member in schema
 * order, unwritten ones as N1 gives them (null, false, [] or {}), each value checked. The result is frozen. A
 * missing required member or an unknown member is a `BuilderError`.
 */
export function make(def: string, args: unknown): object {
  const info = schema().nodes[def];
  if (info === undefined) throw new Error(`unknown $def ${def}`);
  if (!isObject(args)) throw fail(def, "an object of arguments", args);
  const keys = keySets.get(def) as ReadonlySet<string>;
  for (const key of Object.keys(args)) {
    if (key === "$type" && args.$type === info.tag) continue;
    if (!keys.has(key)) throw new BuilderError(`${def}: unknown member ${JSON.stringify(key)}`);
  }
  const out: Record<string, unknown> = {};
  if (info.tag !== null) out.$type = info.tag;
  for (const [key, code, required] of info.fields) {
    const value = args[key];
    if (value === undefined) {
      if (required) throw new BuilderError(`${def}.${key}: required, missing`);
      out[key] = defaultOf(code);
    } else {
      out[key] = check(value, code, `${def}.${key}`);
    }
  }
  return Object.freeze(out);
}
