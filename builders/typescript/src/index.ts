/**
 * @vecdsl/builder: typed TypeScript builders for vecDSL programs, generated from the IR 1.1 schema.
 *
 * A builder program is an IR document: `toIr(script(...))` (or `program(...).toIr()`) returns the object that
 * `vecdsl ir` prints for the same program, without spans and without `$norm`, and the toolchain checks it exactly as it
 * checks parsed text (vdbc/BUILDERS.md). The builder adds no semantics of its own.
 *
 * - Node layer, generated (`nodes.ts`): an interface, an `...Args` interface and a factory per IR node
 *   (`vectorSearch({...})`), a discriminated union per `X.any`, a string-literal type and a constant object per
 *   enumeration (`"cosine"` or `EMetric.COSINE`).
 * - Ergonomic layer, hand-written here over the node layer: `program`, `lit`, `vector`, `sparse`, `param`, `env`,
 *   `ref`, `where`, `eq` ... `in_`, `and`, `or`, `not`, `queryVector`, `queryText`, `output`, `records`, `label`.
 */
import * as n from "./nodes.js";
import { BuilderError, make } from "./runtime.js";

export * from "./nodes.js";
export { BuilderError, check, schema, type Member, type Table } from "./runtime.js";
export { canonical, irHash, programIdentity, withoutNorm } from "./canonical.js";

/** The builder package version. */
export const VERSION = "0.1.0";

/** An IR document as a builder writes it (BUILDERS.md, section 6). */
export interface IrDocument {
  readonly "vecdsl-ir": string;
  readonly program: n.Script;
  readonly spans: Readonly<Record<string, never>>;
  readonly literals: Readonly<Record<string, never>>;
}

/** The IR document of a program: `vecdsl-ir`, `program`, and empty `spans` and `literals` (no source text). */
export function toIr(program: n.Script): IrDocument {
  if (typeof program !== "object" || program === null || program.$type !== "Script") {
    throw new BuilderError("toIr: expected a Script");
  }
  return { "vecdsl-ir": n.IR_VERSION, program, spans: {}, literals: {} };
}

// ---------------------------------------------------------------- literals

/** What `lit` accepts: a JavaScript value, or a literal node as it is. */
export type LiteralValue = string | number | boolean | null | n.LiteralAny | readonly LiteralValue[];

const LITERAL_TAGS = new Set(["StringLit", "NumberLit", "BoolLit", "NullLit", "ListLit", "SparseLit", "ParamRef",
  "EnvRef"]);

function isLiteralNode(value: unknown): value is n.LiteralAny {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    && LITERAL_TAGS.has(String((value as { $type?: unknown }).$type));
}

/** The literal node of a JavaScript value: string, number, boolean, null, an array (ListLit, recursively). */
export function lit(value: LiteralValue): n.LiteralAny {
  if (isLiteralNode(value)) return value;
  if (value === null) return n.nullLit();
  if (typeof value === "boolean") return n.boolLit({ value });
  if (typeof value === "number") return n.numberLit({ value });
  if (typeof value === "string") return n.stringLit({ value });
  if (Array.isArray(value)) return n.listLit({ items: value.map((item: LiteralValue) => lit(item)) });
  throw new BuilderError(`lit: no vecDSL literal for ${typeof value}`);
}

/** A dense vector literal: `vector(0.9, 0.1, 0.0)`. */
export function vector(...values: number[]): n.ListLit {
  return n.listLit({ items: values.map((value) => n.numberLit({ value })) });
}

/** A sparse vector literal from [index, weight] pairs, in order. */
export function sparse(entries: Iterable<readonly [number, number]>): n.SparseLit {
  return n.sparseLit({ entries: [...entries].map(([index, weight]) => n.sparseEntry({ index, weight })) });
}

/** `$name`: a reference to a program parameter (SEMANTICS N9). */
export function param(name: string): n.ParamRef {
  return n.paramRef({ param: name });
}

/** `env("V")`: an environment reference, resolved at execution (SEMANTICS N9). */
export function env(variable: string): n.EnvRef {
  return n.envRef({ variable });
}

/** Qualified names below a named object: `ref("products").title === "products.title"` (SEMANTICS N12). */
export type Ref = { readonly [member: string]: string } & { toString(): string };

export function ref(path: string): Ref {
  return new Proxy({} as Ref, {
    get(_target, key) {
      if (key === "toString" || key === Symbol.toPrimitive) return () => path;
      if (typeof key !== "string") return undefined;
      return `${path}.${key}`;
    },
  });
}

// ---------------------------------------------------------------- filters

