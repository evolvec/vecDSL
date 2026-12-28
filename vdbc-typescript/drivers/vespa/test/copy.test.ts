// Unit tests (MAPPING.md notes 47 and 48): prefetch stages with pgvector's semantics, whose
// results equal LanceDB's recording of vectorStaged and vectorNested (lancedb_coverage), and the copy behind clone, alter rename and
// rename-field: the package deployed first, the source visited one page at a time, the copy verified by count before anything is
// removed, a failure naming the partial target. Against a small fake node of this file (the deploy API as feed.test.ts answers it,
// document/v1 with visits, and the subset of YQL these statements send).
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { join, resolve } from "node:path";
import { after, before, beforeEach, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { runtime } from "@vecdsl/driver-vespa";

const ROOT = resolve(fileURLToPath(new URL("../..", import.meta.url)), "../../..");
const RECORDING = join(ROOT, "vdbc-tck", "expected", "lancedb_coverage", "lancedb", "results.json");
const INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default";
const APPLICATION = "/application/v2/tenant/default/application/default";

const node = {
  files: null as Record<string, string> | null,
  session: 1,
  documents: new Map<string, unknown>(),
  posts: [] as string[],
  fail: new Map<string, number>(),
  refuse: null as string | null,
  visits: 0,
  queries: [] as Array<Record<string, unknown>>,
  deployments: 0,
};
let config: Server;
let container: Server;
let CONFIG = "";
let QUERY = "";

function types(): string[] {
  return Object.keys(node.files ?? {}).filter((n) => n.startsWith("schemas/") && n.endsWith(".sd")).map((n) => n.slice(8, -3)).sort();
}
function unzip(data: Buffer): Record<string, string> {
  const files: Record<string, string> = {};
  let at = 0;
  while (at + 4 <= data.length && data.readUInt32LE(at) === 0x04034b50) {
    const size = data.readUInt32LE(at + 18);
    const nameLength = data.readUInt16LE(at + 26);
    const extra = data.readUInt16LE(at + 28);
    const name = data.subarray(at + 30, at + 30 + nameLength).toString("utf8");
    const start = at + 30 + nameLength + extra;
    files[name] = data.subarray(start, start + size).toString("utf8");
    at = start + size;
  }
  return files;
}
function answer(response: ServerResponse, status: number, body: unknown, type = "application/json"): void {
  response.statusCode = status;
  response.setHeader("content-type", type);
  response.end(typeof body === "string" ? body : JSON.stringify(body));
}
function serve(handle: (method: string, path: string, body: Buffer, response: ServerResponse) => void | Promise<void>): Server {
  return createServer((request: IncomingMessage, response: ServerResponse) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => void handle(request.method ?? "", request.url ?? "/", Buffer.concat(chunks), response));
  });
}
async function listen(server: Server): Promise<string> {
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return `http://127.0.0.1:${(server.address() as { port: number }).port}`;
}


type Doc = Record<string, unknown>;

