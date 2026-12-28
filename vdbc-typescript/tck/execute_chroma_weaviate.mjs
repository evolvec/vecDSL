// The Chroma and Weaviate branches of the TypeScript adapter's Execute half: what ./execute.mjs needs for
// Kept apart so that execute.mjs and adapter.mjs hold one hook line per vendor pair.
// branches are the Python adapter's (vdbc-tck/tools/python_adapter.py: OLD_SDK, the T-REG-2 options, vendor_client,
// chroma_spi1, weaviate_spi1, weaviate_grpc_port, server_limit); where TypeScript differs the comment says why.
//
// Both vendors are server targets: a case runs against the run's --url, with the inventory before and the reset after
// by vdbc-tck/tcklib/servers.py (./server_reset.py), which knows Chroma (every database of the tenant) and
// Weaviate (collections, aliases, roles).

/** The vendors of this file. */
export const VENDORS = ["chroma", "weaviate"];

/** An SDK version outside each driver's range for T-VER-2: chromadb's previous minor (3.4.3, the last 3.4 release);
 * @weaviate/node has no previous minor (its first release is 3.15.0), so the last release below the pin, 3.15.2. */
export const OLD_SDK = { chroma: ["chromadb", "3.4.3"], weaviate: ["@weaviate/node", "3.15.2"] };

/** The T-REG-2 options that name an environment variable (the Python adapter's, servers.py's variable names). */
export const NAMING = {
  chroma: { tokenEnv: "VECDSL_CHROMA_TOKEN" },
  weaviate: { apiKeyEnv: "VECDSL_WEAVIATE_API_KEY", grpcPort: grpcPort() },
};

/** The gRPC port of the Weaviate server of the run (VECDSL_WEAVIATE_GRPC_PORT, default 50051), as the Python adapter's
 * weaviate_grpc_port. */
export function grpcPort() {
  return Number(process.env.VECDSL_WEAVIATE_GRPC_PORT || 50051);
}

/** The options a fresh connection of the case gets: Weaviate's gRPC port when VECDSL_WEAVIATE_GRPC_PORT is set, as the
 * Python adapter's Fresh.connect. */
export function connectOptions(url, options) {
  if (!/^vecdsl:weaviate:/.test(url) || !process.env.VECDSL_WEAVIATE_GRPC_PORT) return options;
  return { ...options, options: { grpcPort: grpcPort(), ...(options.options ?? {}) } };
}

const CLOSED = Symbol.for("vecdsl.driver.closed");
const PROBE_CLASS = "VecdslVdbcValidityProbe";

/** An application's own client (for wrap), a probe that uses it, and how the application closes it; `require` is the
 * driver folder's (one SDK module instance with the driver's), `part` the server URL. */
export async function vendorClient(target, part, require) {
  const url = new URL(part);
  const secure = url.protocol === "https:";
  if (target === "chroma") {
    // chromadb's ChromaClient has no close(): an application cannot close it, and a connection's close() marks the SDK
    // clients of an owned connection instead (as for Qdrant and Vespa), which the probe honours. The Python
    // adapter's probe reads chromadb-client's own closed mark the same way.
    const api = require("chromadb");
    const token = process.env.VECDSL_CHROMA_TOKEN;
    const client = new api.ChromaClient({ host: url.hostname, port: Number(url.port || (secure ? 443 : 8000)), ssl: secure,
      tenant: "default_tenant", database: "default_database", headers: token ? { Authorization: `Bearer ${token}` } : undefined });
    return {
      client,
      probe: async (c) => {
        if (c[CLOSED] === true) throw new Error("the chromadb client is closed");
        return typeof (await c.heartbeat()) === "number";
      },
      close: async () => { /* ChromaClient has no close() */ },
      release: () => { /* nothing to release */ },
      closable: false,
    };
  }
  if (target === "weaviate") {
    // a closed WeaviateClient still answers over REST (only its gRPC channel is shut down), so the probe asks over gRPC:
    // an aggregate over a class that does not exist, which the server answers with "could not find class"; the Python
    // adapter's probe lists the collections, which weaviate-client refuses on a closed client
    const api = require("@weaviate/node");
    const key = process.env.VECDSL_WEAVIATE_API_KEY;
    const client = await api.default.connectToCustom({ httpHost: url.hostname, httpPort: Number(url.port || (secure ? 443 : 80)),
      httpSecure: secure, grpcHost: url.hostname, grpcPort: grpcPort(), grpcSecure: secure,
      authCredentials: key ? new api.ApiKey(key) : undefined });
    let closed = false;
    return {
      client,
      probe: async (c) => {
        if (c[CLOSED] === true) throw new Error("the Weaviate client is closed");
        try {
          await c.collections.use(PROBE_CLASS).aggregate.overAll();
        } catch (error) {
          if (!/could not find class/i.test(String(error?.message ?? error))) throw error;
        }
        return true;
      },
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed) client.close().catch(() => undefined); closed = true; },
    };
  }
  throw new Error(`no application client for ${target} in execute_chroma_weaviate.mjs`);
}

