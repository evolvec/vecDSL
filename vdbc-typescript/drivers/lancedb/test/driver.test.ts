// Unit tests of @vecdsl/driver-lancedb: the SPI pieces on their own, then the driver end to end through
// the core with the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), on temporary folders.
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { SDK_PACKAGE, adapt, driver, inTilde, installedVersion, uriOf } from "@vecdsl/driver-lancedb";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const lancedb = createRequire(join(PACKAGE, "package.json"))(SDK_PACKAGE) as {
  connect(uri: string): Promise<{ tableNames(): Promise<string[]>; close(): void; isOpen(): boolean; display(): string }>;
};
const FOLDER = mkdtempSync(join(tmpdir(), "vdbc-ts-lancedb-"));

after(async () => {
  await BRIDGE.shutdown();
  rmSync(FOLDER, { recursive: true, force: true });
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin, Node 22", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "lancedb");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.equal(descriptor.nodeMin, "22");
    assert.equal(descriptor.sdk.package, "@lancedb/lancedb");
    assert.equal(descriptor.sdk.supported, "~0.41.0");
    assert.equal(descriptor.sdk.installed, installedVersion(SDK_PACKAGE));
    assert.ok(inTilde(descriptor.sdk.installed as string, "~0.41.0"));
  });

  test("inTilde: npm's ~major.minor.patch", () => {
    assert.equal(inTilde("0.41.0", "~0.41.0"), true);
    assert.equal(inTilde("0.41.7", "~0.41.0"), true);
    assert.equal(inTilde("0.42.0", "~0.41.0"), false);
    assert.equal(inTilde("0.40.0", "~0.41.0"), false);
    assert.equal(inTilde("0.41.0-beta.1", "~0.41.0"), false);
  });

  test("features: no cancel, the core's timeout, no session settings", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts and translate", () => {
    assert.equal(driver.accepts("vecdsl:lancedb:./data"), true);
    assert.equal(driver.accepts("vecdsl:lancedb:"), false);
    const failure = (message: string) => driver.translate(Object.assign(new Error(message), { code: "GenericFailure" }));
    assert.equal(failure("Table 'items' was not found").code, "VE003");
    assert.equal(failure("Table 't' already exists").code, "VE002");
    assert.equal(failure("Connection is closed").code, "VN001");
    assert.equal(failure("Connection is closed").transient, true);
    assert.equal(failure("Invalid input").code, "VE000");
    assert.equal(failure("Invalid input").vendorCode, "GenericFailure");
    assert.equal(failure("Invalid input").vendorMessage, "Invalid input");
  });

  test("uriOf: the URI of an application's connection from display()", async () => {
    const client = await lancedb.connect(join(FOLDER, "display"));
    try {
      assert.equal(uriOf(client).replaceAll("\\", "/"), join(FOLDER, "display").replaceAll("\\", "/"));
    } finally {
      client.close();
    }
    assert.throws(() => uriOf({ display: () => "Remote(x)" } as never), { code: "VN004" });
  });

  test("adapt: the key under id whatever the key field, score only for scored statements", () => {
    const collections = { items: { name: "items", keyField: "pk", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue) => ({
      index: 0, label: "s", construct: "VectorSearch", kind: "ROWS" as const, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    assert.deepEqual(adapt(plan({ $type: "VectorSearch", collection: "items", $norm: { score: {} } }), [{ id: 1, score: 0.5, title: "a" }]),
      [{ key: 1, score: 0.5, fields: { title: "a" } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "items", withVectors: true }), [{ id: 2, embedding: [1, 0] }]),
      [{ key: 2, score: null, fields: {}, vectors: { embedding: [1, 0] } }]);
  });

  test("runtime: the shipped runtime library is the generated one", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const library = driver.runtime!().libraries[0]!;
    assert.equal(library.file, "vecdslLancedbRuntime.ts");
    assert.equal(library.source, sync.rendered("lancedb", "vecdslLancedbRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    // The shared result-shape module the runtime imports ships beside it
    const shapes = driver.runtime!().libraries[1]!;
    assert.equal(shapes.file, "vecdslShapes.ts");
    assert.equal(shapes.source, sync.rendered("lancedb", "vecdslShapes.ts"));
    assert.equal(typeof (shapes.module as { shape?: unknown }).shape, "function");
  });
});

// The facts and the behaviour the generator and the runtime rely on.
const SF2B_PAGE = "script sf2bPage\n"
  + "s1: create collection items { primary id field id type int vector-field v type float_vector dim 2 metric dot }\n"
  + "s2: insert into items values [ { id: 1, v: [23.402698, 0.0] }, { id: 2, v: [14.133965, 0.0] }, { id: 3, v: [3.046306, 0.0] }, "
  + "{ id: 4, v: [0.134663, 0.0] }, { id: 5, v: [0.007558, 0.0] }, { id: 6, v: [0.004636, 0.0] }, { id: 7, v: [0.000172, 0.0] } ] wait\n"
  + "page: vector-search in items top 1291 query vector [1.0, 0.0] exact offset 4 bounds min -5.0 max 5.0 output [id]\n";
const SF2B_REFINE = "script sf2bHnswRefine\nparam recs : records\nparam q : vector\n"
  + "s1: create collection items { primary id field id type bigint vector-field v type float_vector dim 8 metric cosine }\n"
  + "s2: insert into items from-param $recs wait\n"
  + "s3: create items if-not-exists with { create vector-index vix on v family hnsw }\n"
  + "s4: await-index vix timeout 120\n"
  + "ann: vector-search in items top 10 query vector $q using v output [id]\n"
  + "ex: vector-search in items top 10 query vector $q using v exact output [id]\n";

describe("hnsw and paging", () => {
  test("hnsw: @lancedb/lancedb 0.41.0 builds no unquantized HNSW index, so hnsw is IVF_HNSW_SQ in every host", () => {
    const sdk = createRequire(join(PACKAGE, "package.json"))(SDK_PACKAGE) as { Index: Record<string, unknown> };
    assert.equal(typeof sdk.Index.hnswSq, "function");
    assert.equal(typeof sdk.Index.hnswFlat, "undefined");
    assert.equal(typeof sdk.Index.ivfHnswFlat, "undefined");
  });

  test("page: offset and limit before the score bounds", { skip: NEEDS_JAR }, async () => {
    const connection = await vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "sf2b-page")}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const results = await (await (await connection.prepare(SF2B_PAGE)).execute()).results();
      const page = results.find((r) => r.label === "page");
      assert.equal(page?.kind, "ROWS");
      if (page?.kind === "ROWS") assert.deepEqual((await page.rows.fetchAll()).map((h) => h.key), [5, 6, 7]);
    } finally {
      await connection.close();
    }
  });

  test("hnsw: an indexed search returns the scores of the exact path (refine_factor)", { skip: NEEDS_JAR }, async () => {
    let seed = 5;
    const next = (): number => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed / 2147483648 - 0.5;
    };
    const recs = Array.from({ length: 600 }, (_, id) => ({ id, v: Array.from({ length: 8 }, next) }));
    const connection = await vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "sf2b-refine")}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(SF2B_REFINE);
      prepared.bindAll({ recs, q: recs[0]!.v });
      const results = await (await prepared.execute()).results();
      const scores = async (label: string): Promise<Map<unknown, number>> => {
        const result = results.find((r) => r.label === label);
        assert.equal(result?.kind, "ROWS");
        return result?.kind === "ROWS" ? new Map((await result.rows.fetchAll()).map((h) => [h.key, h.score as number])) : new Map();
      };
      const ann = await scores("ann");
      const exact = await scores("ex");
      assert.ok(ann.size === 10);
      for (const [key, score] of ann) if (exact.has(key)) assert.equal(score, exact.get(key), String(key));
    } finally {
      await connection.close();
    }
  });
});

