// The four typing cases of builders/tests/typing, in TypeScript: each line must be a compile error, or tsc fails
// with "Unused '@ts-expect-error' directive".
import { count, EMetric, predicate, fieldPath, type ConditionAny } from "./nodes";

// wrong enumeration literal
// @ts-expect-error
export const metric: EMetric = "cosin";
// missing required field (Count.collection)
// @ts-expect-error
export const noCollection = count({ name: "c" });
// a node that the union does not admit
// @ts-expect-error
export const notACondition: ConditionAny = fieldPath({ field: "products.price" });
// a string where a literal (vector) is expected
export const input = predicate({ target: fieldPath({ field: "p.v" }),
  // @ts-expect-error
  value: "0.9, 0.1" });
