// Unit tests of the generated runtime's deployment path (D39) against a small fake node of this file: the config
// server's deploy API (prepareandactivate with a stored zip, application listing and removal, the content API, serviceconverge)
// and the container's status page, query API and document lookup, as the Python driver's tests/fake_vespa.py answers them.
// The fake rejects a deployment that removes a schema without the schema-removal override (as Vespa does), can answer the next
// deployment with configChangeActions, and models what a node does: the types of a removed application stay on the
// content node, and a type deployed again with other fields answers a filter with HTTP 500 "attribute not found".
import assert from "node:assert/strict";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { after, before, beforeEach, describe, test } from "node:test";
import { runtime } from "@vecdsl/driver-vespa";

const INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default";
const APPLICATION = "/application/v2/tenant/default/application/default";
const DEPLOY = "/application/v2/tenant/default/prepareandactivate";

const node = {
  files: null as Record<string, string> | null,
  session: 1,
  requests: [] as [string, string][],
  changeActions: null as unknown,
  kept: {} as Record<string, string>,
  stale: new Set<string>(),
};
let CONFIG = "";
let QUERY = "";
let config: Server;
let container: Server;

function types(): string[] {
  return Object.keys(node.files ?? {}).filter((n) => n.startsWith("schemas/") && n.endsWith(".sd")).map((n) => n.slice(8, -3)).sort();
}
function count(method: string, path: string): number {
  return node.requests.filter(([m, p]) => m === method && p === path).length;
}
function deployments(): number {
  return count("POST", DEPLOY) + count("DELETE", APPLICATION);
}
/** The entries of a zip archive whose entries are stored (the runtime's zip()). */
function unzip(data: Buffer): Record<string, string> {
  const files: Record<string, string> = {};
  let at = 0;
  while (data.readUInt32LE(at) === 0x04034b50) {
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
function serve(handle: (method: string, path: string, body: Buffer, response: ServerResponse) => void): Server {
  return createServer((request: IncomingMessage, response: ServerResponse) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      const path = (request.url ?? "/").split("?")[0] as string;
      node.requests.push([request.method ?? "", path]);
      handle(request.method ?? "", path, Buffer.concat(chunks), response);
    });
  });
}
async function listen(server: Server): Promise<string> {
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return `http://127.0.0.1:${(server.address() as { port: number }).port}`;
}

