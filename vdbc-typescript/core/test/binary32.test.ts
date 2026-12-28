// A float parameter, and the values of the float fields of a records parameter
// written into a collection the program defines, are bound as the nearest binary32 value (Math.fround), on the shared
// vectors of org.ftn.vecDSL/.../generator/common/shapes/numbers.json (exact rational arithmetic), which the Python and Java cores test as well.
// Fails without it, whose binder kept the binary64 value.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type * as vdbc from "@vecdsl/driver";
import { binary32Value, ir } from "@vecdsl/driver/internal";
import { ROOT } from "./paths.js";

const VECTORS = (JSON.parse(readFileSync(join(ROOT, "org.ftn.vecDSL", "src", "org", "ftn", "vecDSL", "generator", "common", "shapes", "numbers.json"), "utf8")) as {
  binary32: [number, number | null][];
}).binary32;
const parameter = (type: string): vdbc.ParameterInfo => ({ name: "p", type, hasDefault: false, default: null }) as unknown as vdbc.ParameterInfo;

test("float parameters are binary32 on the shared vectors", () => {
  for (const [value, expected] of VECTORS) {
    if (expected === null) {
      assert.throws(() => binary32Value(parameter("float"), value, [], "p"), (error: { code?: string }) => error.code === "VB002");
    } else {
      assert.equal(binary32Value(parameter("float"), value, [], "p"), expected, String(value));
    }
  }
});

test("an exact integer stays as bound and other types are untouched", () => {
  assert.equal(binary32Value(parameter("float"), 60, [], "p"), 60);
  assert.equal(binary32Value(parameter("float"), 16777217, [], "p"), 16777216);
  assert.deepEqual(binary32Value(parameter("vector"), [0.1], [], "p"), [0.1]);
  assert.equal(binary32Value(parameter("json"), 0.1, [], "p"), 0.1);
});

test("records round only the binary32 fields of the collection they are written into", () => {
  const program = {
    methods: [
      { $type: "Create", definition: { $type: "VectorCollection", name: "k", fields: [
        { $type: "PayloadField", name: "id", type: "bigint" }, { $type: "PayloadField", name: "f0", type: "float" },
        { $type: "PayloadField", name: "d0", type: "double" },
        { $type: "PayloadField", name: "a0", type: "array", elementType: "float" },
        { $type: "VectorField", name: "v0", type: "float_vector", dimension: 2 }] } },
      { $type: "Insert", collection: "k", source: { $type: "ParamSource", param: { $type: "ParamRef", param: "r0" } } },
      { $type: "Upsert", collection: "elsewhere", source: { $type: "ParamSource", param: { $type: "ParamRef", param: "r1" } } },
    ],
  };
  const fields = ir.binary32Fields(program as never);
  assert.deepEqual(fields.get("r0"), ["f0", "a0"]);
  assert.equal(fields.get("r1"), undefined);
  const records = [{ id: 26, f0: -35.781, d0: -35.781, a0: [0.1, null], v0: [0.1, 0.2] }, { id: 27, f0: null }];
  const bound = binary32Value(parameter("records"), records as never, fields.get("r0") ?? [], "r0");
  assert.deepEqual(bound, [{ id: 26, f0: -35.78099822998047, d0: -35.781, a0: [0.10000000149011612, null], v0: [0.1, 0.2] },
    { id: 27, f0: null }]);
  assert.equal(records[0]?.f0, -35.781);
});
