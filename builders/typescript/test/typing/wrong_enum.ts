// Typing case 1 of 4: a metric that EMetric does not have, and a vendor id that VendorId does not have.
import { script, vectorField } from "@vecdsl/builder";

export const field = vectorField({ name: "embedding", type: "float_vector", metric: "cosin" }); // E: Type '"cosin"' is not assignable to type 'EMetric
export const p = script({ name: "p", targets: ["duckdbb"] }); // E: Type '"duckdbb"' is not assignable to type 'VendorId
