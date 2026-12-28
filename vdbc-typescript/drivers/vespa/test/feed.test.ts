// Unit tests of the bulk feed of the generated runtime: a bulk import keeps FEED_WINDOW
// documents in flight (W6), the first failed document in file order is the one reported, and close() of the client stops a feed
// that still runs, also one the core abandoned at its deadline (W7). Against a small fake node of this file: the config server's
// deploy API as deploy.test.ts answers it, the container's status page and document/v1 with a write latency (`delay`).
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, before, beforeEach, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { driver, runtime } from "@vecdsl/driver-vespa";

const ROOT = resolve(fileURLToPath(new URL("../..", import.meta.url)), "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const NEEDS_JAR = existsSync(candidate) ? false : "the toolchain jar is needed: set VECDSL_CLI_JAR";
const INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default";
const APPLICATION = "/application/v2/tenant/default/application/default";

const node = {
  files: null as Record<string, string> | null,
  session: 1,
  documents: new Map<string, unknown>(),
  posts: [] as string[],
  fail: new Map<string, number>(),
  delay: 0,
  inflight: 0,
  peak: 0,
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
    request.on("end", () => void handle(request.method ?? "", (request.url ?? "/").split("?")[0] as string, Buffer.concat(chunks), response));
  });
}
async function listen(server: Server): Promise<string> {
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return `http://127.0.0.1:${(server.address() as { port: number }).port}`;
}

