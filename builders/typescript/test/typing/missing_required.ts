// Typing case 2 of 4: members that every grammar derivation of the class assigns, left out.
import { drop, outputSpec, queryInput, vector, vectorSearch } from "@vecdsl/builder";

export const dropOld = drop({ name: "dropOld" }); // E: Property 'target' is missing
export const search = vectorSearch({ collection: "products", input: queryInput({ kind: "vector", value: vector(0.1) }), output: outputSpec() }); // E: Property 'topK' is missing