before(async () => {
  config = serve((method, path, body, response) => {
    if (path === "/application/v2/tenant/default/application/") {
      return answer(response, 200, node.files === null ? [] : [`${CONFIG}${APPLICATION}`]);
    }
    if (path === DEPLOY && method === "POST") {
      const files = unzip(body);
      const next = new Set(Object.keys(files).filter((n) => n.startsWith("schemas/")).map((n) => n.slice(8, -3)));
      const removed = types().filter((t) => !next.has(t));
      if (removed.length > 0 && !(files["validation-overrides.xml"] ?? "").includes("schema-removal")) {
        return answer(response, 400, { "error-code": "INVALID_APPLICATION_PACKAGE", message: `Invalid application: schema-removal: ${removed}` });
      }
      node.files = files;
      for (const name of types()) {
        const kept = node.kept[name];
        delete node.kept[name];
        if (kept !== undefined && kept !== files[`schemas/${name}.sd`]) node.stale.add(name);
      }
      node.session += 1;
      const result: Record<string, unknown> = { "session-id": String(node.session), message: "activated" };
      if (node.changeActions !== null) {
        result["configChangeActions"] = node.changeActions;
        node.changeActions = null;
      }
      return answer(response, 200, result);
    }
    if (path === APPLICATION && method === "DELETE") {
      for (const name of types()) node.kept[name] = (node.files ?? {})[`schemas/${name}.sd`] as string;
      node.files = null;
      node.stale.clear();
      return answer(response, 200, { message: "deleted" });
    }
    if (path === APPLICATION) return answer(response, 200, { generation: node.session });
    if (path === INSTANCE + "/serviceconverge") {
      return answer(response, 200, { converged: true, currentGeneration: node.session, wantedGeneration: node.session });
    }
    if (path === INSTANCE + "/content/schemas/") {
      if (node.files === null) return answer(response, 404, { "error-code": "NOT_FOUND" });
      return answer(response, 200, types().map((t) => `${CONFIG}${INSTANCE}/content/schemas/${t}.sd`));
    }
    const file = path.startsWith(INSTANCE + "/content/") ? path.slice(INSTANCE.length + 9) : "";
    if (node.files !== null && file in node.files) return answer(response, 200, node.files[file] as string, "text/plain");
    return answer(response, 404, { "error-code": "NOT_FOUND", message: `no ${method} ${path}` });
  });
  container = serve((method, path, body, response) => {
    if (node.files === null) return answer(response, 503, { message: "no application" });
    if (path === "/status.html") return answer(response, 200, "<title>OK</title>", "text/html");
    if (path === "/search/") {
      const yql = String((JSON.parse(body.toString("utf8") || "{}") as { yql?: string }).yql ?? "");
      const type = /from (\w+)/.exec(yql)?.[1] ?? "";
      if (node.stale.has(type) && !yql.includes(" where true")) {
        return answer(response, 500, { root: { errors: [{ code: 0, summary: "Internal server error.", message: "attribute not found: title" }] } });
      }
      if (!types().includes(type)) {
        return answer(response, 400, { root: { errors: [{ code: 4, message: `Could not find document type '${type}'` }] } });
      }
      return answer(response, 200, { root: { fields: { totalCount: 0 }, coverage: { full: true } } });
    }
    if (/^\/document\/v1\/vecdsl\/\w+\/docid\/?$/.test(path) && method === "DELETE") return answer(response, 200, { pathId: path });
    if (path.startsWith("/document/v1/")) return answer(response, 404, { id: path });
    return answer(response, 404, { message: `no ${method} ${path}` });
  });
  CONFIG = await listen(config);
  QUERY = await listen(container);
});
beforeEach(() => {
  node.files = null;
  node.session = 1;
  node.requests.length = 0;
  node.changeActions = null;
  node.kept = {};
  node.stale.clear();
});
after(async () => {
  await new Promise<void>((done) => config.close(() => done()));
  await new Promise<void>((done) => container.close(() => done()));
});

const services = (...names: string[]): string => '<services version="1.0">\n    <content id="vecdsl" version="1.0">\n        <documents>\n'
  + names.map((n) => `            <document type="${n}" mode="index"/>\n`).join("") + "        </documents>\n    </content>\n</services>\n";
const ITEMS = "schema items {\n    document items {\n        field id type int {\n            indexing: attribute | summary\n        }\n    }\n}\n";
const PACKAGE = { "services.xml": services("items"), "schemas/items.sd": ITEMS };
const WIDER = { ...PACKAGE, "schemas/items.sd": ITEMS.replace("    }\n}\n",
  "        field title type string {\n            indexing: attribute | summary\n        }\n    }\n}\n") };
const OVERRIDE = '<validation-overrides><allow until="{{until}}">schema-removal</allow></validation-overrides>';
type Rt = Record<string, (...args: never[]) => Promise<unknown>> & { Client: new (...a: unknown[]) => unknown; VespaError: new (...a: never[]) => Error; PARKED: string };
const rt = (): Rt => runtime() as unknown as Rt;
const client = (): unknown => new (rt().Client)(QUERY, CONFIG, undefined, 30);
const deploy = (c: unknown, args: Record<string, unknown>): Promise<unknown> => (rt().deploy as unknown as (c: unknown, a: unknown) => Promise<unknown>)(c, args);
const query = (c: unknown, yql: string): Promise<unknown> => (rt().count as unknown as (c: unknown, a: unknown) => Promise<unknown>)(c, { body: { yql }, texts: { t: "x" } });