before(async () => {
  config = serve((method, path, body, response) => {
    if (path === "/state/v1/health") return answer(response, 200, { status: { code: "up" } });
    if (path === "/ApplicationStatus") return answer(response, 200, { application: { vespa: { version: "8.781.11" } } });
    if (path === "/application/v2/tenant/default/application/") return answer(response, 200, node.files === null ? [] : [`${CONFIG}${APPLICATION}`]);
    if (path === "/application/v2/tenant/default/prepareandactivate" && method === "POST") {
      node.files = unzip(body);
      node.session += 1;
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
  container = serve(async (method, path, body, response) => {
    if (node.files === null) return answer(response, 503, { message: "no application" });
    if (path === "/status.html") return answer(response, 200, "<title>OK</title>", "text/html");
    if (path === "/search/") return answer(response, 200, { root: { fields: { totalCount: 0 }, coverage: { full: true } } });
    if (/^\/document\/v1\/vecdsl\/\w+\/docid\/?$/.test(path) && method === "DELETE") return answer(response, 200, { pathId: path });
    const one = /^\/document\/v1\/vecdsl\/(\w+)\/docid\/(.+)$/.exec(path);
    if (one !== null) {
      node.inflight += 1;
      node.peak = Math.max(node.peak, node.inflight);
      await new Promise((done) => setTimeout(done, node.delay));
      node.inflight -= 1;
      const key = `${one[1]}::${one[2]}`;
      if (method === "GET") return node.documents.has(key) ? answer(response, 200, { fields: node.documents.get(key) }) : answer(response, 404, { id: key });
      if (method === "POST") {
        node.posts.push(one[2] as string);
        const failing = node.fail.get(one[2] as string);
        if (failing !== undefined) return answer(response, failing, { message: "disk full" });
        node.documents.set(key, (JSON.parse(body.toString("utf8")) as { fields: unknown }).fields);
        return answer(response, 200, { id: key });
      }
    }
    return answer(response, 404, { message: `no ${method} ${path}` });
  });
  CONFIG = await listen(config);
  QUERY = await listen(container);
});
beforeEach(() => {
  node.files = { "services.xml": '<services version="1.0"><content id="vecdsl" version="1.0"/></services>', "schemas/items.sd": "schema items { }" };
  node.documents.clear();
  node.posts.length = 0;
  node.fail.clear();
  node.delay = 0;
  node.peak = 0;
});
after(async () => {
  await BRIDGE.shutdown();
  await new Promise<void>((done) => config.close(() => done()));
  await new Promise<void>((done) => container.close(() => done()));
});

type Rt = Record<string, (...args: never[]) => Promise<unknown>> & { Client: new (...a: unknown[]) => { close(): Promise<void> }; FEED_WINDOW: number };
const rt = (): Rt => runtime() as unknown as Rt;
const call = (name: string, c: unknown, args: Record<string, unknown>): Promise<unknown> =>
  (rt()[name] as unknown as (c: unknown, a: unknown) => Promise<unknown>)(c, args);
function rows(count: number): string {
  const file = join(mkdtempSync(join(tmpdir(), "vecdsl-feed-")), "rows.jsonl");
  writeFileSync(file, Array.from({ length: count }, (_, n) => `{"id": ${n + 1}}\n`).join(""), "utf8");
  return file.replace(/\\/g, "/");
}
const sleep = (ms: number): Promise<void> => new Promise((done) => setTimeout(done, ms));

describe("the bulk feed of the generated runtime", () => {
  test("W6: a bulk import keeps FEED_WINDOW documents in flight; an insert writes one by one", async () => {
    node.delay = 10;
    const c = new (rt().Client)(QUERY, CONFIG, undefined, 30);
    const counts = await call("importFile", c, { location: rows(400), document_type: "items", key: "id", policy: "error", counter: "insert_count" });
    assert.deepEqual([counts, node.documents.size], [{ insert_count: 400 }, 400]);
    assert.ok(node.peak > 1 && node.peak <= rt().FEED_WINDOW, `peak ${node.peak}`);
    node.peak = 0;
    await call("write", c, { records: [{ id: 1000 }, { id: 1001 }], document_type: "items", key: "id", policy: "error", counter: "insert_count" });
    assert.equal(node.peak, 1);
  });

  test("W6: the first failed document in file order is reported; nothing is sent after it beyond the window", async () => {
    node.delay = 5;
    node.fail.set("50", 500);
    const c = new (rt().Client)(QUERY, CONFIG, undefined, 30);
    await assert.rejects(call("importFile", c, { location: rows(400), document_type: "items", key: "id", policy: "replace", counter: "upsert_count" }),
      (error: Error & { status?: number }) => error.status === 500 && error.message.includes("writing document 50 failed with HTTP 500: disk full"));
    assert.equal(node.posts.filter((key) => key === "50").length, 1);
    assert.ok(node.documents.size < 50 + 2 * rt().FEED_WINDOW, `documents ${node.documents.size}`);
  });

  test("W7: close() of the client stops a running feed; nothing is written after close() returns", async () => {
    node.delay = 10;
    const c = new (rt().Client)(QUERY, CONFIG, undefined, 30);
    const feed = call("importFile", c, { location: rows(5000), document_type: "items", key: "id", policy: "replace", counter: "upsert_count" })
      .then((value) => value, (error: Error) => error);
    while (node.documents.size < 200) await sleep(10);
    await c.close();
    const afterClose = node.documents.size;
    const outcome = await feed;
    await sleep(500);
    assert.ok(String(outcome).includes("closed while the feed ran"), String(outcome));
    assert.ok(node.documents.size === afterClose && afterClose < 5000, `${afterClose} then ${node.documents.size}`);
  });

  test("W7: a bulk import abandoned at deadline.statementMs (VT000) stops when the connection closes", { skip: NEEDS_JAR }, async () => {
    node.files = null;
    node.delay = 10;
    const text = "script slow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n    primary id\n"
      + `    field id type int\n} if-not-exists\n\nbulkLoad: bulk-import into items from "file://${rows(20000)}" on-conflict update\n`;
    const connection = await vdbc.connect(`vecdsl:vespa:${QUERY}`, { driver, options: { configUrl: CONFIG, "deadline.statementMs": 3000 }, env: () => undefined });
    try {
      const prepared = await connection.prepare(text);
      await assert.rejects(prepared.execute(), (error: vdbc.ExecutionError) => error.code === "VT000" && error.failedLabel === "bulkLoad");
    } finally {
      await connection.close();
    }
    const afterClose = node.documents.size;
    await sleep(1000);
    assert.ok(afterClose > 0 && node.documents.size === afterClose && afterClose < 20000, `${afterClose} then ${node.documents.size}`);
  });
});
