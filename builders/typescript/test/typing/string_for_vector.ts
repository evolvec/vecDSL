// Typing case 4 of 4: a string where a vector literal is expected, and a number where a reference is expected.
import { count, queryInput, vector } from "@vecdsl/builder";

export const query = queryInput({ kind: "vector", value: "0.9, 0.1, 0.0" }); // E: Type 'string' is not assignable to type 'LiteralAny'
export const dense = vector("0.9", "0.1"); // E: Argument of type 'string' is not assignable to parameter of type 'number'
export const counted = count({ collection: 42 }); // E: Type 'number' is not assignable to type 'string'
