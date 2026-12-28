// Unit tests of the companions of quantized fields in the generated runtime (MAPPING.md note 46): the
// companion values on the shared vector (the same assertions as the Python and Java tests), the companion written beside the
// vector by a write and an update, and the query tensor a search derives from query(vecdsl_q) when its YQL names it. Against a
// small fake container of this file (document/v1 and /search/; a write needs no deployment).
import assert from "node:assert/strict";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { after, before, describe, test } from "node:test";
import { runtime } from "@vecdsl/driver-vespa";

const node = { documents: new Map<string, Record<string, unknown>>(), queries: [] as Record<string, unknown>[] };
let container: Server;
let URL_ = "";

function read(request: IncomingMessage): Promise<string> {
  return new Promise((done) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => done(Buffer.concat(chunks).toString("utf8")));
  });
}
function answer(response: ServerResponse, status: number, body: unknown): void {
  const text = JSON.stringify(body);
  response.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text) });
  response.end(text);
}

before(async () => {
  container = createServer((request, response) => {
    void read(request).then((text) => {
      const path = new URL(request.url ?? "/", "http://x").pathname;
      const body = text ? (JSON.parse(text) as Record<string, unknown>) : {};
      if (path === "/search/") {
        node.queries.push(body);
        answer(response, 200, { root: { fields: { totalCount: 0 }, children: [] } });
        return;
      }
      const match = /^\/document\/v1\/vecdsl\/(\w+)\/docid\/(.+)$/.exec(path);
      if (match === null) {
        answer(response, 404, { message: `no route ${path}` });
        return;
      }
      const key = `${match[1]}::${decodeURIComponent(match[2])}`;
      const fields = (body["fields"] ?? {}) as Record<string, unknown>;
      if (request.method === "GET") {
        const found = node.documents.get(key);
        answer(response, found === undefined ? 404 : 200, found === undefined ? { message: "not found" } : { fields: found });
      } else if (request.method === "POST") {
        node.documents.set(key, fields);
        answer(response, 200, {});
      } else if (request.method === "PUT") {
        const stored = node.documents.get(key) ?? {};
        for (const [name, change] of Object.entries(fields)) {
          stored[name] = (change as { assign?: unknown }).assign;
        }
        node.documents.set(key, stored);
        answer(response, 200, {});
      } else {
        answer(response, 404, { message: "no route" });
      }
    });
  });
  await new Promise<void>((done) => container.listen(0, "127.0.0.1", () => done()));
  const address = container.address();
  URL_ = `http://127.0.0.1:${typeof address === "object" && address !== null ? address.port : 0}`;
});
after(async () => {
  await new Promise<void>((done) => container.close(() => done()));
});

type Rt = Record<string, (...args: never[]) => unknown>;
const rt = (): Rt => runtime() as unknown as Rt;
const call = (name: string, ...args: unknown[]): unknown => (rt()[name] as unknown as (...a: unknown[]) => unknown)(...args);
const VECTOR = [0.9, 0.1, 0.3, -0.2, 0.5, -0.4, 0.1, 0.7, -0.05, 0.0, 0.25, -1.0, 0.5, 0.5, -0.5, 0.125];

describe("companions of quantized fields", () => {
  test("companion values on the shared vector: packed sign bits, int8 scaled to 127, bfloat16 values as written", () => {
    assert.deepEqual(call("companionValue", VECTOR, "bits"), [-21, 45]);
    assert.deepEqual(call("companionValue", VECTOR, "byte"), [114, 13, 38, -25, 64, -51, 13, 89, -6, 0, 32, -127, 64, 64, -64, 16]);
    assert.deepEqual(call("companionValue", VECTOR, "half"), VECTOR);
    assert.deepEqual(call("companionValue", [0, 0], "byte"), [0, 0]);
    assert.throws(() => call("companionValue", [1], "pq"), /unknown companion form/);
  });

  test("a write and an update set the companion; a search sends the query tensor its YQL names", async () => {
    const client = await call("connect", { url: URL_, configUrl: URL_ });
    const companions = { vecdsl_byte_v: ["v", "byte"], vecdsl_half_w: ["w", "half"] };
    await call("write", client, { document_type: "items", key: "id", records: [{ id: 1, v: VECTOR, w: [0.5, 0.25] }], policy: "replace",
      counter: "upsert_count", vectors: { v: 16, w: 2 }, companions });
    let stored = node.documents.get("items::1") ?? {};
    assert.deepEqual([stored["vecdsl_byte_v"], stored["vecdsl_half_w"]], [call("companionValue", VECTOR, "byte"), [0.5, 0.25]]);
    await call("update", client, { document_type: "items", key: "id", ids: [1], set: { v: Array(16).fill(1) }, clear: ["w"],
      vectors: { v: 16, w: 2 }, companions });
    stored = node.documents.get("items::1") ?? {};
    assert.deepEqual([stored["vecdsl_byte_v"], stored["vecdsl_half_w"]], [Array(16).fill(127), null]);
    const body = { yql: "select * from items where ({targetHits: 2}nearestNeighbor(vecdsl_bits_v, vecdsl_qb))", hits: 1,
      input: { "query(vecdsl_q)": VECTOR } };
    await call("search", client, { body, key: "id", output: ["title"], metric: "cosine", feature: "vecdsl_distance" });
    assert.deepEqual(node.queries.at(-1)?.["input"], { "query(vecdsl_q)": VECTOR, "query(vecdsl_qb)": [-21, 45] });
    const plain = { yql: "select * from items where ({targetHits: 2}nearestNeighbor(v, vecdsl_q))", hits: 1, input: { "query(vecdsl_q)": VECTOR } };
    await call("search", client, { body: plain, key: "id", output: ["title"], metric: "cosine", feature: "distance(field,v)" });
    assert.deepEqual(node.queries.at(-1)?.["input"], { "query(vecdsl_q)": VECTOR });
  });
});