describe("D39: the deployment path of the generated runtime", () => {
  test("deploy only when the package changes", async () => {
    const c = client();
    await deploy(c, { files: PACKAGE, created: ["items"] });
    assert.equal(deployments(), 1);
    await deploy(c, { files: PACKAGE, created: ["items"], skip_existing: true });
    await deploy(c, { files: PACKAGE });
    await deploy(c, { files: PACKAGE, overrides: OVERRIDE });
    assert.equal(deployments(), 1, "an unchanged package deploys nothing");
    assert.ok(count("GET", "/status.html") >= 3, "the unchanged path still waits until the node serves (D26)");
    await deploy(c, { files: WIDER });
    assert.equal(deployments(), 2);
    await deploy(c, { files: WIDER });
    assert.equal(deployments(), 2);
    await deploy(c, { files: { ...WIDER, "services.xml": services("items", "more"), "schemas/more.sd": "schema more {\n    document more {\n    }\n}\n" } });
    assert.deepEqual([deployments(), types()], [3, ["items", "more"]]);
    await deploy(c, { files: WIDER, dropped: ["more"], overrides: OVERRIDE });
    assert.deepEqual([deployments(), types()], [4, ["items"]]);
  });

  test("a drop of the last collection parks the application; the TCK's reset still removes it", async () => {
    const c = client();
    await deploy(c, { files: PACKAGE, created: ["items"] });
    await deploy(c, { files: {}, dropped: ["items"] });
    assert.deepEqual(types(), [rt().PARKED]);
    assert.match(node.files?.["services.xml"] ?? "", /type="vecdsl_parked"/);
    assert.equal(count("DELETE", APPLICATION), 0);
    await assert.rejects((rt().requireCollection as unknown as (c: unknown, a: unknown) => Promise<unknown>)(c, { document_type: "items" }),
      /collection items does not exist/);
    const before = deployments();
    await deploy(c, { files: {}, dropped: ["items"], ignore_missing: true });
    assert.equal(deployments(), before, "drop if-exists on a parked node changes nothing");
    await deploy(c, { files: WIDER, created: ["items"] });
    assert.deepEqual(types(), ["items"]);
    assert.match(node.files?.["validation-overrides.xml"] ?? "", /schema-removal/);
    await query(c, "select * from items where title contains @t");
    await deploy(c, { files: {} });
    assert.deepEqual([node.files, count("DELETE", APPLICATION)], [null, 1]);
  });

  test("a config change that leaves documents unusable fails the statement", async () => {
    const c = client();
    await deploy(c, { files: PACKAGE, created: ["items"] });
    node.changeActions = { restart: [{ clusterName: "vecdsl", messages: ["Document type 'items': Field 'id' changed: add fast-search attribute"] }] };
    await deploy(c, { files: WIDER });
    node.changeActions = { restart: [{ clusterName: "vecdsl", messages: ["Document type 'items': Field 'title' changed: add attribute aspect"] }] };
    await assert.rejects(deploy(c, { files: PACKAGE }), (error: Error) => error instanceof rt().VespaError
      && /D39/.test(error.message) && error.message.includes("restart: Document type 'items': Field 'title' changed: add attribute aspect"));
    node.changeActions = { refeed: [{ name: "field-type-change", documentType: "items", messages: ["Field 'id' changed: data type: 'int' -> 'long'"] }] };
    await assert.rejects(deploy(c, { files: WIDER }), /refeed: Field 'id' changed/);
  });

  test("a missing attribute at query time is explained after a reset", async () => {
    const c = client();
    await deploy(c, { files: PACKAGE, created: ["items"] });
    await deploy(c, { files: {} });
    await deploy(c, { files: WIDER, created: ["items"] });
    await assert.rejects(query(c, "select * from items where title contains @t"), (error: Error & { status?: number }) =>
      error.status === 500 && error.message.includes("attribute not found: title") && error.message.includes("restart the Vespa node"));
  });
});
