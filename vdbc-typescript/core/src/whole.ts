// Whole numbers beyond 2^53 - 1 (Number.MAX_SAFE_INTEGER). A JavaScript number does not hold each of them, so a program that
// binds or reads one could write or show a neighbouring value. This module refuses them where they would be rounded.
import * as ir from "./ir.js";

/** What a driver's SDK carries exactly as BigInt: nothing, the values of integer fields, or also those inside JSON. */
export type WideIntegers = "none" | "fields" | "all";

const INTEGRAL = ["int", "bigint", "int8"];
const BEYOND = "keep numbers beyond 9007199254740991 in a varchar field";

/** Whether a number may stand for a neighbouring whole number. */
export function rounded(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && !Number.isSafeInteger(value);
}

function isObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null) return false;
  const prototype = Object.getPrototypeOf(value) as unknown;
  return prototype === Object.prototype || prototype === null;
}

/** A bound value whose BigInts are numbers where a number holds them. A larger BigInt stays when the driver takes it (wide);
 * reject is called for any other one. */
function converted(value: unknown, wide: boolean, reject: (why: string) => never): unknown {
  if (typeof value === "bigint") {
    if (Number.isSafeInteger(Number(value))) return Number(value);
    return wide ? value : reject(`${value}, which the JavaScript SDK of this target would round; ${BEYOND}`);
  }
  if (Array.isArray(value)) return value.map((item) => converted(item, wide, reject));
  if (!isObject(value)) return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, converted(item, wide, reject)]));
}

/** Whether a value holds a BigInt at any depth. */
function holdsBigInt(value: unknown): boolean {
  return typeof value === "bigint" || (Array.isArray(value) ? value.some(holdsBigInt) : isObject(value) && Object.values(value).some(holdsBigInt));
}

/** The value of an `int`, `records` or `json` parameter as the program receives it. fields: the integer fields of the
 * collections a `records` parameter is written into. */
export function wholeValue(type: string, value: unknown, fields: readonly string[], wide: WideIntegers, reject: (why: string) => never): unknown {
  const checked = (number: unknown): void => {
    if (rounded(number)) {
      reject(`${number}, a number that JavaScript has rounded already; `
        + (wide === "none" ? BEYOND : "bind it as a BigInt"));
    }
  };
  if (type === "int") checked(value);
  if (type === "records" && fields.length > 0) {
    for (const record of value as readonly Record<string, unknown>[]) {
      for (const field of fields) {
        const item = record[field];
        if (Array.isArray(item)) item.forEach(checked);
        else checked(item);
      }
    }
  }
  if (!["int", "records", "json"].includes(type) || !holdsBigInt(value)) return value;
  return converted(value, type === "json" ? wide === "all" : wide !== "none", reject);
}

/** The integer fields of a collection and its arrays of integers. */
export function integerFields(collection: ir.Node): string[] {
  const names: string[] = [];
  for (const field of Array.isArray(collection.fields) ? collection.fields : []) {
    if (!ir.isObject(field) || field.$type !== "PayloadField") continue;
    if (INTEGRAL.includes(String(field.type === "array" ? field.elementType : field.type))) names.push(String(field.name));
  }
  return names;
}

/** The parts of a ROWS result that hold values of fields. */
export interface ReadRows {
  readonly hits: readonly { readonly key: unknown; readonly fields: Readonly<Record<string, unknown>> }[];
  readonly groups: readonly { readonly value: unknown }[] | null;
  readonly aggregations: Readonly<Record<string, unknown>> | null;
}

/** Refuses a result in which a number may have rounded the key or the value of an integer field: of a record, a group, or an
 * aggregation that returns values of the field (min, max, terms). */
export function checkRead(method: ir.Node, keyField: string, fields: ReadonlySet<string>, rows: ReadRows, reject: (message: string) => never): void {
  const check = (value: unknown, field: string): void => {
    if (Array.isArray(value)) value.forEach((item) => check(item, field));
    else if (rounded(value)) {
      reject(`${field} holds a whole number beyond 9007199254740991, which the JavaScript SDK of this target reads as ${value} and may have rounded; `
        + `leave the field out of the output, read it in Python or Java, or ${BEYOND}`);
    }
  };
  for (const hit of rows.hits) {
    if (fields.has(keyField)) check(hit.key, keyField);
    for (const field of fields) check(hit.fields[field], field);
  }
  const grouped = topField(method.groupBy);
  if (rows.groups !== null && grouped !== null && fields.has(grouped)) rows.groups.forEach((group) => check(group.value, grouped));
  for (const clause of Array.isArray(method.aggregations) ? method.aggregations : []) {
    if (!ir.isObject(clause)) continue;
    const field = topField(clause.field);
    if (field === null || !fields.has(field) || !["min", "max", "terms", "facet"].includes(String(clause.kind))) continue;
    const found = rows.aggregations?.[clause.alias ? String(clause.alias) : `${String(clause.kind)}_${field}`];
    check(Array.isArray(found) ? found.map((bucket) => (isObject(bucket) ? bucket.key : bucket)) : found, field);
  }
}

/** The name of a field that a path names without a step into it, or null. */
function topField(path: unknown): string | null {
  if (!ir.isObject(path) || typeof path.field !== "string" || path.rawPath || (Array.isArray(path.subFields) && path.subFields.length > 0)) return null;
  return path.field.slice(path.field.lastIndexOf(".") + 1);
}