const CHROMA_SPACE = { cosine: "cosine", dot: "ip", ip: "ip", euclidean: "l2", l2: "l2" };
const WEAVIATE_DISTANCE = { cosine: "cosine", dot: "dot", ip: "dot", euclidean: "l2-squared", l2: "l2-squared",
  manhattan: "manhattan", hamming: "hamming" };

/** The runtime functions T-SPI-1 records, in the TypeScript runtimes' camel case (the Python adapter's lists). */
const SPI1_CALLS = {
  chroma: ["vectorSearch", "recommend", "getRows", "count", "scroll", "insertRows", "upsertRows", "updateRows",
    "deleteRows", "createCollection", "sampleRows", "importFile", "lookupVector", "distanceMatrix"],
  weaviate: ["vectorSearch", "keywordSearch", "hybridSearch", "getRows", "count", "scroll", "insertRows", "upsertRows",
    "updateRows", "deleteRows", "recommendVector", "lookupVector", "createCollection", "sample", "importFile",
    "distanceMatrix"],
};

/** The plan's collection against the Chroma runtime calls of one statement (the Python adapter's chroma_spi1): the
 * `collection` layout (name, key, the one embedding field, its metric and dimension) and the metric of a created
 * collection. */
export function chromaSpi1(label, info, calls) {
  const problems = [];
  const dense = info.vectorFields;
  for (const call of calls) {
    const collection = call.collection;
    if (collection !== null && typeof collection === "object" && collection.name === info.name) {
      if (collection.key !== info.keyField) problems.push(`${label}: key ${collection.key} vs plan ${info.keyField}`);
      const vector = collection.vector;
      if (vector !== undefined && vector !== null && !(vector in dense)) {
        problems.push(`${label}: embedding field ${vector} vs plan ${JSON.stringify(Object.keys(dense).sort())}`);
      }
      const field = dense[vector] ?? {};
      if (collection.metric !== undefined && collection.metric !== null
        && String(collection.metric).toLowerCase() !== String(field.metric ?? "").toLowerCase()) {
        problems.push(`${label}: metric ${collection.metric} of ${vector} vs plan ${field.metric}`);
      }
      if (collection.dim !== undefined && collection.dim !== null && collection.dim !== field.dimension) {
        problems.push(`${label}: dimension ${collection.dim} of ${vector} vs plan ${field.dimension}`);
      }
    }
    if (call.call === "createCollection" && call.name === info.name && Object.keys(dense).length === 1) {
      const planned = String(Object.values(dense)[0].metric ?? "").toLowerCase();
      const wanted = CHROMA_SPACE[planned] ?? planned;
      if (call.metric !== planned && call.metric !== wanted) problems.push(`${label}: created metric ${call.metric} vs plan ${planned}`);
    }
  }
  return problems;
}

/** The plan's collection against the Weaviate runtime calls of one statement (the Python adapter's weaviate_spi1): the
 * `collection` layout (its name is the plan's with a capital first letter, Weaviate's class naming; key; named
 * vectors), the `field` and `metric` of a search, and the named vectors and distances of a created collection. */
