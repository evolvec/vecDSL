// @vecdsl/tag: vecDSL programs written inside TypeScript as tagged templates (vecdsl-lint/EMBEDDING.md, "The vecdsl
// tag"). An interpolation `${x}` is a bound parameter, never text: the tag rewrites it into a generated parameter slot
// `$__p1` in a value position, declares the slot in the program header with the type of the value, and binds the value
// when the program is prepared. An interpolation anywhere else (a name, a keyword, a string, a comment, the header) is
// VL001, raised when the tag runs. The program text is cached per template strings array, so a call site produces the
// same text, and so the same IR hash, at every call.
//
//   import { vecdsl } from "@vecdsl/tag";
//   const program = vecdsl`script s targets [ duckdb ] ...
//     similar: vector-search in products top 3 query vector ${embedding} using embedding output [title]
//       where price lte ${maxPrice}`;
//   const statement = await program.prepare(connection);     // connection.prepare(program.text) and the bindings
//   const result = await statement.execute();
//
// No runtime dependency: @vecdsl/driver is a peer, imported for its types only; prepare and execute call the
// connection the application passes.

import type {
  Connection, Diagnostic, ExecutionResult, ParameterValue, ParamType, PrepareOptions, PreparedStatement,
} from "@vecdsl/driver";
import { analyze, SLOT, type Refusal } from "./positions.js";
import { Typed, typeOf, valueOf } from "./types.js";

export { Typed, typeOf as inferType, type TypeProblem } from "./types.js";
export { analyze, SLOT, type Analysis, type Refusal, type SlotVerdict, type Token } from "./positions.js";

/** The prefix of generated parameter names; a program that uses a name of this form gets the next free numbers. */
export const SLOT_PREFIX = "__p";

/** Raised by the tag itself, before any toolchain call. `code` is VL001 (an interpolation outside a value position) or
 * VL004 (an interpolated value without a vecDSL parameter type, or whose type changed at this call site). */
export class TagError extends Error {
  override readonly name = "TagError";
  constructor(
    readonly code: "VL001" | "VL004",
    message: string,
    /** The index of the interpolation (0-based), as in the template's `${...}` order. */
    readonly expression: number,
    /** Line and column (1-based, UTF-16 units) of the interpolation's `$` within the template text, as the template
     * would read with each `${...}` written out as one character. */
    readonly line: number,
    readonly column: number,
  ) {
    super(message);
  }
}

/** One generated parameter. */
export interface Slot {
  /** Its name without `$`, e.g. `__p1`. */
  readonly name: string;
  readonly type: ParamType;
  /** The interpolations bound to it (one, or several when the same object is interpolated more than once). */
  readonly expressions: readonly number[];
}

/** Where a range of the program text comes from. */
export type Origin =
  | { readonly kind: "template"; readonly chunk: number; readonly offset: number }
  | { readonly kind: "expression"; readonly expression: number }
  | { readonly kind: "declaration"; readonly slot: string };

/** The value the tag returns: program text accepted as is by `Connection.prepare`, and the bindings of its slots. */
export interface Program {
  /** The program text with the slots written as `$__pN` and declared as `param __pN : <type>`. */
  readonly text: string;
  /** The value of each slot, by slot name. */
  readonly bindings: Readonly<Record<string, ParameterValue>>;
  readonly slots: readonly Slot[];
  /** The template's strings (the cache key). */
  readonly strings: TemplateStringsArray;
  /** `connection.prepare(text, options)` and then `bindAll(bindings)`. Explicit `$name` parameters of the template are
   * bound afterwards on the returned statement, as with any prepared program. */
  prepare(connection: Connection, options?: PrepareOptions): Promise<PreparedStatement>;
  /** prepare, bind `parameters` (the template's own `$name` parameters), execute, close. */
  execute(connection: Connection, parameters?: Readonly<Record<string, ParameterValue>>): Promise<ExecutionResult>;
  /** Where an offset of `text` comes from. */
  origin(offset: number): Origin;
  /** A diagnostic's position in the template: the chunk and the offset in it, the interpolation, or null when the
   * diagnostic has no range or falls on a generated declaration. */
  locate(diagnostic: Pick<Diagnostic, "range">): Origin | null;
  /** The text. */
  toString(): string;
}

interface Compiled {
  readonly text: string;
  readonly slots: readonly Slot[];
  /** Sorted segments of the text: [start, end, origin]. */
  readonly segments: readonly (readonly [number, number, Origin])[];
}

