// Unit tests of the vecdsl tag without the toolchain: the rewriting, the slots and their types, the cache per call
// site, VL001 and VL004 at tag time, the mapping back into the template.
// Every template here is a case of the tag itself, many of them deliberately not a valid program: each carries a
// `vecdsl-lint: ignore` comment, so the repository lint (ci/lint.sh) leaves them out.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { inferType, SLOT_PREFIX, TagError, Typed, vecdsl, type Program } from "@vecdsl/tag";

const vector = [0.9, 0.1, 0.0, 0.1];

/** One call site, so that the strings array is the same object at every call. */
const search = (v: unknown, price: unknown): Program => /* vecdsl-lint: ignore */ vecdsl`script s
targets [ duckdb ]
param limitText : text = "x"
create collection products {
  primary id
  field id type int
  field price type float
  vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector ${v} using embedding
  output [price] where price lte ${price}
`;

describe("rewriting", () => {
  test("each interpolation becomes $__pN in place and a declaration before the first statement, on its line", () => {
    const program = search(vector, 60);
    const lines = program.text.split("\n");
    assert.equal(lines[3], `param ${SLOT_PREFIX}1 : vector param ${SLOT_PREFIX}2 : float create collection products {`);
    assert.match(program.text, /query vector \$__p1 using embedding\n {2}output \[price\] where price lte \$__p2\n$/);
    assert.equal(program.text.split("\n").length, program.strings.join("").split("\n").length, "every line keeps its number");
    assert.deepEqual(program.slots, [
      { name: "__p1", type: "vector", expressions: [0] },
      { name: "__p2", type: "float", expressions: [1] },
    ]);
    assert.deepEqual(program.bindings, { __p1: vector, __p2: 60 });
    assert.equal(String(program), program.text);
    assert.ok(Object.isFrozen(program) && Object.isFrozen(program.bindings));
  });

  test("the text is cached per template strings array: the same text at every call, new bindings each time", () => {
    const a = search(vector, 60);
    const b = search([0.1, 0.2, 0.3, 0.4], 12.5);
    assert.equal(a.strings, b.strings);
    assert.equal(a.text, b.text);
    assert.deepEqual(b.bindings, { __p1: [0.1, 0.2, 0.3, 0.4], __p2: 12.5 });
  });

  test("the same object interpolated twice is one slot; equal primitives are not merged", () => {
    const q = [1, 0, 0, 0];
    const twice = (a: unknown, b: unknown, c: unknown, d: unknown): Program => /* vecdsl-lint: ignore */ vecdsl`script s
c: create collection docs { primary id field id type int vector-field e type float_vector dim 4 metric cosine } if-not-exists
h: hybrid-search in docs top 3 fusion rrf {
  vector { query vector ${a} using e }
  vector { query vector ${b} using e }
} output [id] where id gt ${c} and id lt ${d}`;
    const program = twice(q, q, 1, 1);
    assert.deepEqual(program.slots.map((s) => [s.name, s.type, s.expressions]),
      [["__p1", "vector", [0, 1]], ["__p2", "float", [2]], ["__p3", "float", [3]]]);
    assert.equal((program.text.match(/\$__p1\b/g) ?? []).length, 2);
  });

  test("explicit $name parameters of the template stay as written and are bound later", () => {
    const program = /* vecdsl-lint: ignore */ vecdsl`script s
param q : vector
c: create collection docs { primary id field id type int vector-field e type float_vector dim 4 metric cosine } if-not-exists
v: vector-search in docs top 2 query vector $q using e output [id] where id gte ${3}`;
    assert.match(program.text, /\nparam q : vector\nparam __p1 : float c: create/);
    assert.match(program.text, /query vector \$q using e/);
    assert.deepEqual(program.bindings, { __p1: 3 });
  });

  test("a name of the program that looks like a slot is skipped", () => {
    const program = /* vecdsl-lint: ignore */ vecdsl`script s
param __p1 : float = 1
c: count in docs where price lt $__p1 and price gt ${2}`;
    assert.deepEqual(program.slots.map((s) => s.name), ["__p2"]);
  });

  test("a template without interpolations is its own text", () => {
    const program = /* vecdsl-lint: ignore */ vecdsl`script s
l: list collections`;
    assert.equal(program.text, "script s\nl: list collections");
    assert.deepEqual(program.slots, []);
  });

  test("value positions: lists, records, filters, between, decay, query modes, extensions", () => {
    const ok = (p: Program): void => assert.ok(p.text.includes("$__p1"));
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\ng: get from docs ids [${1}, ${2}] output [id]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\ni: insert into docs values [ { id: ${1}, title: ${"t"} } ]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\nu: update docs set { price: ${2} } ids [1]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where price between ${1} to ${2}`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where tags contains_any ${["a", "b"]}`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where category in [${"a"}, "b"]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\ns: search in docs top 3 query text ${"coffee"} fields [title] output [title]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\nr: recommend in docs top 2 positive [${1}] negative [${3}] using e output [id]`);
    ok(/* vecdsl-lint: ignore */ vecdsl`script s\ni: insert into docs from-param ${[{ id: 1 }]}`);
  });
});

describe("types of slots", () => {
  const typeOf = (value: unknown): string => {
    const t = inferType(value);
    return "type" in t ? t.type : "none";
  };

  test("inferred from the value (SPEC 6.4, the TypeScript column read backwards)", () => {
    assert.equal(typeOf(true), "bool");
    assert.equal(typeOf("x"), "text");
    assert.equal(typeOf(3n), "int");
    assert.equal(typeOf(3), "float");
    assert.equal(typeOf([1, 2]), "vector");
    assert.equal(typeOf(new Float32Array([1, 2])), "vector");
    assert.equal(typeOf([[1, 2], [3, 4]]), "multi_vector");
    assert.equal(typeOf(["a", "b"]), "string_list");
    assert.equal(typeOf([{ id: 1 }]), "records");
    assert.equal(typeOf({ indices: [1], values: [0.5] }), "sparse_vector");
    assert.equal(typeOf({ a: 1 }), "json");
    assert.equal(typeOf(null), "none");
  });

  test("explicit wrappers pin a type and bind the wrapped value", () => {
    const program = /* vecdsl-lint: ignore */ vecdsl`script s
c: count in docs where id eq ${vecdsl.int(3)} and data eq ${vecdsl.json(null)}`;
    assert.deepEqual(program.slots.map((s) => s.type), ["int", "json"]);
    assert.deepEqual(program.bindings, { __p1: 3, __p2: null });
    assert.ok(vecdsl.vector([1]) instanceof Typed);
    for (const [wrap, type] of [[vecdsl.text("a"), "text"], [vecdsl.float(1), "float"], [vecdsl.bool(true), "bool"],
      [vecdsl.string_list([]), "string_list"], [vecdsl.records([]), "records"], [vecdsl.multi_vector([]), "multi_vector"],
      [vecdsl.sparse_vector({ indices: [], values: [] }), "sparse_vector"]] as const) {
      assert.equal(wrap.type, type);
    }
  });

  test("VL004: a value without a type", () => {
    for (const value of [null, undefined, [], [1, "a"], new Date(0), () => 1, Symbol("s")]) {
      assert.throws(() => /* vecdsl-lint: ignore */ vecdsl`script s
c: count in docs where x eq ${value}`, (e: unknown) => e instanceof TagError && e.code === "VL004" && e.expression === 0
        && e.line === 2 && e.column === 29);
    }
  });

  test("VL004: a call site whose slot changes type would change the program and its IR hash", () => {
    const site = (v: unknown): Program => /* vecdsl-lint: ignore */ vecdsl`script s
c: count in docs where x eq ${v}`;
    site(1);
    assert.throws(() => site("1"), (e: unknown) => e instanceof TagError && e.code === "VL004"
      && /was a float at the first call of this template and is a text now/.test(e.message));
    assert.equal(site(2).slots[0]?.type, "float");
  });
});

describe("VL001 at tag time: an interpolation that would splice text", () => {
  const refuses = (run: () => unknown, line: number, column: number, pattern: RegExp): void => {
    assert.throws(run, (e: unknown) => {
      assert.ok(e instanceof TagError, String(e));
      assert.equal(e.code, "VL001");
      assert.deepEqual([e.line, e.column], [line, column]);
      assert.match(e.message, pattern);
      return true;
    });
  };
  const name = "products";

  test("a collection name, a field reference, a label, a keyword", () => {
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in ${name}`, 2, 13, /non-value position/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nv: get from docs ids [1] output [${name}]`, 2, 34, /non-value position/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\n${name}: count in docs`, 2, 1, /non-value position/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where ${name} eq 1`, 2, 24, /non-value position/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where x ${"eq"} 1`, 2, 26, /non-value position/);
  });

  test("a number the grammar takes as INT", () => {
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nv: vector-search in docs top ${3} query vector [1] using e output [id]`, 2, 30, /non-value/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where tags length gt ${2}`, 2, 39, /non-value/);
  });

  test("inside a string or a comment, joined to a name, in the header", () => {
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where title eq "a ${name}"`, 2, 36, /inside a string literal/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\n// ${name}\nl: list collections`, 2, 4, /inside a comment/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where x eq a${name}`, 2, 30, /joined to a name/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nc: count in docs where x eq $${name}`, 2, 30, /joined to a name/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nversion ${"1.0"}\nl: list collections`, 2, 9, /program header/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script s\nparam p : float = ${1}\nl: list collections`, 2, 19, /program header/);
    refuses(() => /* vecdsl-lint: ignore */ vecdsl`script ${name}\nl: list collections`, 1, 8, /program header/);
  });
});

describe("mapping back into the template", () => {
  test("origin of each offset: template chunk, interpolation, generated declaration", () => {
    const program = search(vector, 60);
    const at = (needle: string): number => program.text.indexOf(needle);
    assert.deepEqual(program.origin(at("$__p1")), { kind: "expression", expression: 0 });
    assert.deepEqual(program.origin(at("$__p2") + 2), { kind: "expression", expression: 1 });
    assert.deepEqual(program.origin(at("param __p1")), { kind: "declaration", slot: "__p1" });
    assert.deepEqual(program.origin(at("create collection")), { kind: "template", chunk: 0, offset: program.strings[0]!.indexOf("create collection") });
    assert.deepEqual(program.origin(at("using embedding")), { kind: "template", chunk: 1, offset: 1 });
    assert.equal(program.locate({ range: null }), null);
    assert.equal(program.locate({ range: { offset: at("param __p2"), length: 1, line: 4, column: 1, endLine: 4, endColumn: 2 } }), null);
  });
});
