// The MongoDB and Vespa branches of the TypeScript adapter's Execute half (TS_DRIVER_MONGODB,
// TS_DRIVER_VESPA): what ./execute.mjs needs for the two vendors beyond its generic checks, in a file of its own as
// the other vendor files, so that execute.mjs gets one hook line per place. The branches are the Python
// adapter's (vdbc-tck/tools/python_adapter.py: OLD_SDK, NO_SDK, the T-REG-2 options, vendor_client, server_options,
// _mongo_call, _vespa_call, named_calls_spi1, check_spi2's function); where TypeScript differs the comment says why.
//
// Both vendors are server targets: a case runs against the run's --url, with the inventory before and the reset after
// by vdbc-tck/tcklib/servers.py (./server_reset.py), which knows MongoDB (databases, collections, views, search
// and ordinary indexes, users, roles) and Vespa (the application a case deployed on an empty node).
import { join } from "node:path";
import { pathToFileURL } from "node:url";

/** The vendors of this file. */
export const VENDORS = ["mongodb", "vespa"];

/** The vendors without a vendor SDK (the Python adapter's NO_SDK): the generated Vespa TypeScript uses Node's fetch. */
export const NO_SDK = ["vespa"];

/** An SDK version outside the driver's range for T-VER-2: the previous minor of mongodb (the generated pin is ~7.9.0;
 * the Python adapter's is pymongo 4.19.0 for >=4.20.0,<4.21). */
export const OLD_SDK = { mongodb: ["mongodb", "7.8.0"] };

/** The T-REG-2 options that name an environment variable (the Python adapter's, servers.py's variable names). */
export const NAMING = {
  mongodb: { passwordEnv: "VECDSL_MONGODB_PASSWORD" },
  vespa: { tokenEnv: "VECDSL_VESPA_TOKEN" },
};

/** The options a fresh connection of the case gets: Vespa's config server from VECDSL_VESPA_CONFIG_URL when it is set,
 * as the Python adapter's server_options (the driver's default is the URL's host with port 19071, the compose file's). */
export function connectOptions(url, options) {
  if (!/^vecdsl:vespa:/.test(url) || !process.env.VECDSL_VESPA_CONFIG_URL) return options;
  return { ...options, options: { configUrl: process.env.VECDSL_VESPA_CONFIG_URL, ...(options.options ?? {}) } };
}

/** The core with a connect() that adds connectOptions to every connection of a case (adapter.mjs: the connect step, a
 * session's implicit connect, Fresh, T-REG-2's named connect), as the Python adapter applies server_options at each of
 * its connects. Without VECDSL_VESPA_CONFIG_URL, or for another vendor, connect() is the core's own. */
export function withServerOptions(vdbc) {
  const connect = vdbc.connect;
  return { ...vdbc, connect: (url, options) => connect(url, connectOptions(String(url), options ?? {})) };
}

const CLOSED = Symbol.for("vecdsl.driver.closed");

/** The Vespa driver module the adapter registered (execute.mjs imports dist/index.js by the same URL, so this is the same
 * module instance and its runtime's Client class is the driver's). */
async function vespaDriver(root) {
  return import(pathToFileURL(join(root, "vdbc-typescript", "drivers", "vespa", "dist", "index.js")).href);
}

/** An application's own client (for wrap), a probe that uses it, and how the application closes it; `require` is the
 * driver folder's (one SDK module instance with the driver's), `part` the server URL, `root` the repository. */