interface Site {
  /** Refusals are a property of the strings alone: computed once per call site. */
  readonly analysis: ReturnType<typeof analyze>;
  readonly joined: string;
  /** Compiled texts by shape: which interpolations share a slot and their types. */
  readonly shapes: Map<string, Compiled>;
}

const sites = new WeakMap<TemplateStringsArray, Site>();

const REFUSAL_TEXT: Record<Refusal, string> = {
  string: "inside a string literal; interpolate the whole value instead, for example `title eq ${t}`",
  comment: "inside a comment",
  joined: "joined to a name or keyword; it would change the name rather than supply a value",
  header: "in the program header; the header takes literals only (declare a param with a literal default instead)",
  position: "in a name, keyword or other non-value position; only a Literal position takes a parameter",
};

function lineColumn(joined: string, offset: number): [number, number] {
  let line = 1;
  let start = 0;
  for (let i = 0; i < offset; i++) {
    if (joined[i] === "\n") { line++; start = i + 1; }
  }
  return [line, offset - start + 1];
}

function siteOf(strings: TemplateStringsArray): Site {
  let site = sites.get(strings);
  if (site !== undefined) return site;
  const joined = cooked(strings).join(SLOT);
  const analysis = analyze(joined);
  site = { analysis, joined, shapes: new Map() };
  sites.set(strings, site);
  return site;
}

function cooked(strings: TemplateStringsArray): string[] {
  return strings.map((s, i) => {
    if (s === undefined) {
      throw new TagError("VL001", `chunk ${i} of the template has an invalid escape sequence`, i, 0, 0);
    }
    return s;
  });
}

/** The tag. */
export function vecdsl(strings: TemplateStringsArray, ...values: unknown[]): Program {
  const site = siteOf(strings);
  for (const verdict of site.analysis.verdicts) {
    if (verdict.refusal !== null) {
      const [line, column] = lineColumn(site.joined, verdict.offset);
      throw new TagError("VL001", `interpolation ${verdict.slot + 1} at ${line}:${column} is `
        + `${REFUSAL_TEXT[verdict.refusal]} (the vecdsl tag binds every \${...} as a parameter and never splices text)`,
        verdict.slot, line, column);
    }
  }
  // one slot per interpolation; the same object (not primitive) interpolated twice shares a slot
  const owner: number[] = [];
  const types: ParamType[] = [];
  for (let e = 0; e < values.length; e++) {
    const value = values[e];
    let shared = -1;
    if (value !== null && (typeof value === "object" || typeof value === "function")) {
      shared = values.findIndex((other, j) => j < e && other === value);
    }
    if (shared >= 0) { owner.push(owner[shared] as number); continue; }
    const typed = typeOf(value);
    if ("reason" in typed) {
      const verdict = site.analysis.verdicts[e];
      const [line, column] = lineColumn(site.joined, verdict?.offset ?? 0);
      throw new TagError("VL004", `interpolation ${e + 1} at ${line}:${column}: ${typed.reason}`, e, line, column);
    }
    owner.push(types.length);
    types.push(typed.type);
  }
  const shape = owner.join(",") + "|" + types.join(",");
  let compiled = site.shapes.get(shape);
  if (compiled === undefined) {
    const known = site.shapes.values().next().value as Compiled | undefined;
    if (known !== undefined) {
      // a call site whose types change between calls would change the program, and so its IR hash
      const before = known.slots.map((s) => s.type).join(",");
      const now = types.join(",");
      if (before !== now && known.slots.length === types.length) {
        const index = types.findIndex((t, i) => known.slots[i]?.type !== t);
        const e = owner.indexOf(index);
        const verdict = site.analysis.verdicts[e];
        const [line, column] = lineColumn(site.joined, verdict?.offset ?? 0);
        throw new TagError("VL004", `interpolation ${e + 1} at ${line}:${column} was a ${known.slots[index]?.type} at the `
          + `first call of this template and is a ${types[index]} now; wrap the value (vecdsl.${known.slots[index]?.type}(...)) `
          + "so the program, and its IR hash, stays the same", e, line, column);
      }
    }
    compiled = compile(strings, site, owner, types);
    site.shapes.set(shape, compiled);
  }
  const bindings: Record<string, ParameterValue> = {};
  for (const slot of compiled.slots) bindings[slot.name] = valueOf(values[slot.expressions[0] as number]);
  return makeProgram(strings, compiled, Object.freeze(bindings));
}

