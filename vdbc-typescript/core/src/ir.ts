// Views of an IR document (vecdsl-ir 1.x) that the core reads: kinds, parameters, slots, collections, spans. A port of
// vdbc-python/core/src/vecdsl/_ir.py.
import type { JsonValue, ResultKind } from "./api.js";

export type Node = { [key: string]: JsonValue };

export const KINDS: Record<Exclude<ResultKind, "SKIPPED">, readonly string[]> = {
  ROWS: ["VectorSearch", "KeywordSearch", "HybridSearch", "RecommendSearch", "GetById", "Scroll", "Sample",
    "GenerativeSearch"],
  COUNT: ["Insert", "Upsert", "Update", "Delete", "BulkImport"],
  VALUE: ["Count", "Describe", "DistanceMatrix", "ListObjects", "AwaitIndex"],
  DONE: ["Create", "Alter", "Drop", "Load", "Release", "Flush", "Compact", "Snapshot", "Restore", "DropSnapshot", "Clone",
    "RebuildIndex", "SwapAlias", "RefreshExternal", "Truncate", "EmbeddingMigration"],
  BATCH: ["BatchQuery", "Transaction"],
};
const KIND_OF = new Map<string, ResultKind>();
for (const [kind, classes] of Object.entries(KINDS)) for (const cls of classes) KIND_OF.set(cls, kind as ResultKind);
export const SECRET_ATTRIBUTES = ["apiKey", "password", "token"] as const;

