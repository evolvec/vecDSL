// The core at level VDBC Core (SPEC 4): connect, prepare (text and IR), parameters and binding, statements, provenance,
// capabilities, coverage, the pre-flight check, errors, events and the module cache, against the real toolchain.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, test } from "node:test";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE, cache, coverage } from "@vecdsl/driver/internal";
import { JAR, NEEDS_JAR, PACKAGE, ROOT, SAMPLES } from "./paths.js";

const sample = (name: string): string => readFileSync(join(SAMPLES, `${name}.vecDSL`), "utf8").replace(/\r\n/g, "\n");
const tck = (name: string): string => readFileSync(join(ROOT, "vdbc-tck", "programs", name), "utf8");
const CACHE = mkdtempSync(join(tmpdir(), "vdbc-ts-test-cache-"));

describe("level VDBC Core", { skip: NEEDS_JAR }, () => {
  let duck: vdbc.Connection;
  const events: vdbc.VdbcEvent[] = [];

  before(async () => {
    duck = await vdbc.connect("vecdsl:duckdb:./catalog.duckdb", { toolchain: { jar: JAR as string, cacheDir: CACHE } });
    duck.addListener({ includeProgramText: false, onEvent: (event) => events.push(event) });
  });

  after(async () => {
    await BRIDGE.shutdown();
    rmSync(CACHE, { recursive: true, force: true });
  });

  test("connect without a driver gives a Core connection; capabilities().features() is null", async () => {
    assert.equal(duck.target(), "duckdb");
    assert.equal(duck.capabilities().features(), null);
    assert.equal(await duck.isValid(), true);
    assert.equal(duck.unwrap(), null);
    assert.equal(String(duck), "<Connection duckdb open (VDBC Core)>");
  });

  test("prepare: statements, kinds, parameters, provenance with the index SHA-256, score info, columns", async () => {
    const prepared = await duck.prepare(sample("duckdb_demo"));
    assert.deepEqual(prepared.diagnostics(), []);
    assert.match(prepared._irHash(), /^[0-9a-f]{64}$/);
    const statements = prepared.statements();
    assert.equal(statements.length, 14);
    assert.deepEqual(statements.slice(0, 5).map((s) => [s.label, s.construct, s.kind]), [
      ["connectLocal", "Method Create", "SKIPPED"], ["dropOld", "Method Drop", "DONE"],
      ["createProducts", "Method Create", "DONE"], ["seed", "Method Insert", "COUNT"], ["similar", "Method VectorSearch", "ROWS"],
    ]);
    assert.deepEqual(prepared.statement("similar").parameters, ["queryVector", "maxPrice"]);
    assert.deepEqual(prepared.parameters().map((p) => [p.name, p.type, p.hasDefault]),
      [["queryVector", "vector", true], ["maxPrice", "float", true], ["queryText", "text", true]]);
    const sha = coverage.load("duckdb")?.sourceSha256;
    for (const statement of statements) for (const entry of statement.provenance) assert.equal(entry.coverage.indexSha256, sha);
    const bounds = prepared.statement("similar").provenance.find((p) => p.construct === "VectorSearch.bounds");
    assert.equal(bounds?.status, "concealed");
    assert.deepEqual(prepared._scoreInfo("similar"), { form: "similarity", higherIsBetter: true, range: [-1, 1], metric: "cosine" });
    assert.deepEqual(prepared.columns("keywords").map((c) => c.name), ["title", "price"]);
    assert.equal(prepared.report().runnable, true);
  });

  test("prepare rejects a program with an error: VP000, VV000, VV001 with the toolchain's detail and position", async () => {
    await assert.rejects(duck.prepare("script broken\nx: drop\n"), (e: unknown) => e instanceof vdbc.PrepareError  // vecdsl-lint: ignore (broken on purpose)
      && e.code === "VP000" && e.diagnostics[0]?.detail === "org.eclipse.xtext.diagnostics.Diagnostic.Syntax"
      && e.diagnostics[0]?.range?.line === 2);
    const wf = readFileSync(join(ROOT, "spec/conformance/wf_recall_one/program.vecDSL"), "utf8");
    await assert.rejects(duck.prepare(wf), (e: unknown) => e instanceof vdbc.PrepareError && e.code === "VV000"
      && e.diagnostics.some((d) => d.detail === "wf.recall.one"));
    const linking = readFileSync(join(ROOT, "spec/conformance/linking_unknown_field/program.vecDSL"), "utf8");
    await assert.rejects(duck.prepare(linking), (e: unknown) => e instanceof vdbc.PrepareError && e.code === "VV001");
  });

  test("the targets list: VC004 for an excluded target; VC001 warnings with the coverage row for an unsupported construct", async () => {
    await assert.rejects(vdbc._coreConnection("milvus").prepare(tck("T-PREP-1/program.vecDSL")),
      (e: unknown) => e instanceof vdbc.PrepareError && e.code === "VC004");
    const redis = await vdbc.prepare(sample("qdrant_full").replace(/^targets.*$/m, "targets [ redis ]"), "redis");
    const vc001 = redis.diagnostics().filter((d) => d.code === "VC001");
    assert.ok(vc001.length > 0);
    for (const d of vc001) {
      assert.equal(d.detail, "vecdsl.coverage.unsupported");
      assert.notEqual(d.statementIndex, null);
      assert.equal(d.coverage?.status, "unsupported");
    }
    assert.equal(redis.report().runnable, false);
  });

  test("binding: VB001 unknown, VB002 wrong type, VB005 dimension; defaults; bindings stay until cleared", async () => {
    const prepared = await duck.prepare(sample("duckdb_demo"));
    assert.throws(() => prepared.bind("nope", 1), (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB001" && e.parameter === "nope");
    assert.throws(() => prepared.bind("maxPrice", "cheap"), (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB002");
    assert.throws(() => prepared.bind("queryVector", [0.1, 0.2]), (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB005");
    prepared.bind("queryVector", new Float32Array([0.5, 0.5, 0, 0]));
    prepared.bind("maxPrice", 30);
    assert.deepEqual(prepared._effectiveBindings("similar").maxPrice, 30);
    prepared.clearBindings();
    assert.deepEqual(prepared._effectiveBindings("similar"), { queryVector: [0.9, 0.1, 0, 0.1], maxPrice: 60 });
  });

  test("the types of SPEC 6.4: every EParamType accepts its TypeScript type and refuses another", async () => {
    const prepared = await duck.prepare(tck("T-BIND-2/program.vecDSL"));
    const right: Record<string, vdbc.ParameterValue> = {
      v: [0.9, 0.1, 0, 0.1], sv: { indices: [0, 3], values: [1, 0.5] }, mv: [[0.1, 0.2, 0.3, 0.4]], q: "text", n: 3n,
      p: 60.5, flag: true, cats: ["a"], rows: [{ id: 1 }], doc: { a: [1, null] },
    };
    for (const [name, value] of Object.entries(right)) prepared.bind(name, value);
    const wrong: Record<string, unknown> = { v: "abc", sv: [1, 2], mv: [0.1], q: 42, n: 1.5, p: "x", flag: "yes", cats: "s", rows: { id: 1 }, doc: () => 0 };
    for (const [name, value] of Object.entries(wrong)) {
      assert.throws(() => prepared.bind(name, value as vdbc.ParameterValue), (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB002", name);
    }
  });

  test("execute at level Core: the pre-flight check first (VB003, VB004, VC006 deny, VC007 continue), then VC005", async () => {
    await assert.rejects((await duck.prepare(tck("T-BIND-3/program.vecDSL"))).execute("similar"),
      (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB003");
    const unset = await vdbc._coreConnection("duckdb", () => undefined).prepare(sample("duckdb_demo").replace(
      'title: "Graph databases explained"', 'title: env("VDBC_TS_TEST_UNSET")'));
    await assert.rejects(unset.execute("seed"), (e: unknown) => e instanceof vdbc.BindingError && e.code === "VB004");
    await assert.rejects((await duck.prepare(tck("T-PREP-5/program.vecDSL"), { concealed: "deny" })).execute("similar"),
      (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC006");
    const demo = await duck.prepare(sample("duckdb_demo"));
    await assert.rejects(demo.execute({ onError: "continue" }), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC007");
    await assert.rejects(demo.execute("createProducts"), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC005");
    await assert.rejects(demo.cancel(), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC007");
    await assert.rejects(duck.prepare(sample("duckdb_demo"), { nativeScore: true }), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC007");
    await assert.rejects(duck.rollback(), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC007");
    await duck.commit();
  });

  test("A null bound to a compared parameter is refused in the pre-flight check with the check's code and message", async () => {
    const text = [
      "script nullParameters", "targets [ duckdb ]", "param cat : text = null", 'param anyCat : json = "a"', 'param cats : json = ["a"]',
      'connectLocal: create connection local uri "duckdb://:memory:"',
      "createItems: create collection items { primary id field id type int field cat type varchar vector-field v type float_vector dim 2 } if-not-exists",
      "byCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat eq $cat",
      "notCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat neq $anyCat",
      "inCats: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat not_in $cats", ""].join("\n");
    const prepared = await duck.prepare(text);
    for (const [label, name, value] of [["byCat", null, null], ["notCat", "anyCat", null], ["inCats", "cats", ["a", null]]] as const) {
      if (name !== null) prepared.bind(name, value as vdbc.ParameterValue);
      await assert.rejects(prepared.execute(label), (e: unknown) => e instanceof vdbc.PrepareError && e.code === "VV000"
        && e.diagnostics[0]?.detail === "wf.cmp.nullLiteral" && e.message === "comparison with null is constant; use is_null or is_not_null"
        && e.diagnostics[0]?.statementLabel === label);
    }
    prepared.bind("cat", "a").bind("anyCat", "b").bind("cats", ["a", "b"]);
    for (const label of ["byCat", "notCat", "inCats"]) {
      await assert.rejects(prepared.execute(label), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC005");
    }
  });

  test("a value refusal of the generator is a VC003 finding, and execution of its statement is refused", async () => {
    const prepared = await vdbc._coreConnection("pinecone", () => "set").prepare(sample("pgvector_full").replace(/^targets.*$/m, "targets [ pinecone ]"));
    const vc003 = prepared.diagnostics().filter((d) => d.code === "VC003");
    if (vc003.length === 0) return; // the corpus decides; T-PREP-6 covers every sample and target
    const index = vc003[0]?.statementIndex as number;
    const statement = prepared.statement(index);
    const first = statement.findings.find((d) => ["VC001", "VC002", "VC003"].includes(d.code));
    await assert.rejects(prepared.execute(index), (e: unknown) => e instanceof vdbc.VdbcError
      && e.code === (statement.kind === "SKIPPED" ? "VC005" : first?.code));
  });

  test("VN002: a secret literal in a connection is a warning; secrets in a URL or options are refused", async () => {
    const prepared = await duck.prepare(sample("duckdb_demo").replace('connectLocal: create connection local path "vecdsl.duckdb"',
      'connectLocal: create connection local uri "x" password "hunter2"'));
    assert.ok(prepared.diagnostics().some((d) => d.code === "VN002" && d.severity === "warning"));
    await assert.rejects(vdbc.connect("vecdsl:qdrant:http://user:secret@localhost:6333"), (e: unknown) => e instanceof vdbc.ConnectionError && e.code === "VN002");
    await assert.rejects(vdbc.connect("vecdsl:qdrant:http://localhost:6333", { options: { apiKey: "x" } }), (e: unknown) => e instanceof vdbc.ConnectionError && e.code === "VN002");
    await assert.rejects(vdbc.connect("not-a-url"), (e: unknown) => e instanceof vdbc.ConnectionError && e.code === "VN000");
    await assert.rejects(vdbc.connect("vecdsl:novendor:x"), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC005");
  });

  test("prepareIr: the IR of a text prepares to the same IR hash, statements, provenance and findings (attribution by offset)", async () => {
    const text = sample("redis_full");
    const fromText = await vdbc.prepare(text, "redis");
    const fromIr = await vdbc.prepareIr(fromText.ir(), "redis");
    assert.equal(fromIr._irHash(), fromText._irHash());
    const strip = (p: vdbc.PreparedProgram) => p.diagnostics().map((d) => [d.code, d.detail, d.message, d.statementIndex, d.construct, d.irPath]);
    assert.deepEqual(strip(fromIr), strip(fromText));
    assert.deepEqual(fromIr.statements().map((s) => [s.label, s.construct, s.kind, s.provenance.map((p) => [p.construct, p.irPath, p.status])]),
      fromText.statements().map((s) => [s.label, s.construct, s.kind, s.provenance.map((p) => [p.construct, p.irPath, p.status])]));
    assert.notEqual(fromIr.text, null);
  });

  test("prepareIr: VV002 outside the core's range; an unresolved IR reference is VV001", async () => {
    await assert.rejects(duck.prepareIr(JSON.parse(tck("T-VER-1/ir-2.0.json")) as vdbc.JsonValue),
      (e: unknown) => e instanceof vdbc.PrepareError && e.code === "VV002");
    const document = (await vdbc.prepare(sample("duckdb_demo"), "duckdb")).ir() as { program: { methods: { collection?: string }[] } };
    const search = document.program.methods.find((m) => m.collection === "products");
    assert.ok(search);
    search.collection = "nothere";
    await assert.rejects(duck.prepareIr(document as unknown as vdbc.JsonValue), (e: unknown) => e instanceof vdbc.PrepareError
      && e.code === "VV001" && /Couldn't resolve reference to \w+ 'nothere'/.test(e.diagnostics[0]?.message ?? ""));
  });

  test("capabilities: coverage summary, status, rows, check; versions with the Node version", async () => {
    const caps = vdbc.capabilities("qdrant");
    const summary = caps.coverage();
    assert.equal(summary.vendor, "qdrant");
    assert.equal(summary.rows, caps.rows().length);
    assert.equal(Object.values(summary.byStatus).reduce((a, b) => a + b, 0) + summary.pending, summary.rows);
    assert.equal(caps.status("Method VectorSearch")?.status, "native");
    assert.equal(caps.status("No Such"), null);
    assert.ok(caps.rows({ prefix: "VectorSearch." }).every((r) => r.construct.startsWith("VectorSearch.")));
    const report = await caps.check(sample("qdrant_demo"));
    assert.equal(report.runnable, true);
    const failing = await caps.check("script broken\nx: drop\n");
    assert.equal(failing.runnable, false);
    const versions = await caps.versions();
    assert.equal(versions.host, process.versions.node);
    assert.equal(versions.vdbc, "0.1");
    assert.equal(versions.ir, "1.1");
    assert.equal(versions.vecdslRange, ">=1.0,<2.0");
    assert.throws(() => vdbc.capabilities("nowhere"), (e: unknown) => e instanceof vdbc.CapabilityError && e.code === "VC005");
  });

  test("closed objects: VS000", async () => {
    const connection = vdbc._coreConnection("duckdb");
    const prepared = await connection.prepare(sample("duckdb_demo"));
    await prepared.close();
    assert.throws(() => prepared.statements(), (e: unknown) => e instanceof vdbc.StateError && e.code === "VS000");
    await connection.close();
    await connection.close();
    assert.equal(connection.closed, true);
    assert.equal(await connection.isValid(), false);
    await assert.rejects(connection.prepare("script s\n"), (e: unknown) => e instanceof vdbc.StateError && e.code === "VS000");
  });

  test("core options are fixed on first use: different values reject with VI000", async () => {
    await assert.rejects(vdbc.connect("vecdsl:duckdb::memory:", { toolchain: { cacheDir: "/elsewhere" } }),
      (e: unknown) => e instanceof vdbc.InternalError && e.code === "VI000");
    await vdbc.connect("vecdsl:duckdb::memory:", { toolchain: { cacheDir: CACHE } });
  });

  test("the module cache: the Python core's on-disk format, keyed on five parts; a second prepare hits it", async () => {
    const text = sample("lancedb_demo");
    const first = await vdbc.prepare(text, "lancedb");
    const state = first._state();
    const key = new cache.Key(state.irHash, "lancedb", "typescript", state.toolchain, state.build);
    const expected = createHash("sha256").update([state.irHash, "lancedb", "typescript", state.toolchain, state.build].join("\n")).digest("hex");
    assert.equal(key.folderName(), expected);
    const folder = join(CACHE, expected);
    assert.ok(existsSync(join(folder, "vecdsl-manifest.json")) && existsSync(join(folder, "vecdsl-refusals.json")));
    assert.match(readFileSync(join(folder, "vecdsl-manifest.json"), "utf8"), /^\{\n "irHash": "/);
    const served = BRIDGE.served.length;
    events.length = 0;
    await duck.prepare(text.replace(/^targets.*$/m, ""));
    const end = events.filter((e) => e.name === "prepare.end").pop() as vdbc.VdbcEvent & { cache?: string };
    assert.equal(end.cache, "miss", "another target: duckdb");
    const before = BRIDGE.served.length;
    await vdbc.prepare(text + "\n// layout\n", "lancedb");
    assert.equal(BRIDGE.served.length - before, 1, "a hit sends prepare without generate only");
    assert.ok(served > 0);
    assert.ok(readdirSync(CACHE).length >= 2);
  });

  test("events: prepare.start, prepare.end with cache, execute.start, error, connection.close; no values", async () => {
    const connection = vdbc._coreConnection("duckdb");
    const seen: vdbc.VdbcEvent[] = [];
    connection.addListener({ includeProgramText: false, onEvent: (event) => seen.push(event) });
    const prepared = await connection.prepare(tck("T-BIND-5/program.vecDSL"));
    prepared.bind("queryText", "SENTINEL-ts-1");
    await assert.rejects(prepared.execute("keywords"));
    await connection.close();
    assert.deepEqual(seen.map((e) => e.name), ["prepare.start", "prepare.end", "execute.start", "error", "connection.close"]);
    assert.ok(seen.every((e) => e.programText === null));
    assert.match(String(seen[0]?.programSha256), /^[0-9a-f]{64}$/);
    assert.ok(!JSON.stringify(seen, (_k, v: unknown) => (typeof v === "bigint" ? String(v) : v)).includes("SENTINEL-ts-1"));
  });

  test("the JSON Lines recorder: v, session, seq, Python's field names; program text only with the flag", async () => {
    const folder = mkdtempSync(join(tmpdir(), "vdbc-ts-rec-"));
    const plain = new vdbc.JsonLinesRecorder(join(folder, "plain.jsonl"));
    const consenting = new vdbc.JsonLinesRecorder(join(folder, "text.jsonl"), true);
    const connection = vdbc._coreConnection("duckdb");
    connection.addListener(plain);
    connection.addListener(consenting);
    await connection.prepare(sample("duckdb_demo"));
    await connection.close();
    const lines = readFileSync(join(folder, "plain.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);
    assert.deepEqual(lines.map((l) => l.seq), [1, 2, 3]);
    assert.ok(lines.every((l) => l.v === 1 && typeof l.session === "string" && typeof l.timestamp_ns === "number" && l.program_text === null));
    assert.equal(lines[1]?.cache, "hit");
    const withText = readFileSync(join(folder, "text.jsonl"), "utf8");
    assert.match(withText, /"program_text":"script productCatalog/);
    rmSync(folder, { recursive: true, force: true });
  });
});

describe("the shipped coverage index (D10)", () => {
  test("fourteen files, byte for byte as index/SHA256SUMS records them", () => {
    const vendors = coverage.vendors();
    assert.equal(vendors.length, 14);
    const sums = readFileSync(join(PACKAGE, "index", "SHA256SUMS"), "utf8").trim().split("\n")
      .map((line) => line.split(/\s+/)).map(([sha, name]) => [name, sha]);
    assert.equal(sums.length, 14);
    for (const [name, sha] of sums) {
      assert.equal(createHash("sha256").update(readFileSync(join(PACKAGE, "index", name as string))).digest("hex"), sha, name);
    }
  });

  test("the toolchain serves the same index files (initialize coverageSha256)", { skip: NEEDS_JAR }, async () => {
    const answer = await BRIDGE.initialize();
    for (const target of answer.targets as { id: string; coverageSha256: string }[]) {
      assert.equal(coverage.load(target.id)?.fileSha256, target.coverageSha256, target.id);
    }
  });
});