function split(text: string, word: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let start = 0;
  for (let index = 0; index < text.length; index += 1) {
    const character = text.charAt(index);
    if ("({".includes(character)) depth += 1;
    else if (")}".includes(character)) depth -= 1;
    else if (depth === 0 && text.startsWith(word, index)) {
      parts.push(text.slice(start, index));
      index += word.length - 1;
      start = index + 1;
    }
  }
  return [...parts, text.slice(start)];
}
function bare(term: string): string {
  let text = term.trim();
  while (text.startsWith("(") && text.endsWith(")") && split(text.slice(1, -1), "\u0000").length === 1 && balanced(text.slice(1, -1))) text = text.slice(1, -1).trim();
  return text;
}
function balanced(text: string): boolean {
  let depth = 0;
  for (const character of text) {
    depth += character === "(" ? 1 : character === ")" ? -1 : 0;
    if (depth < 0) return false;
  }
  return depth === 0;
}
function matches(fields: Doc, term: string, request: Doc): boolean {
  const text = bare(term);
  if (text === "true") return true;
  if (split(text, " and ").length > 1) return split(text, " and ").every((part) => matches(fields, part, request));
  if (split(text, " or ").length > 1) return split(text, " or ").some((part) => matches(fields, part, request));
  const test = /^(\w+) (=|contains) @(\w+)$/.exec(text);
  if (test === null) return true;
  const stored = fields[test[1] as string];
  const wanted = request[test[3] as string];
  return stored !== undefined && stored !== null && (test[2] === "contains" ? String(stored) === String(wanted) : Number(stored) === Number(wanted));
}
function evaluated(request: Doc): unknown {
  const yql = String(request.yql);
  const type = (/from (\w+)/.exec(yql) as RegExpExecArray)[1] as string;
  const where = yql.slice(yql.indexOf(" where ") + 7);
  const documents = [...node.documents.entries()].filter(([key]) => key.startsWith(type + "::"))
    .map(([key, fields]): [string, Doc] => [key.slice(type.length + 2), fields as Doc]).filter(([, fields]) => matches(fields, where, request));
  const nearest = /\{targetHits: (\d+)[^}]*\}nearestNeighbor\((\w+), vecdsl_q\)/.exec(yql);
  const hits = Number(request.hits ?? 10);
  if (nearest === null) {
    return { root: { fields: { totalCount: documents.length }, children: documents.slice(0, hits).map(([key, fields]) => ({ id: `id:vecdsl:${type}::${key}`, relevance: 0, fields })) } };
  }
  const field = nearest[2] as string;
  const query = (request.input as Record<string, number[]>)["query(vecdsl_q)"] as number[];
  const scored = documents.filter(([, fields]) => Array.isArray(fields[field])).map(([key, fields]): [number, string, Doc] => {
    const vector = fields[field] as number[];
    const dot = vector.reduce((sum, value, index) => sum + value * (query[index] as number), 0);
    const norm = Math.sqrt(vector.reduce((sum, value) => sum + value * value, 0)) * Math.sqrt(query.reduce((sum, value) => sum + value * value, 0));
    return [Math.acos(Math.max(-1, Math.min(1, dot / norm))), key, fields];
  }).sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : 1)).slice(0, Number(nearest[1]));
  return { root: { fields: { totalCount: scored.length }, children: scored.slice(0, hits).map(([distance, key, fields]) => ({
    id: `id:vecdsl:${type}::${key}`, relevance: 1 / (1 + distance), fields: { ...fields, matchfeatures: { [`distance(field,${field})`]: distance } } })) } };
}