export function isObject(value: unknown): value is Node {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isConnection(method: Node): boolean {
  const definition = method.definition;
  return method.$type === "Create" && isObject(definition) && definition.$type === "Connection";
}

/** The result kind of a statement: SKIPPED for a connection statement, else the table of SPEC 6.5. */
export function kind(method: Node): ResultKind {
  if (isConnection(method)) return "SKIPPED";
  return KIND_OF.get(String(method.$type)) ?? "DONE";
}

/** The JSON value of an IR literal node. */
export function literal(value: JsonValue | undefined): JsonValue {
  if (value === undefined) return null;
  if (!isObject(value)) return value;
  const node = value.$type;
  if (node === "StringLit" || node === "NumberLit" || node === "BoolLit") return value.value ?? null;
  if (node === "NullLit") return null;
  if (node === "ListLit") return (Array.isArray(value.items) ? value.items : []).map((item) => literal(item));
  const out: Node = {};
  for (const [key, item] of Object.entries(value)) if (key !== "$type" && key !== "$norm") out[key] = literal(item);
  return out;
}

function escape(key: string): string {
  return key.replace(/~/g, "~0").replace(/\//g, "~1");
}

/** Every object of a subtree with its JSON pointer, in document order ($norm members excluded). */
export function* walk(node: JsonValue | undefined, path = ""): Generator<[string, Node]> {
  if (isObject(node)) {
    yield [path, node];
    for (const [key, value] of Object.entries(node)) {
      if (key !== "$norm") yield* walk(value, `${path}/${escape(key)}`);
    }
  } else if (Array.isArray(node)) {
    for (let index = 0; index < node.length; index++) yield* walk(node[index], `${path}/${index}`);
  }
}

/** The names of the parameters (or environment variables) a statement reads, in document order, each once. */
export function slots(method: Node, kindOfSlot = "param"): string[] {
  const found: string[] = [];
  for (const [, node] of walk(method)) {
    const norm = node.$norm;
    if (isObject(norm)) {
      const slot = norm.slot;
      if (isObject(slot) && slot.kind === kindOfSlot && !found.includes(String(slot.name))) found.push(String(slot.name));
    }
  }
  return found;
}

function methods(program: Node): JsonValue[] {
  return Array.isArray(program.methods) ? program.methods : [];
}

/** The collection definitions of the program by name (`create collection` statements, nested ones included). */
export function collections(program: Node): Map<string, Node> {
  const found = new Map<string, Node>();
  for (const [, node] of walk(methods(program))) {
    if (node.$type === "VectorCollection" && typeof node.name === "string" && !found.has(node.name)) {
      found.set(node.name, node);
    }
  }
  return found;
}

/** The declared dimension of every vector field, by qualified name `collection.field`. */
export function vectorDimensions(program: Node): Map<string, number> {
  const dims = new Map<string, number>();
  for (const [name, collection] of collections(program)) {
    for (const field of Array.isArray(collection.fields) ? collection.fields : []) {
      if (isObject(field) && field.$type === "VectorField" && Number.isInteger(field.dimension)) {
        dims.set(`${name}.${String(field.name)}`, field.dimension as number);
      }
    }
  }
  return dims;
}

export type VectorUse = readonly [statement: number, parameter: string, field: string, dimension: number];

/** (statement index, parameter, vector field, dimension) for every parameter a statement uses as the query vector of a
 * field with a declared dimension. */
export function queryVectorUses(program: Node): VectorUse[] {
  const dims = vectorDimensions(program);
  const uses: VectorUse[] = [];
  methods(program).forEach((method, index) => queryUses(method, null, index, dims, uses));
  return uses;
}

function queryUses(node: JsonValue, field: string | null, index: number, dims: Map<string, number>,
  uses: VectorUse[]): void {
  if (isObject(node)) {
    const own = node.vectorField;
    const norm = node.$norm;
    if (typeof own === "string") field = own;
    else if (isObject(norm) && typeof norm.field === "string") field = norm.field;
    if (node.$type === "QueryInput" && node.kind === "vector") {
      const value = node.value;
      if (isObject(value) && value.$type === "ParamRef" && field !== null && dims.has(field)) {
        const entry: VectorUse = [index, String(value.param), field, dims.get(field) as number];
        if (!uses.some((u) => u[0] === entry[0] && u[1] === entry[1] && u[2] === entry[2] && u[3] === entry[3])) {
          uses.push(entry);
        }
      }
    }
    for (const [key, value] of Object.entries(node)) if (key !== "$norm") queryUses(value, field, index, dims, uses);
  } else if (Array.isArray(node)) {
    for (const value of node) queryUses(value, field, index, dims, uses);
  }
}

/** The comparisons whose value is checked for null in the pre-flight check. */
export const NULL_COMPARED: readonly string[] = ["eq", "neq", "in", "not_in"];

/** Parameter of type records to the fields of the collections it is written into whose values are binary32: the `float` fields, and the `array` fields of element type `float`, of every collection that an
 * insert, upsert or update with `from-param` writes it into. Only collections defined in the program are known; a
 * collection defined elsewhere keeps the values as bound (its engine stores them in its own type). */
export function binary32Fields(program: Node): Map<string, string[]> {
  return writtenFields(program, (collection) => (Array.isArray(collection.fields) ? collection.fields : [])
    .filter((field): field is Node => isObject(field) && field.$type === "PayloadField"
      && (field.type === "float" || (field.type === "array" && field.elementType === "float"))).map((field) => String(field.name)));
}

/** Parameter of type records to the fields, chosen by select, of every collection that an insert, upsert or update with
 * `from-param` writes it into. */
export function writtenFields(program: Node, select: (collection: Node) => string[]): Map<string, string[]> {
  const defined = collections(program);
  const found = new Map<string, string[]>();
  for (const [, node] of walk(methods(program))) {
    const source = node.source;
    if (!isObject(source) || source.$type !== "ParamSource") continue;
    const param = source.param;
    const collection = defined.get(String(node.collection));
    if (!isObject(param) || collection === undefined) continue;
    const name = String(param.param);
    const names = found.get(name) ?? [];
    found.set(name, names);
    for (const field of select(collection)) if (!names.includes(field)) names.push(field);
  }
  return found;
}

/** Statement index to the parameters that a comparison eq, neq, in or not_in takes as its value, alone or as an item of a
 * list: a null bound to one of them is the comparison with null that the validator refuses at check
 * (wf.cmp.nullLiteral), so the pre-flight check refuses it the same way. */
export function nullCompared(program: Node): Map<number, string[]> {
  const found = new Map<number, string[]>();
  methods(program).forEach((method, index) => {
    const names: string[] = [];
    for (const [, node] of walk(method)) {
      if (node.$type === "Predicate" && NULL_COMPARED.includes(String(node.op))) {
        for (const [, value] of walk(node.value ?? null)) {
          if (value.$type === "ParamRef" && !names.includes(String(value.param))) names.push(String(value.param));
        }
      }
    }
    if (names.length > 0) found.set(index, names);
  });
  return found;
}

/** (statement index, JSON pointer, attribute, connection name) for every string literal written in a secret-bearing
 * attribute of a connection. */
export function secretLiterals(program: Node): [number, string, string, string][] {
  const found: [number, string, string, string][] = [];
  methods(program).forEach((method, index) => {
    for (const [path, node] of walk(method, `/methods/${index}`)) {
      if (node.$type !== "Connection") continue;
      for (const attribute of SECRET_ATTRIBUTES) {
        const value = node[attribute];
        if (isObject(value) && value.$type === "StringLit") {
          found.push([index, `${path}/${attribute}`, attribute, String(node.name)]);
        }
      }
    }
  });
  return found;
}

/** The JSON pointer of the first object of class `cls` inside a statement. */
export function firstPointer(method: Node, base: string, cls: string): string | null {
  for (const [path, node] of walk(method, base)) if (node.$type === cls) return path;
  return null;
}

/** The UTF-16 offset of a 1-based line and column (the column counts UTF-16 code units, as the toolchain's). JavaScript
 * strings are UTF-16, so string indices are the offsets. */
export function offsetOf(text: string, line: number, column: number): number {
  let offset = 0;
  let current = 1;
  while (current < line && offset < text.length) {
    const end = text.indexOf("\n", offset);
    if (end < 0) break;
    offset = end + 1;
    current++;
  }
  return offset + Math.max(0, column - 1);
}