/** An index declared with its table exists before the first row; only optimize adds later rows to it. */
const AWAIT_INDEX = `script awaitIndex
make: create collection items {
    primary id
    field id type int
    vector-field v type float_vector dim 2 metric cosine {
        vector-index vectorIndex family hnsw
    }
}
fill: insert into items values [ { id: 1, v: [1.0, 0.0] }, { id: 2, v: [0.0, 1.0] } ]
coverage: await-index vectorIndex until ready timeout 5
`;

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("await-index: returns for rows written after the index, and reports them as unindexed", async () => {
    const connection = await vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "await-index")}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const results = await (await (await connection.prepare(AWAIT_INDEX)).execute()).results();
      const ready = results.find((r) => r.label === "coverage");
      assert.deepEqual(ready?.kind === "VALUE" ? ready.value : null, { index: "vectorIndex", indexed_rows: 0, unindexed_rows: 2 });
    } finally {
      await connection.close();
    }
  });

  test("connect: unknown options are VN000", async () => {
    await assert.rejects(vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "x")}`, { driver, options: { unknown: 1 } }), { code: "VN000" });
  });

  test("execute: lancedb_demo end to end; close() closes the owned connection", async () => {
    const connection = await vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "demo")}`, { driver, toolchain: { jar: JAR as string } });
    const client = connection.unwrap<{ isOpen(): boolean }>();
    const prepared = await connection.prepare(sample("lancedb_demo"));
    const results = await (await prepared.execute()).results();
    const byLabel = new Map(results.map((r) => [r.label, r]));
    const similar = byLabel.get("similar");
    assert.equal(similar?.kind, "ROWS");
    if (similar?.kind === "ROWS") assert.deepEqual((await similar.rows.fetchAll()).map((h) => h.key), [1, 2, 4]);
    const remaining = byLabel.get("remaining");
    assert.equal(remaining?.kind === "VALUE" ? remaining.value : null, 3);
    assert.equal(await connection.isValid(), true);
    await connection.close();
    assert.equal(client.isOpen(), false);
  });

  test("wrap: over the application's connection, which stays open after close()", async () => {
    const client = await lancedb.connect(join(FOLDER, "wrapped"));
    try {
      await assert.rejects(vdbc.wrap({}, "lancedb", { driver }), { code: "VN004" });
      const connection = await vdbc.wrap(client, "lancedb", { driver });
      assert.equal(connection.unwrap(), client);
      const prepared = await connection.prepare(sample("lancedb_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      await prepared.execute("seed");
      await connection.close();
      assert.equal(client.isOpen(), true);
      assert.deepEqual(await client.tableNames(), ["products"]);
    } finally {
      client.close();
    }
  });
});

const FUZZY = `script fuzzyText
targets [ lancedb ]
create collection items {
    primary id
    field id type int
    field title type varchar full-text
    vector-field v type float_vector dim 2 metric cosine
}
early: insert into items values [ { id: 1, title: "wireless headphones", v: [1.0, 0.0] } ]
compact items
near: search in items top 5 query text "wirless" text-query fuzzy fields [title] fuzziness "2" output [id]
late: insert into items values [ { id: 2, title: "wireless speaker", v: [0.0, 1.0] } ]
`;

describe("Fuzzy matching", { skip: NEEDS_JAR }, () => {
  test("is refused while the full-text index lacks rows (note 12)", async () => {
    const connection = await vdbc.connect(`vecdsl:lancedb:${join(FOLDER, "fuzzy")}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(FUZZY);
      await (await prepared.execute()).results();
      await assert.rejects(prepared.execute("near"), /'compact items' adds them/);
    } finally {
      await connection.close();
    }
  });
});