before(async () => {
  config = serve((method, path, body, response) => {
    const query = new URLSearchParams(path.split("?")[1] ?? "");
    path = path.split("?")[0] as string;
    void query;
    if (path === "/state/v1/health") return answer(response, 200, { status: { code: "up" } });
    if (path === "/ApplicationStatus") return answer(response, 200, { application: { vespa: { version: "8.781.11" } } });
    if (path === "/application/v2/tenant/default/application/") return answer(response, 200, node.files === null ? [] : [`${CONFIG}${APPLICATION}`]);
    if (path === "/application/v2/tenant/default/prepareandactivate" && method === "POST") {
      const files = unzip(body);
      if (node.refuse !== null) return answer(response, 400, { "error-code": "INVALID_APPLICATION_PACKAGE", message: "Invalid application: " + node.refuse });
      node.files = files;
      node.session += 1;
      node.deployments += 1;
      return answer(response, 200, { "session-id": String(node.session), message: "activated" });
    }
    if (path === APPLICATION && method === "DELETE") {
      node.files = null;
      return answer(response, 200, { message: "deleted" });
    }
    if (path === APPLICATION) return answer(response, 200, { generation: node.session });
    if (path === INSTANCE + "/serviceconverge") return answer(response, 200, { converged: true, currentGeneration: node.session, wantedGeneration: node.session });
    if (path === INSTANCE + "/content/schemas/") {
      if (node.files === null) return answer(response, 404, { "error-code": "NOT_FOUND" });
      return answer(response, 200, types().map((t) => `${CONFIG}${INSTANCE}/content/schemas/${t}.sd`));
    }
    const file = path.startsWith(INSTANCE + "/content/") ? path.slice(INSTANCE.length + 9) : "";
    if (node.files !== null && file in node.files) return answer(response, 200, node.files[file] as string, "text/plain");
    return answer(response, 404, { "error-code": "NOT_FOUND", message: `no ${method} ${path}` });
  });
  container = serve(async (method, address, body, response) => {
    const path = address.split("?")[0] as string;
    const query = new URLSearchParams(address.split("?")[1] ?? "");
    if (node.files === null) return answer(response, 503, { message: "no application" });
    if (path === "/status.html") return answer(response, 200, "<title>OK</title>", "text/html");
    if (path === "/search/") {
      const request = JSON.parse(body.toString("utf8")) as Doc;
      node.queries.push(request);
      return answer(response, 200, evaluated(request));
    }
    const whole = /^\/document\/v1\/vecdsl\/(\w+)\/docid\/?$/.exec(path);
    if (whole !== null && method === "GET") {
      node.visits += 1;
      const keys = [...node.documents.keys()].filter((key) => key.startsWith(whole[1] + "::")).sort();
      const start = Number(query.get("continuation") ?? "0");
      const size = Number(query.get("wantedDocumentCount") ?? "1000");
      const page = keys.slice(start, start + size).map((key) => ({ id: `id:vecdsl:${key}`, fields: { ...(node.documents.get(key) as Doc) } }));
      return answer(response, 200, start + size < keys.length ? { documents: page, continuation: String(start + size) } : { documents: page });
    }
    if (whole !== null && method === "DELETE") {
      for (const key of [...node.documents.keys()].filter((name) => name.startsWith(whole[1] + "::"))) node.documents.delete(key);
      return answer(response, 200, { pathId: path });
    }
    const one = /^\/document\/v1\/vecdsl\/(\w+)\/docid\/(.+)$/.exec(path);
    if (one !== null) {
      const key = `${one[1]}::${one[2]}`;
      const failing = node.fail.get(key);
      if (failing !== undefined) return answer(response, failing, { message: "insufficient storage" });
      if (method === "GET") return node.documents.has(key) ? answer(response, 200, { fields: node.documents.get(key) }) : answer(response, 404, { id: key });
      if (method === "POST") {
        node.documents.set(key, (JSON.parse(body.toString("utf8")) as { fields: Doc }).fields);
        return answer(response, 200, { id: key });
      }
      if (method === "PUT") {
        if (!node.documents.has(key)) return answer(response, 412, { message: "condition not met" });
        const stored = node.documents.get(key) as Doc;
        for (const [name, change] of Object.entries((JSON.parse(body.toString("utf8")) as { fields: Record<string, { assign: unknown }> }).fields)) stored[name] = change.assign;
        return answer(response, 200, { id: key });
      }
    }
    return answer(response, 404, { message: `no ${method} ${path}` });
  });
  CONFIG = await listen(config);
  QUERY = await listen(container);
});

const SERVICES = (types: string[]): string => `<services version="1.0"><content id="vecdsl" version="1.0"><documents>${types.map((t) => `<document type="${t}" mode="index"/>`).join("")}</documents></content></services>`;
const SCHEMA = (type: string, extra = ""): string => `schema ${type} {\n    document ${type} {\n        field id type int {\n        }\n${extra}    }\n}\n`;
const SHELF = { "services.xml": SERVICES(["shelf"]), "schemas/shelf.sd": SCHEMA("shelf") };
const BOTH = { "services.xml": SERVICES(["shelf", "copy"]), "schemas/shelf.sd": SCHEMA("shelf"), "schemas/copy.sd": SCHEMA("copy") };
const COPY = { "services.xml": SERVICES(["copy"]), "schemas/copy.sd": SCHEMA("copy") };
const KIND = { "services.xml": SERVICES(["shelf"]), "schemas/shelf.sd": SCHEMA("shelf", "        field kind type string {\n        }\n") };
const OVERRIDE = '<validation-overrides><allow until="{{until}}">schema-removal</allow></validation-overrides>';
const RECORDS = [[1, "databases", [0.9, 0.1, 0.0, 0.1]], [2, "databases", [0.8, 0.2, 0.1, 0.0]], [3, "kitchen", [0.0, 0.1, 0.9, 0.3]],
  [4, "databases", [0.5, 0.5, 0.2, 0.1]], [5, "databases", [0.7, 0.3, 0.0, 0.2]], [6, "kitchen", [0.1, 0.0, 0.8, 0.5]]] as const;

