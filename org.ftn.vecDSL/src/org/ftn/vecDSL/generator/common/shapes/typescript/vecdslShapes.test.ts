/** The cases of ../fixture.json against vecdslShapes. Run: tsc -p . && node --test dist/vecdslShapes.test.js */
import { test } from "node:test";
import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Json, shape, UnsupportedShape, windowSize } from "./vecdslShapes";

type Obj = { [key: string]: Json };

interface Case {
  name: string;
  spec: Obj;
  candidates: Json[];
  expected?: Json;
  error?: { kind: string; message: string };
}

const fixture = JSON.parse(readFileSync(join(__dirname, "..", "..", "fixture.json"), "utf-8")) as {
  cases: Case[];
  windows: Array<{ name: string; spec: Obj; expected: number | null }>;
};

function decode(item: Json): Json {
  if (Array.isArray(item)) return item.map(decode);
  if (typeof item === "object" && item !== null) {
    const keys = Object.keys(item);
    if (keys.length === 1 && keys[0] === "$number") return Number(item.$number);
    const result: Obj = {};
    for (const key of keys) result[key] = decode(item[key]);
    return result;
  }
  return item;
}

for (const entry of fixture.cases) {
  test(entry.name, () => {
    const candidates = decode(entry.candidates) as Json[];
    const spec = decode(entry.spec) as Obj;
    if (entry.error !== undefined) {
      const kind = entry.error.kind;
      const message = entry.error.message;
      assert.throws(() => shape(candidates, spec), (error: unknown) => {
        assert.ok(error instanceof Error);
        assert.equal(error instanceof UnsupportedShape, kind === "unsupported");
        assert.equal(error.message, message);
        return true;
      });
    } else {
      assert.equal(JSON.stringify(shape(candidates, spec)), JSON.stringify(entry.expected));
    }
  });
}

for (const entry of fixture.windows) {
  test(`window ${entry.name}`, () => {
    assert.equal(windowSize(entry.spec), entry.expected);
  });
}

test("the input is not changed", () => {
  const entry = fixture.cases.find((c) => c.name === "pgvector boosted") as Case;
  const candidates = decode(entry.candidates) as Json[];
  const before = JSON.stringify(candidates);
  shape(candidates, decode(entry.spec) as Obj);
  assert.equal(JSON.stringify(candidates), before);
});

// The two TypeScript implementations of the one rounding of a result value, this module's
// rounded and the runtimes' roundHalfEven (one text in all fourteen runtimes, pinned by an architecture test of
// org.ftn.vecDSL.tests), on the shared vectors of ../numbers.json (exact rational arithmetic), as the Python and Java suites.
test("rounding: the shared vectors", () => {
  const numbers = JSON.parse(readFileSync(join(__dirname, "..", "..", "numbers.json"), "utf-8")) as { round6: [number, number][] };
  assert.ok(numbers.round6.length >= 1000);
  const extract = (file: string, name: string): ((x: number) => number) => {
    const text = readFileSync(file, "utf-8");
    const start = text.indexOf(`function ${name}(`);
    let depth = 0;
    let end = text.indexOf("{", start);
    for (; end < text.length; end++) {
      if (text[end] === "{") depth++;
      else if (text[end] === "}" && --depth === 0) break;
    }
    const body = text.slice(start, end + 1).replace(/\((\w+): number\): number/, "($1)").replace(/: number/g, "");
    return new Function("DIGITS", `${body}; return ${name};`)(6) as (x: number) => number;
  };
  const shapes = extract(join(__dirname, "..", "vecdslShapes.ts"), "rounded");
  const runtime = extract(join(__dirname, "..", "..", "..", "..", "chroma", "typescript", "vecdslChromaRuntime.ts"), "roundHalfEven");
  for (const [value, expected] of numbers.round6) {
    // === rather than Object.is: a value that rounds to zero keeps its sign (-0), as in Python and Java; the runtimes then
    // write it as the integer 0
    assert.ok(shapes(value) === expected, `module ${value}: ${shapes(value)}`);
    assert.ok(runtime(value) === expected, `runtime ${value}: ${runtime(value)}`);
  }
});