function predicate(field: string | n.FieldPathAny, op: n.EComparisonOp, value: LiteralValue): n.Predicate {
  const target = typeof field === "string" ? n.fieldPath({ field }) : field;
  return n.predicate({ target, op, value: lit(value) });
}

/** `field == value`. */
export const eq = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "eq", value);
/** `field != value`. */
export const neq = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "neq", value);
/** `field < value`. */
export const lt = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "lt", value);
/** `field <= value`. */
export const lte = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "lte", value);
/** `field > value`. */
export const gt = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "gt", value);
/** `field >= value`. */
export const gte = (field: string | n.FieldPathAny, value: LiteralValue) => predicate(field, "gte", value);
/** `field in [values]`. */
export const in_ = (field: string | n.FieldPathAny, values: readonly LiteralValue[]) =>
  predicate(field, "in", values);
/** `field contains value`. */
export const contains = (field: string | n.FieldPathAny, value: LiteralValue) =>
  predicate(field, "contains", value);

/** Left-nested, as the grammar parses `a and b and c` (`{AndCondition.left=current}`). */
export function and(first: n.ConditionAny, second: n.ConditionAny, ...more: n.ConditionAny[]): n.AndCondition {
  let out = n.andCondition({ left: first, right: second });
  for (const condition of more) out = n.andCondition({ left: out, right: condition });
  return out;
}

/** Left-nested `or`. */
export function or(first: n.ConditionAny, second: n.ConditionAny, ...more: n.ConditionAny[]): n.OrCondition {
  let out = n.orCondition({ left: first, right: second });
  for (const condition of more) out = n.orCondition({ left: out, right: condition });
  return out;
}

/** `not condition`. */
export function not(operand: n.ConditionAny): n.NotCondition {
  return n.notCondition({ operand });
}

/** `where condition`. */
export function where(condition: n.ConditionAny): n.FilterBlock {
  return n.filterBlock({ condition });
}

// ---------------------------------------------------------------- inputs, outputs, records

/** A query vector input. */
export function queryVector(value: LiteralValue): n.QueryInput {
  return n.queryInput({ kind: "vector", value: lit(value) });
}

/** A query text input. */
export function queryText(value: LiteralValue): n.QueryInput {
  return n.queryInput({ kind: "text", value: lit(value) });
}

/** An output list of fields. */
export function output(...fields: string[]): n.OutputSpec {
  return n.outputSpec({ fields });
}

/** Inline records; each key is a field of `collection` and becomes the qualified name `collection.key`. */
export function records(collection: string, ...rows: Readonly<Record<string, LiteralValue>>[]): n.InlineRecords {
  return n.inlineRecords({
    records: rows.map((row) => n.recordLiteral({
      entries: Object.entries(row).map(([key, value]) => n.recordEntry({ field: `${collection}.${key}`,
        value: lit(value) })),
    })),
  });
}

// ---------------------------------------------------------------- statements and programs

/** The statement with its label (`name: statement`). */
export function label<M extends n.MethodAny>(name: string, statement: M): M {
  const { $type, ...members } = statement as M & { readonly name?: unknown };
  if (!("name" in members)) throw new BuilderError(`${$type}: a statement without a label`);
  return make($type, { ...members, name }) as M;
}

/** Options of `program`. */
export interface ProgramOptions {
  readonly targets?: readonly n.VendorId[];
  readonly version?: string | null;
  readonly description?: string | null;
  readonly hostLanguage?: n.EHostLanguage | null;
}

/** A program built statement by statement: `program("p", { targets: ["duckdb"] }).param(...).statement(...)`. */
export class ProgramBuilder {
  private readonly parameters: n.ParameterAny[] = [];
  private readonly methods: n.MethodAny[] = [];

  constructor(private readonly name: string, private readonly options: ProgramOptions = {}) {}

  /** A parameter, with a default when given. */
  param(name: string, type: n.EParamType, defaultValue?: LiteralValue): this {
    this.parameters.push(n.parameter({ name, type,
      defaultValue: defaultValue === undefined ? null : lit(defaultValue) }));
    return this;
  }

  /** A statement, labeled when `name` is not null. */
  statement(name: string | null, method: n.MethodAny): this {
    this.methods.push(name === null ? method : label(name, method));
    return this;
  }

  /** The `Script`. */
  build(): n.Script {
    return n.script({ name: this.name, targets: this.options.targets ?? [], version: this.options.version ?? null,
      description: this.options.description ?? null, hostLanguage: this.options.hostLanguage ?? null,
      parameters: this.parameters, methods: this.methods });
  }

  /** The IR document. */
  toIr(): IrDocument {
    return toIr(this.build());
  }
}

export function program(name: string, options: ProgramOptions = {}): ProgramBuilder {
  return new ProgramBuilder(name, options);
}