beforeEach(() => {
  node.files = { ...SHELF };
  node.documents.clear();
  for (const [id, genre, embedding] of RECORDS) node.documents.set(`shelf::${id}`, { id, genre, embedding: [...embedding] });
  node.fail.clear();
  node.refuse = null;
  node.visits = 0;
  node.queries.length = 0;
  node.deployments = 0;
});
after(async () => {
  await new Promise<void>((done) => config.close(() => done()));
  await new Promise<void>((done) => container.close(() => done()));
});

type Rt = Record<string, (...args: never[]) => Promise<unknown>> & { Client: new (...a: unknown[]) => unknown; STAGED: string };
const rt = (): Rt => runtime() as unknown as Rt;
const call = (name: string, c: unknown, args: Record<string, unknown>): Promise<unknown> =>
  (rt()[name] as unknown as (c: unknown, a: unknown) => Promise<unknown>)(c, args);
const client = (): unknown => new (rt().Client)(QUERY, CONFIG, undefined, 30);
function nearest(limit: number, vector: number[], where = ""): Doc {
  const condition = `({targetHits: ${limit}}nearestNeighbor(embedding, vecdsl_q))`;
  return { yql: `select * from shelf where ${where ? `(${condition} and ${where})` : condition}`, hits: limit, ranking: { profile: "vecdsl_nn_embedding" },
    input: { "query(vecdsl_q)": vector } };
}

describe("prefetch stages", () => {
  test("vectorStaged and vectorNested return LanceDB's recorded keys and scores", { skip: existsSync(RECORDING) ? false : "needs the LanceDB recording" }, async () => {
    const recorded = new Map((JSON.parse(readFileSync(RECORDING, "utf8")) as { statements: Array<{ label: string; rows?: Array<{ key: number; score: string }> }> })
      .statements.map((s) => [s.label, s]));
    const q = [0.9, 0.1, 0.0, 0.1];
    const staged = await call("search", client(), { body: nearest(2, q, rt().STAGED), key: "id", output: [], metric: "cosine", feature: "distance(field,embedding)",
      stages: [{ body: nearest(3, [0.0, 0.1, 0.9, 0.3]) }] }) as Array<{ id: number; score: number }>;
    const nested = await call("search", client(), { body: nearest(2, q, rt().STAGED), key: "id", output: [], metric: "cosine", feature: "distance(field,embedding)",
      stages: [{ body: nearest(3, q, rt().STAGED), stages: [{ body: nearest(5, [0.5, 0.5, 0.2, 0.1], "genre contains @p0"), texts: { p0: "databases" } }] }] }) as Array<{ id: number; score: number }>;
    for (const [label, hits] of [["vectorStaged", staged], ["vectorNested", nested]] as const) {
      assert.deepEqual(hits.map((h) => [h.id, h.score.toFixed(6)]), (recorded.get(label)?.rows ?? []).map((r) => [r.key, r.score]), label);
    }
    assert.ok(String(node.queries.at(-1)?.yql).includes("(id = @vecdsl_k0 or id = @vecdsl_k1 or id = @vecdsl_k2)"));
  });

  test("a stage without records sends no search, and with-total counts 0", async () => {
    const empty = { body: nearest(5, [0.5, 0.5, 0.2, 0.1], "genre contains @p0"), texts: { p0: "poetry" } };
    const result = await call("search", client(), { body: nearest(2, [0.9, 0.1, 0, 0.1], rt().STAGED), key: "id", output: [], metric: "cosine",
      feature: "distance(field,embedding)", stages: [{ body: nearest(3, [0.9, 0.1, 0, 0.1], rt().STAGED), stages: [empty] }],
      total: { body: { yql: `select * from shelf where ${rt().STAGED}`, hits: 0 } } });
    assert.deepEqual([result, node.queries.length], [{ hits: [], total: 0 }, 1]);
  });
});