export async function vendorClient(target, part, require, root) {
  if (target === "mongodb") {
    // the Node driver's close() is terminal: a closed MongoClient answers MongoNotConnectedError on its next command, as
    // PyMongo's raises InvalidOperation; the credential tcklib/servers.py uses (VECDSL_MONGODB_USER and its password)
    const api = require("mongodb");
    const user = process.env.VECDSL_MONGODB_USER;
    const client = new api.MongoClient(part, user ? { auth: { username: user, password: process.env.VECDSL_MONGODB_PASSWORD },
      authSource: "admin", serverSelectionTimeoutMS: 30000 } : { serverSelectionTimeoutMS: 30000 });
    let closed = false;
    return {
      client,
      probe: async (c) => Number((await c.db("admin").command({ ping: 1 })).ok) === 1,
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed) client.close().catch(() => undefined); closed = true; },
    };
  }
  if (target === "vespa") {
    // the runtime's Client holds no connection (fetch per request) and its close() is a no-op, so an application cannot
    // close it: "closed" is the mark the driver's close() sets on an owned client, which the probe honours, as the
    // Python adapter's vespa_probe; the config server from VECDSL_VESPA_CONFIG_URL, else the URL's host with 19071
    const { runtime } = await vespaDriver(root);
    const rt = runtime();
    const url = new URL(part);
    const config = process.env.VECDSL_VESPA_CONFIG_URL || `${url.protocol}//${url.hostname.includes(":") ? `[${url.hostname}]` : url.hostname}:19071`;
    const token = process.env.VECDSL_VESPA_TOKEN || undefined;
    const client = new rt.Client(part.replace(/\/+$/, ""), config.replace(/\/+$/, ""), token, 30);
    return {
      client,
      probe: async (c) => {
        if (c[CLOSED] === true) throw new Error("the Vespa client is closed");
        const [status] = await c.request("GET", c.configUrl, "/state/v1/health");
        return status === 200;
      },
      close: async (c) => c.close(),
      release: () => { /* nothing to release */ },
      closable: false,
    };
  }
  throw new Error(`no application client for ${target} in execute_mongodb_vespa.mjs`);
}

/** T-VER-2 of a vendor without an SDK: not applicable, as the Python adapter says of Vespa. */
export function checkVer2NoSdk(target) {
  return ["skip", `${target}: the generated code uses the built-in fetch of Node.js only, so there is no vendor SDK whose `
    + "version could fall outside a range; not applicable"];
}

/** T-VER-3 of a vendor without an SDK: the generated package.json pins nothing (no dependencies), as the Python
 * adapter checks that the generated requirements.txt pins nothing. */
export function checkVer3NoSdk(target, sdk, manifest, toolchain) {
  const pinned = manifest.dependencies ?? {};
  const ok = Object.keys(pinned).length === 0;
  return [ok ? "pass" : "fail", `${target}: the driver names ${sdk.package} (${sdk.supported}); the generated package.json `
    + `pins ${Object.keys(pinned).length === 0 ? "nothing" : JSON.stringify(pinned)} (devDependencies `
    + `${JSON.stringify(manifest.devDependencies ?? {})}; toolchain ${toolchain})`];
}

// ---------------------------------------------------------------- T-SPI-1

/** The runtime functions T-SPI-1 records, in the TypeScript runtimes' camel case (the Python adapter's MONGO_CALLS and
 * VESPA_CALLS). */
const SPI1_CALLS = {
  mongodb: ["command", "aggregate", "write", "update", "delete", "ensureSearchIndex", "updateSearchIndex", "awaitIndex",
    "exists", "importFile", "recommend", "hybrid"],
  vespa: ["deploy", "search", "count", "write", "get", "update", "delete", "reindex", "describe", "hybrid", "awaitReady",
    "importFile", "distanceMatrix"],
};
const MONGO_SIMILARITY = { cosine: "cosine", dot: "dotProduct", ip: "dotProduct", euclidean: "euclidean", l2: "euclidean" };
const VESPA_METRIC = { cosine: ["angular", "prenormalized-angular"], dot: ["dotproduct"], ip: ["dotproduct"],
  euclidean: ["euclidean"], l2: ["euclidean"], hamming: ["hamming"] };

/** What one MongoDB runtime call says about its collection (the Python adapter's _mongo_call): the collection a call or
 * a command names, the key, the path of a pipeline's $vectorSearch (or a recommendation's field), and the vector fields
 * of a createSearchIndexes with their dimensions and similarities. */