export function weaviateSpi1(label, info, calls) {
  const problems = [];
  const name = info.name.slice(0, 1).toUpperCase() + info.name.slice(1);
  const planned = (field) => String(info.vectorFields[field]?.metric ?? "").toLowerCase();
  for (const call of calls) {
    const collection = call.collection;
    if (collection !== null && typeof collection === "object" && collection.name === name) {
      if (collection.key !== info.keyField) problems.push(`${label}: key ${collection.key} vs plan ${info.keyField}`);
      if (Array.isArray(collection.vectors) && !collection.vectors.every((v) => v in info.vectorFields)) {
        problems.push(`${label}: vectors ${JSON.stringify(collection.vectors)} vs plan ${JSON.stringify(Object.keys(info.vectorFields).sort())}`);
      }
      if (call.field !== undefined && call.field !== null && call.metric !== undefined && call.metric !== null) {
        const wanted = WEAVIATE_DISTANCE[planned(call.field)] ?? planned(call.field);
        if (wanted !== String(call.metric).toLowerCase()) problems.push(`${label}: metric ${call.metric} of ${call.field} vs plan ${planned(call.field)}`);
      }
    }
    if (call.call === "createCollection" && call.name === name) {
      for (const vector of call.vectors ?? []) {
        if (!(vector?.name in info.vectorFields)) problems.push(`${label}: created vector ${vector?.name} not in the plan`);
        else if ((WEAVIATE_DISTANCE[planned(vector.name)] ?? planned(vector.name)) !== String(vector.distance).toLowerCase()) {
          problems.push(`${label}: distance of ${vector.name} ${vector.distance} vs plan ${planned(vector.name)}`);
        }
      }
    }
  }
  return problems;
}

/** T-SPI-1 for the two vendors: the runtime's functions are wrapped during one execution of every statement of the
 * target's demo and their `collection`, `name`, `vectors`, `field` and `metric` arguments recorded, as the Python
 * adapter does; `helpers` are execute.mjs's withFresh, counting, sampleText, runnableSample and runtimeModule. */
export async function checkSpi1(url, helpers) {
  const target = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url)[1];
  const runtime = helpers.runtimeModule(target);
  const seen = [];
  const originals = {};
  for (const name of SPI1_CALLS[target]) {
    const fn = runtime[name];
    if (typeof fn !== "function") continue;
    originals[name] = fn;
    runtime[name] = function recorder(client, args, ...rest) {
      seen.push({ call: name, collection: args?.collection, name: args?.name, vectors: args?.vectors, field: args?.field,
        metric: args?.metric });
      return fn.call(this, client, args, ...rest);
    };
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
          const calls = seen.slice(before);
          for (const info of Object.values(plan.collections)) {
            problems.push(...(target === "chroma" ? chromaSpi1 : weaviateSpi1)(plan.label, info, calls));
          }
        }
      });
    });
  } finally {
    for (const [name, fn] of Object.entries(originals)) runtime[name] = fn;
  }
  const how = target === "chroma"
    ? "name, key, embedding field, metric and dimension of every `collection` argument and the metric of a created collection"
    : "name (with Weaviate's capital), key, named vectors, searched metric, and the vectors and distances of a created collection";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${sample} (${seen.length} runtime calls recorded): the plans' collections match ${how}`];
}

/** Weaviate's message, as weaviate-client unpacks it (`backup "nightly" already exists`) or as @weaviate/node keeps the
 * response body in its message, JSON-escaped (`backup \"nightly\" already exists`). */
const BACKUP_EXISTS = /backup \\?"([^"\\]+)\\?" already exists/;

/** The skip reason of a results case on a Weaviate server whose execution stopped because a backup the program creates
 * is on the server already (the Python adapter's server_limit): Weaviate has no API that deletes a backup, so the
 * reset cannot remove one an earlier run made, and the file can run once per server volume (weaviate_full's `nightly`).
 * Null for anything else; `isServer` answers whether the URL names a shared server. */
export function serverLimit(observed, url, isServer) {
  if (!/^vecdsl:weaviate:/.test(url) || !isServer) return null;
  const failed = (observed.steps ?? []).find((step) => step.op === "execute" && step.raised && String(step.raised.code ?? "") === "VE002")?.raised;
  const message = String(failed?.vendor?.message ?? failed?.message ?? "");
  const match = BACKUP_EXISTS.exec(message);
  if (failed === undefined || match === null) return null;
  const where = failed.failedLabel ?? failed.statement?.label;
  return `statement ${failed.failedIndex} (${where}) creates backup ${JSON.stringify(match[1])}, which an earlier run left on the `
    + `Weaviate server (${url}): Weaviate has no API that deletes a backup, so the case runs once per server volume (docker `
    + "compose down -v, then up)";
}