describe("clone, alter rename and rename-field", () => {
  test("a clone visits, writes and verifies by count, and carries the warning", async () => {
    const result = await call("copy", client(), { what: "clone", source: "shelf", target: "copy", key: "id", files: BOTH, created: true });
    assert.deepEqual(result, { applied: true, copied: 6, warning: "not atomic on Vespa; copies 6 documents" });
    assert.deepEqual([...node.documents.keys()].filter((k) => k.startsWith("copy::")).length, 6);
    assert.deepEqual(node.documents.get("copy::4"), node.documents.get("shelf::4"));
  });

  test("a clone to an existing collection writes nothing", async () => {
    await call("copy", client(), { what: "clone", source: "shelf", target: "copy", key: "id", files: BOTH, created: true });
    await assert.rejects(call("copy", client(), { what: "clone", source: "shelf", target: "copy", key: "id", files: BOTH, created: true }),
      (error: Error) => error.message.startsWith("clone of shelf to copy: collection copy exists already; nothing was copied and shelf is intact"));
    assert.equal(node.visits, 1);
  });

  test("a failed copy names the partial target and the source stays", async () => {
    node.fail.set("copy::4", 507);
    await assert.rejects(call("copy", client(), { what: "rename", source: "shelf", target: "copy", key: "id", files: BOTH, created: true, after: COPY, overrides: OVERRIDE }),
      (error: Error) => /rename of shelf to copy failed after .* the partial collection copy holds the documents written so far/.test(error.message));
    assert.equal([...node.documents.keys()].filter((k) => k.startsWith("shelf::")).length, 6);
    assert.equal(node.deployments, 1);
  });

  test("a rename removes the source only after the count", async () => {
    const result = await call("copy", client(), { what: "rename", source: "shelf", target: "copy", key: "id", files: BOTH, created: true, after: COPY, overrides: OVERRIDE });
    assert.equal((result as { copied: number }).copied, 6);
    assert.deepEqual(Object.keys(node.files ?? {}).filter((n) => n.startsWith("schemas/")), ["schemas/copy.sd"]);
    assert.equal([...node.documents.keys()].filter((k) => k.startsWith("shelf::")).length, 0);
  });

  test("rename-field assigns the new field from the old one where it has a value", async () => {
    delete (node.documents.get("shelf::6") as Doc).genre;
    const result = await call("copy", client(), { what: "rename-field", source: "shelf", target: "shelf", key: "id", files: KIND, fields: { genre: "kind" }, after: KIND });
    assert.deepEqual(result, { applied: true, copied: 6, warning: "not atomic on Vespa; copies 6 documents" });
    assert.equal((node.documents.get("shelf::1") as Doc).kind, "databases");
    assert.equal("kind" in (node.documents.get("shelf::6") as Doc), false);
  });

  test("a package Vespa refuses fails before anything is copied, with the way out", async () => {
    node.refuse = "field-type-change: Field 'kind' changed: data type: 'int' -> 'string'";
    await assert.rejects(call("copy", client(), { what: "rename-field", source: "shelf", target: "shelf", key: "id", files: KIND, fields: { genre: "kind" }, after: KIND }),
      (error: Error) => /^rename-field of shelf: Vespa refuses the application package with the field kind of shelf: .*field-type-change.*Nothing was copied and shelf is intact\. Choose another/.test(error.message));
    assert.equal(node.visits, 0);
  });

  test("a result from a part of the documents is an error", async () => {
    let coverage: Record<string, unknown> = { coverage: 100, full: true };
    const partial = { url: "", stopped: () => false, request: async () => [200, { root: { fields: { totalCount: 7 }, coverage } }] };
    const count = (): Promise<unknown> => call("count", partial as never, { body: { yql: "select * from t where true", hits: 0 } });
    assert.equal(await count(), 7);
    coverage = { coverage: 40, full: false, degraded: { "match-phase": false, timeout: true } };
    await assert.rejects(count(), /Vespa read 40 percent of the documents \(timeout\).*params \{ timeout MILLISECONDS \}/);
  });
});
