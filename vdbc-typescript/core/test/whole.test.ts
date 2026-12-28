// Whole numbers beyond 2^53 - 1: a JavaScript number does not hold each of them. A bound value that JavaScript has rounded
// already, and a BigInt that the SDK of the target would round, are refused with a way out; so is a result value that may be a
// neighbour of the stored one.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { checkRead, integerFields, typeOk, wholeValue, type WideIntegers } from "@vecdsl/driver/internal";

const WIDE = 9007199254740993n;
const reject = (why: string): never => {
  throw new Error(why);
};
const bound = (type: string, value: unknown, wide: WideIntegers, fields: readonly string[] = []): unknown => wholeValue(type, value, fields, wide, reject);

describe("a bound whole number", () => {
  test("a BigInt that a number holds is that number, for every type and target", () => {
    for (const wide of ["none", "fields", "all"] as const) {
      assert.equal(bound("int", 5n, wide), 5);
      assert.equal(bound("int", -9007199254740991n, wide), -9007199254740991);
      assert.deepEqual(bound("records", [{ id: 1n, tags: [2n, 3], v: new Float32Array([1, 2]) }], wide, ["id"]),
        [{ id: 1, tags: [2, 3], v: new Float32Array([1, 2]) }]);
      assert.deepEqual(bound("json", { a: [1n, { b: 2n }], c: "x", d: null }, wide), { a: [1, { b: 2 }], c: "x", d: null });
    }
  });

  test("a larger BigInt stays where the SDK carries it and is refused elsewhere, naming a varchar field", () => {
    assert.equal(bound("int", WIDE, "fields"), WIDE);
    assert.deepEqual(bound("records", [{ id: WIDE }], "all", ["id"]), [{ id: WIDE }]);
    assert.deepEqual(bound("json", { n: WIDE }, "all"), { n: WIDE });
    assert.throws(() => bound("int", WIDE, "none"), /9007199254740993, which the JavaScript SDK .* would round; .* varchar field/);
    assert.throws(() => bound("records", [{ id: WIDE }], "none", ["id"]), /varchar field/);
    assert.throws(() => bound("json", { n: WIDE }, "fields"), /varchar field/);
  });

  test("a number that JavaScript has rounded already is refused in an int parameter and in an integer field", () => {
    assert.throws(() => bound("int", 9007199254740992, "all"), /rounded already; bind it as a BigInt/);
    assert.throws(() => bound("int", 2 ** 60, "none"), /rounded already; keep numbers beyond 9007199254740991 in a varchar field/);
    assert.throws(() => bound("records", [{ id: 1 }, { id: 2 ** 60 }], "fields", ["id"]), /bind it as a BigInt/);
    assert.throws(() => bound("records", [{ id: 1, tags: [1, 2 ** 60] }], "none", ["id", "tags"]), /varchar/);
  });

  test("a large value of a double field, of JSON and of a float parameter is untouched", () => {
    const records = [{ id: 1, price: 1e300 }];
    assert.equal(bound("records", records, "none", ["id"]), records);
    assert.equal(bound("float", 1e300, "none"), 1e300);
    const document = { mass: 5.9722e24 };
    assert.equal(bound("json", document, "none"), document);
  });

  test("a json parameter takes a BigInt at any depth and still refuses what JSON has no value for", () => {
    assert.equal(typeOk("json", { a: [1n] }), true);
    assert.equal(typeOk("json", { a: undefined }), false);
    assert.equal(typeOk("json", { a: Number.NaN }), false);
  });
});

describe("a read whole number", () => {
  const collection = { $type: "VectorCollection", name: "k", fields: [
    { $type: "PayloadField", name: "id", type: "bigint" }, { $type: "PayloadField", name: "n", type: "int" },
    { $type: "PayloadField", name: "ranks", type: "array", elementType: "bigint" }, { $type: "PayloadField", name: "d", type: "double" },
    { $type: "VectorField", name: "v", type: "float_vector", dimension: 2 }] };
  const fields = new Set(integerFields(collection as never));
  const path = (field: string): Record<string, unknown> => ({ $type: "FieldPath", field, subFields: [], rawPath: null });
  const read = (rows: object, method: object = {}): void => checkRead(method as never, "id", fields,
    { hits: [], groups: null, aggregations: null, ...rows }, reject);

  test("the integer fields are the whole-number fields and the arrays of them", () => {
    assert.deepEqual([...fields], ["id", "n", "ranks"]);
  });

  test("a key, a field, an item of an array and a group beyond the exact range are refused; the message names the field", () => {
    assert.throws(() => read({ hits: [{ key: 2 ** 60, fields: {} }] }), /^Error: id holds a whole number beyond 9007199254740991/);
    assert.throws(() => read({ hits: [{ key: 1, fields: { n: -(2 ** 60) } }] }), /^Error: n holds .* read it in Python or Java/);
    assert.throws(() => read({ hits: [{ key: 1, fields: { ranks: [1, 2 ** 60] } }] }), /^Error: ranks holds/);
    assert.throws(() => read({ groups: [{ value: 2 ** 60 }] }, { groupBy: path("k.n") }), /^Error: n holds/);
  });

  test("min, max and the terms of an integer field are checked, a sum is not", () => {
    const clause = (kind: string, alias: string | null): object => ({ aggregations: [{ $type: "AggregationClause", kind, alias, field: path("n") }] });
    assert.throws(() => read({ aggregations: { max_n: 2 ** 60 } }, clause("max", null)), /^Error: n holds/);
    assert.throws(() => read({ aggregations: { a: [{ key: 2 ** 60, count: 1 }] } }, clause("terms", "a")), /^Error: n holds/);
    read({ aggregations: { sum_n: 2 ** 60 } }, clause("sum", null));
  });

  test("exact numbers, BigInt, text and double fields pass", () => {
    read({ hits: [{ key: "x", fields: { n: 9007199254740991, d: 2 ** 60 } }, { key: 1, fields: { n: WIDE, ranks: null } }],
      groups: [{ value: "a" }], aggregations: { m: 2 ** 60 } }, { groupBy: path("d") });
  });
});