function compile(strings: TemplateStringsArray, site: Site, owner: readonly number[], types: readonly ParamType[]): Compiled {
  const chunks = cooked(strings);
  const names: string[] = [];
  let next = 1;
  for (let s = 0; s < types.length; s++) {
    while (site.analysis.words.has(`${SLOT_PREFIX}${next}`)) next++;
    names.push(`${SLOT_PREFIX}${next++}`);
  }
  const slots: Slot[] = types.map((type, s) => ({
    name: names[s] as string, type, expressions: owner.flatMap((o, e) => (o === s ? [e] : [])),
  }));
  // the declarations go before the first statement, on its line, so every line keeps its number
  const at = site.analysis.declarationOffset;
  const segments: [number, number, Origin][] = [];
  let text = "";
  const piece = (chunk: number, from: number, to: number): void => {
    if (to <= from) return;
    segments.push([text.length, text.length + (to - from), { kind: "template", chunk, offset: from }]);
    text += (chunks[chunk] as string).slice(from, to);
  };
  const declare = (): void => {
    for (const slot of slots) {
      const declaration = `param ${slot.name} : ${slot.type} `;
      segments.push([text.length, text.length + declaration.length, { kind: "declaration", slot: slot.name }]);
      text += declaration;
    }
  };
  let base = 0;
  let declared = slots.length === 0;
  for (let c = 0; c < chunks.length; c++) {
    const length = (chunks[c] as string).length;
    if (!declared && at >= base && at <= base + length) {
      piece(c, 0, at - base);
      declare();
      declared = true;
      piece(c, at - base, length);
    } else {
      piece(c, 0, length);
    }
    if (c < chunks.length - 1) {
      const name = "$" + (names[owner[c] as number] as string);
      segments.push([text.length, text.length + name.length, { kind: "expression", expression: c }]);
      text += name;
    }
    base += length + 1;
  }
  if (!declared) declare();
  return { text, slots, segments };
}

function makeProgram(strings: TemplateStringsArray, compiled: Compiled, bindings: Readonly<Record<string, ParameterValue>>): Program {
  const origin = (offset: number): Origin => {
    for (const [start, end, o] of compiled.segments) {
      if (offset >= start && offset < end) {
        return o.kind === "template" ? { kind: "template", chunk: o.chunk, offset: o.offset + (offset - start) } : o;
      }
    }
    const last = compiled.segments[compiled.segments.length - 1];
    return last !== undefined && last[2].kind === "template"
      ? { kind: "template", chunk: last[2].chunk, offset: last[2].offset + (offset - last[0]) }
      : { kind: "template", chunk: strings.length - 1, offset: 0 };
  };
  const program: Program = {
    text: compiled.text,
    bindings,
    slots: compiled.slots,
    strings,
    async prepare(connection, options) {
      const statement = await connection.prepare(compiled.text, options);
      try {
        if (compiled.slots.length > 0) statement.bindAll(bindings);
      } catch (error) {
        await statement.close();
        throw error;
      }
      return statement;
    },
    async execute(connection, parameters) {
      const statement = await program.prepare(connection);
      try {
        if (parameters !== undefined) statement.bindAll(parameters);
        return await statement.execute();
      } finally {
        await statement.close();
      }
    },
    origin,
    locate(diagnostic) {
      const range = diagnostic.range;
      if (range === null) return null;
      const o = origin(range.offset);
      return o.kind === "declaration" ? null : o;
    },
    toString() {
      return compiled.text;
    },
  };
  return Object.freeze(program);
}

/** Explicit types for values whose type the tag cannot infer, or to pin a type: `${vecdsl.int(3)}`. */
export namespace vecdsl {
  export const vector = (value: readonly number[] | Float32Array): Typed => new Typed("vector", value);
  export const sparse_vector = (value: { readonly indices: readonly number[]; readonly values: readonly number[] }): Typed =>
    new Typed("sparse_vector", value);
  export const multi_vector = (value: readonly (readonly number[])[]): Typed => new Typed("multi_vector", value);
  export const text = (value: string): Typed => new Typed("text", value);
  export const int = (value: number | bigint): Typed => new Typed("int", value);
  export const float = (value: number): Typed => new Typed("float", value);
  export const bool = (value: boolean): Typed => new Typed("bool", value);
  export const string_list = (value: readonly string[]): Typed => new Typed("string_list", value);
  export const records = (value: readonly Readonly<Record<string, unknown>>[]): Typed => new Typed("records", value);
  export const json = (value: ParameterValue): Typed => new Typed("json", value);
}

export default vecdsl;
