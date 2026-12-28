// The position rules of the vecdsl tag (src/positions.ts) against the toolchain's parser.
//
// For every program of the repository (org.ftn.vecDSL.tests/samples and spec/conformance) and every candidate position
// after the header (each word, number and string token, each `$name`, each signed number, each bracketed list), the
// tool writes the program with the candidate replaced by `$__o` and `param __o : json` declared, and runs
// `vecdsl check --no-coverage --json` over all of them in one JVM. The parser's verdict (no syntax error) is the
// truth; the rules' verdict is analyze() with an interpolation at the same place. Every disagreement is printed.
//
//   node vdbc-typescript/tag/tools/oracle.mjs [--write vecdsl-lint/fixtures/tag/positions.json]   (from the root)
//
// --write records the golden file both implementations test against (vecdsl-lint's Python port and this package):
// one case per context (the two tokens before the position and the kind of the replaced token), with the parser's
// verdict. Needs VECDSL_CLI_JAR or vecdsl-cli/target/vecdsl-cli.jar and Java 21.

import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const pkg = resolve(here, "..");
const { analyze, SLOT } = await import(pathToFileURL(join(pkg, "dist", "positions.js")).href);
const root = resolve(pkg, "..", "..");
const jar = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(root, "vecdsl-cli", "target", "vecdsl-cli.jar");
const writeAt = process.argv.indexOf("--write");
const out = writeAt >= 0 ? resolve(process.argv[writeAt + 1] ?? "") : null;

const programs = [];
const samples = join(root, "org.ftn.vecDSL.tests", "samples");
for (const name of readdirSync(samples).sort()) if (name.endsWith(".vecDSL")) programs.push(join(samples, name));
const conformance = join(root, "spec", "conformance");
for (const name of readdirSync(conformance).sort()) {
  const file = join(conformance, name, "program.vecDSL");
  if (existsSync(file)) programs.push(file);
}

const work = mkdtempSync(join(tmpdir(), "vecdsl-tag-oracle-"));
const input = join(work, "in");
const output = join(work, "out");
mkdirSync(input);
const cases = [];
const seenPrograms = new Set();
const seenContexts = new Set();
let skipped = 0;
let duplicates = 0;
const originals = join(work, "orig");
mkdirSync(originals);
programs.forEach((file, i) => writeFileSync(join(originals, `p${i}.vecDSL`), readFileSync(file, "utf8")));
const checked = spawnSync("java", ["-jar", jar, "check", originals, "--no-coverage", "--json", "-o", join(work, "orig-out")],
  { encoding: "utf8", maxBuffer: 1 << 28 });
