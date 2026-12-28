// The README's tutorial runs and reaches VC005 at level VDBC Core.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { test } from "node:test";
import { NEEDS_JAR, PACKAGE, ROOT } from "./paths.js";

test("the tutorial prepares, inspects, binds and reaches VC005 without a driver", { skip: NEEDS_JAR }, () => {
  const done = spawnSync(process.execPath, [join(PACKAGE, "build", "examples", "tutorial.js")], { cwd: ROOT, encoding: "utf8" });
  assert.equal(done.status, 0, done.stderr);
  assert.match(done.stdout, /^4 similar Method VectorSearch ROWS reads \$queryVector, \$maxPrice \(concealed: [^)]*VectorSearch\.bounds/m);
  assert.match(done.stdout, /^\$maxPrice: float = 60$/m);
  assert.match(done.stdout, /^Method Transaction on duckdb: native$/m);
  assert.match(done.stdout, /^VC005: no executing driver for the target duckdb: this is level VDBC Core/m);
});
