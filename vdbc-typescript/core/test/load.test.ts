// Reading the run function of a generated program: the calls of its result object, however the printer laid them out.
import assert from "node:assert/strict";
import { test } from "node:test";
import { LoadFailure, readRun } from "@vecdsl/driver/internal";

const program = (result: string): string => `export async function run(parameters: P = {}, client?: Client) {
  const values: P = { ...parameters };
  const program = await Shelf.open(client);
  try {
    return ${result};
  } finally {
    await program.close();
  }
}

const aliases: Record<string, string> = { "top-n": "topN" };
`;

const CALLS = [
  { key: "clean", method: "clean", arguments: [] },
  { key: "find", method: "find", arguments: ["q", "top-n"] },
  { key: "delete", method: "delete_", arguments: [] },
];

test("a result object with one entry per line, or on one line when it is short, gives the same calls", () => {
  const entries = ["clean: await program.clean()", "find: await program.find(values.q!, values.topN)", '"delete": await program.delete_()'];
  const broken = [entries[0], "find: await program.find(\n        values.q!,\n        values.topN,\n      )", entries[2]];
  for (const result of [`{\n      ${entries.join(",\n      ")},\n    }`, `{ ${entries.join(", ")} }`, `{\n      ${broken.join(",\n      ")},\n    }`]) {
    assert.deepEqual(readRun(program(result)), { className: "Shelf", calls: CALLS }, result);
  }
  assert.deepEqual(readRun(program("{ clean: await program.clean() }")).calls, CALLS.slice(0, 1));
});

test("an entry that is not a call of a statement's method is refused", () => {
  for (const result of ["{ clean: 1 }", "{\n      clean: await program.clean(),\n      find: await other.find(),\n    }", "{ find: await program.find(1) }"]) {
    assert.throws(() => readRun(program(result)), LoadFailure, result);
  }
});