if (checked.status !== 0 && checked.status !== 1) { console.error(checked.stderr); process.exit(2); }
for (const [i, file] of programs.entries()) {
  const text = readFileSync(file, "utf8").replace(/\r\n/g, "\n");
  const digest = createHash("md5").update(text).digest("hex");
  const report = JSON.parse(readFileSync(join(work, "orig-out", `p${i}.json`), "utf8"));
  // a program the parser refuses as written (a negative conformance case) tells nothing; a copy is seen once
  if (report.diagnostics.some((d) => String(d.code).endsWith("Diagnostic.Syntax"))) { skipped++; continue; }
  if (seenPrograms.has(digest)) { duplicates++; continue; }
  seenPrograms.add(digest);
  const { tokens } = analyze(text);
  const header = analyze(text).declarationOffset;
  const candidates = [];
  for (let k = 0; k < tokens.length; k++) {
    const t = tokens[k];
    if (t.start < header) continue;
    const opens = tokens[k + 1]?.text;
    if ((t.text === "sparse" && opens === "{") || (t.text === "env" && opens === "(")) {
      let depth = 0;
      for (let j = k + 1; j < tokens.length; j++) {
        if (tokens[j].text === opens) depth++;
        else if ((tokens[j].text === "}" || tokens[j].text === ")") && --depth === 0) { candidates.push([t.start, tokens[j].end]); break; }
      }
      continue;
    }
    if (t.kind === "word" || t.kind === "number" || t.kind === "string") candidates.push([t.start, t.end]);
    if (t.text === "$" && tokens[k + 1]?.kind === "word") candidates.push([t.start, tokens[k + 1].end]);
    if (t.text === "-" && tokens[k + 1]?.kind === "number") candidates.push([t.start, tokens[k + 1].end]);
    if (t.text === "[") {
      let depth = 0;
      for (let j = k; j < tokens.length; j++) {
        if (tokens[j].text === "[") depth++;
        else if (tokens[j].text === "]" && --depth === 0) { candidates.push([t.start, tokens[j].end]); break; }
      }
    }
  }
  for (const [start, end] of candidates) {
    // a name glued to the replaced span is not a candidate of its own (the span is a whole token)
    const joined = text.slice(0, start) + SLOT + text.slice(end);
    const verdict = analyze(joined).verdicts[0];
    const decl = analyze(joined).declarationOffset;
    const variant = joined.slice(0, decl) + "param __o : json " + joined.slice(decl).replace(SLOT, "$__o");
    const at = tokens.findIndex((t) => t.start === start);
    const context = `${tokens[at - 2]?.text ?? ""} ${tokens[at - 1]?.text ?? ""} ${tokens[at].kind}${tokens[at].kind === "punct" ? tokens[at].text : ""}`;
    const fresh = !seenContexts.has(context);
    seenContexts.add(context);
    const id = `c${String(cases.length).padStart(6, "0")}`;
    writeFileSync(join(input, `${id}.vecDSL`), variant);
    cases.push({ id, program: relative(root, file).replace(/\\/g, "/"), start, end, replaced: text.slice(start, end),
      rules: verdict.refusal === null, refusal: verdict.refusal, joined, fresh });
  }
}

const run = spawnSync("java", ["-jar", jar, "check", input, "--no-coverage", "--json", "-o", output],
  { encoding: "utf8", maxBuffer: 1 << 28 });
if (run.status !== 0 && run.status !== 1) {
  console.error(run.stderr);
  process.exit(2);
}
let agree = 0;
const disagreements = [];
for (const c of cases) {
  const report = JSON.parse(readFileSync(join(output, `${c.id}.json`), "utf8"));
  c.parser = !report.diagnostics.some((d) => String(d.code).endsWith("Diagnostic.Syntax"));
  if (c.parser === c.rules) agree++;
  else disagreements.push(c);
}
rmSync(work, { recursive: true, force: true });
const values = cases.filter((c) => c.parser).length;
console.log(`oracle: ${programs.length} programs (${skipped} refused as written, ${duplicates} copies), ${cases.length} positions (${values} value positions), `
  + `${agree} agree, ${disagreements.length} differ`);
for (const c of disagreements.slice(0, 60)) {
  const line = c.joined.slice(0, c.start).split("\n").length;
  const around = c.joined.slice(Math.max(0, c.start - 50), c.start + 30).replace(/\n/g, "⏎").replace(SLOT, "${}");
  console.log(`  ${c.program}:${line} parser ${c.parser ? "value" : "refused"}, rules ${c.rules ? "value" : c.refusal}: ${around}`);
}
if (out !== null) {
  // the golden file: one line per case, the template text as it stands with ${} for the interpolation
  const golden = cases.filter((c) => c.fresh);
  const lines = golden.map((c) => JSON.stringify({ program: c.program, offset: c.start, replaced: c.replaced, value: c.parser }));
  const body = `{"format":"vecdsl-tag-positions/1","source":"vdbc-typescript/tag/tools/oracle.mjs","cases":[\n${lines.join(",\n")}\n]}\n`;
  writeFileSync(out, body);
  console.log(`wrote ${relative(root, out)} (${golden.length} cases, one per context, md5 ${createHash("md5").update(body).digest("hex")})`);
}
process.exit(disagreements.length === 0 ? 0 : 1);
