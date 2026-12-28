// Typing case 3 of 4: a node that the union of the member does not admit.
import { count, create, insert, payloadField, queryInput, script, vector, vectorSearch } from "@vecdsl/builder";

export const made = create({ definition: insert({ collection: "products", source: null }) }); // E: Type 'Insert' is not assignable to type 'ConceptAny
export const search = vectorSearch({ collection: "products", topK: 3, input: queryInput({ kind: "vector", value: vector(0.1) }), output: payloadField({ name: "x", type: "int" }) }); // E: Type 'PayloadField' is missing the following properties from type 'OutputSpec'
export const p = script({ name: "p", methods: [count({ collection: "products" }), payloadField({ name: "x", type: "int" })] }); // E: Type 'PayloadField' is not assignable to type 'MethodAny'
