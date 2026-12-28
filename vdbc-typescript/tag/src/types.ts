// The parameter type a slot declares (EParamType), from the interpolated value or an explicit wrapper.

import type { ParameterValue, ParamType } from "@vecdsl/driver";

/** A value with an explicit vecDSL parameter type: `vecdsl.int(3)`, `vecdsl.json(null)`, and so on. */
export class Typed {
  constructor(readonly type: ParamType, readonly value: ParameterValue) {
    Object.freeze(this);
  }
}

/** Why a value has no parameter type; null when it has one. */
export type TypeProblem = { readonly reason: string } | { readonly type: ParamType };

const isNumber = (v: unknown): v is number => typeof v === "number";
const isPlainObject = (v: unknown): v is Record<string, unknown> => {
  if (v === null || typeof v !== "object") return false;
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null;
};

/** SPEC 6.4 binding table, read from the TypeScript column the other way round. */
export function typeOf(value: unknown): TypeProblem {
  if (value instanceof Typed) return { type: value.type };
  switch (typeof value) {
    case "boolean": return { type: "bool" };
    case "string": return { type: "text" };
    case "bigint": return { type: "int" };
    case "number": return { type: "float" };
    case "undefined": return { reason: "undefined has no vecDSL type" };
    case "function": case "symbol": return { reason: `a ${typeof value} has no vecDSL type` };
    default: break;
  }
  if (value === null) return { reason: "null has no vecDSL type; write vecdsl.json(null)" };
  if (value instanceof Float32Array || value instanceof Float64Array) return { type: "vector" };
  if (Array.isArray(value)) {
    if (value.length === 0) return { reason: "an empty array has no vecDSL type; wrap it, for example vecdsl.vector([])" };
    if (value.every(isNumber)) return { type: "vector" };
    if (value.every((row) => (Array.isArray(row) && row.every(isNumber)) || row instanceof Float32Array)) {
      return { type: "multi_vector" };
    }
    if (value.every((item) => typeof item === "string")) return { type: "string_list" };
    if (value.every(isPlainObject)) return { type: "records" };
    return { reason: "an array of mixed items has no vecDSL type; wrap it, for example vecdsl.json([...])" };
  }
  if (isPlainObject(value)) {
    const keys = Object.keys(value).sort().join(",");
    if (keys === "indices,values" && Array.isArray(value.indices) && Array.isArray(value.values)) {
      return { type: "sparse_vector" };
    }
    return { type: "json" };
  }
  return { reason: `a ${Object.getPrototypeOf(value)?.constructor?.name ?? "object"} has no vecDSL type` };
}

/** The value bound for a slot: the wrapped value of a Typed, the value itself otherwise. */
export function valueOf(value: unknown): ParameterValue {
  return (value instanceof Typed ? value.value : value) as ParameterValue;
}
