// The position rules against the golden file recorded from the toolchain's parser (tools/oracle.mjs): every case of
// vecdsl-lint/fixtures/tag/positions.json, one per context over the repository's programs. vecdsl-lint's Python port
// reads the same file.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { analyze, SLOT } from "@vecdsl/tag";
import { POSITIONS, ROOT } from "./paths.js";

interface Case { program: string; offset: number; replaced: string; value: boolean }

test("the rules agree with the parser on every golden case", { skip: existsSync(POSITIONS) ? false : `${POSITIONS} is missing` }, () => {
  const golden = JSON.parse(readFileSync(POSITIONS, "utf8")) as { format: string; cases: Case[] };
  assert.equal(golden.format, "vecdsl-tag-positions/1");
  assert.ok(golden.cases.length > 2000, `${golden.cases.length} cases`);
  const texts = new Map<string, string>();
  const wrong: string[] = [];
  for (const c of golden.cases) {
    let text = texts.get(c.program);
    if (text === undefined) {
      text = readFileSync(join(ROOT, c.program), "utf8").replace(/\r\n/g, "\n");
      texts.set(c.program, text);
    }
    assert.equal(text.slice(c.offset, c.offset + c.replaced.length), c.replaced,
      `${c.program} changed since the golden file was recorded: run tools/oracle.mjs --write`);
    const joined = text.slice(0, c.offset) + SLOT + text.slice(c.offset + c.replaced.length);
    const verdict = analyze(joined).verdicts[0];
    if ((verdict?.refusal === null) !== c.value) wrong.push(`${c.program}@${c.offset} ${c.replaced}: parser ${c.value}`);
  }
  assert.deepEqual(wrong, []);
  const values = golden.cases.filter((c) => c.value).length;
  assert.ok(values > 100, `${values} value contexts`);
});
