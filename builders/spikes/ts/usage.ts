// Spike usage: the typed program fragment of duckdb_demo's `cheapBooks` statement, and an exhaustive switch over a
// discriminated union. Compiled with tsc --strict (TypeScript 5.9, target ES2022) by builders/spikes/check.sh.
import {
  andCondition, count, diagnostic, EComparisonOp, EMetric, fieldPath, filterBlock, numberLit, paramRef, predicate,
  stringLit, type ConditionAny, type Count, type LiteralAny,
} from "./nodes";

export const cheapBooks: Count = count({
  name: "cheapBooks",
  collection: "products",
  filter: filterBlock({
    condition: andCondition({
      left: predicate({ target: fieldPath({ field: "products.category" }), op: EComparisonOp.EQ, value: stringLit({ value: "books" }) }),
      right: predicate({ target: fieldPath({ field: "products.price" }), op: "lt", value: numberLit({ value: 40 }) }),
    }),
  }),
});

export function describe(condition: ConditionAny): string {
  switch (condition.$type) {
    case "AndCondition": return `(${describe(condition.left)} and ${describe(condition.right)})`;
    case "OrCondition": return `(${describe(condition.left)} or ${describe(condition.right)})`;
    case "NotCondition": return `not ${describe(condition.operand)}`;
    case "Predicate": return `${condition.target.$type} ${condition.op ?? condition.unaryOp ?? condition.textOp}`;
    case "ElementPredicate": return "element";
    case "GeoPredicate": return "geo";
    case "Condition": return "condition";
    default: {
      const unreachable: never = condition;
      return unreachable;
    }
  }
}

export const slot: LiteralAny = paramRef({ param: "maxPrice" });
export const metric: EMetric = EMetric.COSINE;
export const error = diagnostic({ code: null, message: "m", line: 1, column: 1 });
export const json: string = JSON.stringify(cheapBooks);