export function mongoCall(name, args) {
  const command = args?.command !== null && typeof args?.command === "object" ? args.command : {};
  const verb = Object.keys(command)[0] ?? null;
  const collection = args?.collection ?? (verb !== null && typeof command[verb] === "string" ? command[verb] : null);
  const seen = { call: name, collection, key: args?.key ?? null, field: args?.field ?? null };
  for (const stage of Array.isArray(args?.pipeline) ? args.pipeline : []) {
    if (stage !== null && typeof stage === "object" && stage.$vectorSearch !== null && typeof stage.$vectorSearch === "object") {
      seen.field = stage.$vectorSearch.path ?? null;
    }
  }
  if (verb === "createSearchIndexes") {
    const vectors = {};
    for (const index of command.indexes ?? []) {
      for (const field of index?.definition?.fields ?? []) {
        if (field?.type === "vector") vectors[field.path] = [field.numDimensions, field.similarity];
      }
    }
    seen.vectors = vectors;
    seen.call = "create_collection";
  }
  return seen;
}

/** What one Vespa runtime call says about its collection (the Python adapter's _vespa_call): the document type a call
 * names (or the YQL's `from`), the key, the field of a nearestNeighbor, and the tensor fields of a deployed schema the
 * statement creates with their dimensions and distance metrics. */
export function vespaCall(name, args) {
  const body = args?.body !== null && typeof args?.body === "object" ? args.body : {};
  const yql = String(body.yql ?? "");
  const source = /\bfrom\s+([A-Za-z0-9_]+)/.exec(yql);
  const near = /nearestNeighbor\(\s*([A-Za-z0-9_]+)\s*,/.exec(yql);
  const seen = { call: name, collection: args?.document_type ?? (source ? source[1] : null), key: args?.key ?? null,
    field: near ? near[1] : null };
  const created = Array.isArray(args?.created) ? args.created : [];
  if (name === "deploy" && created.length > 0) {
    const schema = String((args?.files ?? {})[`schemas/${created[0]}.sd`] ?? "");
    const vectors = {};
    for (const found of schema.matchAll(/field\s+([A-Za-z0-9_]+)\s+type\s+tensor<\w+>\(\w\[(\d+)\]\)\s*\{([\s\S]*?)\n {8}\}/g)) {
      const metric = /distance-metric:\s*([a-z-]+)/.exec(found[3]);
      vectors[found[1]] = [found[2], metric ? metric[1] : null];
    }
    Object.assign(seen, { collection: created[0], vectors, call: "create_collection" });
  }
  return seen;
}

/** The plan's collection against the calls of one statement (the MongoDB and Vespa part of the Python adapter's
 * named_calls_spi1). */
export function namedCallsSpi1(target, label, info, calls) {
  const problems = [];
  const plannedMetric = Object.fromEntries(Object.entries(info.vectorFields).map(([n, s]) => [n, String(s?.metric ?? "").toLowerCase()]));
  const plannedDim = Object.fromEntries(Object.entries(info.vectorFields).map(([n, s]) => [n, s?.dimension ?? null]));
  for (const call of calls) {
    if (call.collection !== info.name) continue;
    if (call.key !== null && call.key !== undefined && call.key !== info.keyField) {
      problems.push(`${label}: ${call.call} key ${call.key} vs plan ${info.keyField}`);
    }
    if (call.field && !(call.field in info.vectorFields) && call.call !== "search") {
      problems.push(`${label}: searched field ${call.field} is not a vector field of the plan`);
    }
    for (const [field, created] of Object.entries(call.vectors ?? {})) {
      if (!(field in info.vectorFields)) {
        problems.push(`${label}: created vector field ${field} is not in the plan`);
        continue;
      }
      const [dims, metric] = created;
      if (plannedDim[field] !== null && dims !== null && dims !== undefined && Number(dims) !== Number(plannedDim[field])) {
        problems.push(`${label}: dimension of ${field} ${dims} vs plan ${plannedDim[field]}`);
      }
      if (target === "mongodb" && plannedMetric[field] in MONGO_SIMILARITY && metric !== MONGO_SIMILARITY[plannedMetric[field]]) {
        problems.push(`${label}: similarity of ${field} ${metric} vs plan ${plannedMetric[field]}`);
      }
      if (target === "vespa" && plannedMetric[field] in VESPA_METRIC && !VESPA_METRIC[plannedMetric[field]].includes(metric)) {
        problems.push(`${label}: distance metric of ${field} ${metric} vs plan ${plannedMetric[field]}`);
      }
    }
    if (call.call === "create_collection") {
      const dense = Object.keys(info.vectorFields).filter((f) => !String(info.vectorFields[f]?.type ?? "").toLowerCase().includes("sparse"));
      const missing = dense.filter((f) => !(f in (call.vectors ?? {})));
      if (missing.length > 0) problems.push(`${label}: vector fields ${JSON.stringify(missing.sort())} of the plan were not created`);
    }
  }
  return problems;
}

/** T-SPI-1 for the two vendors: the runtime's functions are wrapped during one execution of every statement of the
 * target's demo and what each call says about its collection recorded, as the Python adapter's check_spi1_calls;
 * `helpers` are execute.mjs's withFresh, counting, sampleText, runnableSample and runtimeModule. */
export async function checkSpi1(url, helpers) {
  const target = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url)[1];
  const runtime = helpers.runtimeModule(target);
  const describe = target === "mongodb" ? mongoCall : vespaCall;
  const seen = [];
  const originals = {};
  for (const name of SPI1_CALLS[target]) {
    const fn = runtime[name];
    if (typeof fn !== "function") continue;
    try {
      runtime[name] = function recorder(client, args, ...rest) {
        try {
          seen.push(describe(name, args));
        } catch (error) {
          seen.push({ call: name, collection: null, unreadable: String(error) });
        }
        return fn.call(this, client, args, ...rest);
      };
      originals[name] = fn;
    } catch {
      // an export that cannot be replaced is not recorded
    }
  }
  const problems = [];
  let executed = 0;
  const sample = helpers.runnableSample(target);
  try {
    await helpers.withFresh(url, async (fresh) => {
      const connection = await fresh.connect();
      const prepared = await connection.prepare(helpers.sampleText(sample, target));
      await helpers.counting(target, async (plansSoFar) => {
        for (const statement of prepared.statements()) {
          if (statement.kind === "SKIPPED") continue;
          const before = seen.length;
          await prepared.execute(statement.index);
          executed++;
          const plan = plansSoFar[plansSoFar.length - 1];
          for (const info of Object.values(plan.collections)) problems.push(...namedCallsSpi1(target, plan.label, info, seen.slice(before)));
        }
      });
    });
  } finally {
    for (const [name, fn] of Object.entries(originals)) runtime[name] = fn;
  }
  const how = target === "mongodb"
    ? "collection, key and $vectorSearch path of every runtime call, and the vector fields of the createSearchIndexes with their dimensions and similarities"
    : "document type, key and nearestNeighbor field of every runtime call, and the tensor fields of the deployed schema with their dimensions and distance metrics";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${sample} (${seen.length} runtime calls recorded): the plans' collections match the ${how}`];
}

