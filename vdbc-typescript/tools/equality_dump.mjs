#!/usr/bin/env node
// One half of the Python-TypeScript prepare equality: prepare every sample of org.ftn.vecDSL.tests/samples
// for every target with the TypeScript core (level Core, the targets line rewritten to the target) and print one JSON
// object per line with what tools/prepare_equality.py compares. Run from the repository root:
//   node vdbc-typescript/tools/equality_dump.mjs > ts.jsonl
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const ROOT = process.cwd();
const vdbc = await import(pathToFileURL(join(ROOT, "vdbc-typescript", "core", "dist", "index.js")).href);
const { coverage } = await import(pathToFileURL(join(ROOT, "vdbc-typescript", "core", "dist", "internal.js")).href);
const TARGETS_LINE = /^targets\s*\[([^\]]*)\]\s*$/;

function withTargets(text, target) {
  const lines = text.split(/(?<=\n)/);
  for (let i = 0; i < lines.length; i++) {
    const body = lines[i].replace(/\r?\n$/, "");
    if (TARGETS_LINE.test(body.trim())) {
      lines[i] = `targets [ ${target} ]` + lines[i].slice(body.length);
      return lines.join("");
    }
  }
  return text;
}

const range = (r) => (r === null ? null : [r.offset, r.length, r.line, r.column, r.endLine, r.endColumn]);
const diagnostic = (d) => ({
  severity: d.severity, code: d.code, detail: d.detail, source: d.source, message: d.message, statement: d.statementIndex,
  label: d.statementLabel, construct: d.construct, irPath: d.irPath, range: range(d.range),
  coverage: d.coverage === null ? null : [d.coverage.construct, d.coverage.status, d.coverage.indexSha256],
});

const samplesFolder = join(ROOT, "org.ftn.vecDSL.tests", "samples");
const samples = readdirSync(samplesFolder).filter((f) => f.endsWith(".vecDSL")).sort();
for (const file of samples) {
  const text = readFileSync(join(samplesFolder, file), "utf8").replace(/\r\n/g, "\n"); // as Python reads it
  for (const target of coverage.vendors()) {
    const name = file.slice(0, -".vecDSL".length);
    const record = { sample: name, target };
    try {
      const prepared = await vdbc._coreConnection(target).prepare(withTargets(text, target));
      record.outcome = "prepared";
      record.irHash = prepared._irHash();
      record.diagnostics = prepared.diagnostics().map(diagnostic);
      record.statements = prepared.statements().map((s) => ({
        index: s.index, label: s.label, construct: s.construct, kind: s.kind, parameters: [...s.parameters],
        findings: s.findings.map((d) => [d.code, d.detail]),
        provenance: s.provenance.map((p) => [p.construct, p.irPath, p.status, p.pending, p.reason, Boolean(p.generationPending), range(p.range)]),
      }));
      record.parameters = prepared.parameters().map((p) => [p.name, p.type, p.hasDefault, p.default]);
      record.refusals = prepared.diagnostics().filter((d) => d.code === "VC003").map((d) => [d.statementIndex, d.detail, d.message]);
      record.report = prepared.report().runnable;
    } catch (error) {
      record.outcome = "rejected";
      record.code = error.code ?? String(error);
      record.diagnostics = (error.diagnostics ?? []).map(diagnostic);
    }
    process.stdout.write(JSON.stringify(record) + "\n");
  }
}
const { BRIDGE } = await import(pathToFileURL(join(ROOT, "vdbc-typescript", "core", "dist", "internal.js")).href);
await BRIDGE.shutdown();