// ---------------------------------------------------------------- T-SPI-2

/** The runtime function T-SPI-2 injects its refusal into (the Python adapter's check_spi2): MongoDB's count runs as an
 * aggregate; Vespa has count(), execute.mjs's default. */
export const SPI2_FUNCTION = { mongodb: "aggregate" };

/** T-SPI-2 with the refusal injected into SPI2_FUNCTION[target]; `helpers` are execute.mjs's withFresh, expectError and
 * program (the same steps as its checkSpi2). */
export async function checkSpi2(url, runtime, helpers) {
  const target = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url)[1];
  const name = SPI2_FUNCTION[target];
  const original = runtime[name];
  const message = `a value the generator could not see is not supported for target ${target}`;
  return helpers.withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(helpers.program("tck_exec"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    runtime[name] = async () => { throw new runtime.UnsupportedFeature(message); };
    let same = false;
    let outcome;
    try {
      outcome = await helpers.expectError("VC003", () => prepared.execute("total"));
      try {
        await prepared.execute("total");
      } catch (error) {
        same = error.message === message && error.cause instanceof runtime.UnsupportedFeature;
      }
    } finally {
      runtime[name] = original;
    }
    return [outcome[0] && same ? "pass" : "fail", `injected runtime refusal in ${name}(): execute raised ${outcome[1]}, the `
      + `runtime's message and exception kept: ${same}`];
  });
}
