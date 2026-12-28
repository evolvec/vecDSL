// The OpenSearch and Redis branches of the TypeScript adapter's Execute half: what ./execute.mjs needs for
// the two vendors beyond its generic checks, kept in a file of its own (as execute_chroma_weaviate.mjs), so
// that adding a vendor inserts one hook line into execute.mjs. The branches
// are the Python adapter's (vdbc-tck/tools/python_adapter.py: OLD_SDK, the T-REG-2 options, vendor_client, _os_call,
// _redis_call, named_calls_spi1, check_spi2's `request` for OpenSearch); where TypeScript differs the comment says why.
//
// Both vendors are server targets: a case runs against the run's --url, with the inventory before and the reset after
// by vdbc-tck/tcklib/servers.py (./server_reset.py), which knows OpenSearch (indices, aliases, templates,
// pipelines, snapshot repositories, ISM policies, roles) and Redis (indexes, aliases, keys of database 0, ACL users).
// The interpreter needs opensearch-py and redis (the Python drivers' pins).

/** The vendors of this file. */
export const VENDORS = ["opensearch", "redis"];

/** An SDK version outside each driver's range for T-VER-2: the previous minor of each SDK (the generated pins are ~3.10.0
 * and ~6.3.1): @opensearch-project/opensearch 3.9.0 (no 3.7 or 3.8 was released) and redis 6.2.1. */
export const OLD_SDK = { opensearch: ["@opensearch-project/opensearch", "3.9.0"], redis: ["redis", "6.2.1"] };

/** The T-REG-2 options that name an environment variable (the Python adapter's, servers.py's variable names). */
export const NAMING = {
  opensearch: { passwordEnv: "VECDSL_OPENSEARCH_PASSWORD" },
  redis: { passwordEnv: "VECDSL_REDIS_PASSWORD" },
};

/** An application's own client (for wrap), a probe that uses it, and how the application closes it; `require` is the
 * driver folder's (one SDK module instance with the driver's), `part` the server URL. Credentials as servers.py reads
 * them: OpenSearch user VECDSL_OPENSEARCH_USER (default admin) with VECDSL_OPENSEARCH_PASSWORD, Redis user
 * VECDSL_REDIS_USER (default user) with VECDSL_REDIS_PASSWORD; an unset password means none. */
export async function vendorClient(target, part, require) {
  if (target === "opensearch") {
    // the Node client's close() is terminal (the pool is emptied: NoLivingConnectionsError), unlike opensearch-py's,
    // whose closed mark the Python adapter's probe reads
    const api = require("@opensearch-project/opensearch");
    const password = process.env.VECDSL_OPENSEARCH_PASSWORD;
    const auth = password !== undefined ? { username: process.env.VECDSL_OPENSEARCH_USER || "admin", password } : undefined;
    const client = new api.Client({ node: part, maxRetries: 0, ...(auth ? { auth } : {}) });
    let closed = false;
    return {
      client,
      probe: async (c) => Boolean((await c.info())?.body?.version?.number),
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed) client.close().catch(() => undefined); closed = true; },
    };
  }
  if (target === "redis") {
    // an application's client as node-redis makes it by default (it opens with HELLO 3); the driver runs on a
    // RESP2 duplicate of its own, as the Python adapter's default redis-py client (RESP3) and the driver's own connection
    const api = require("redis");
    const client = api.createClient({ url: part, username: process.env.VECDSL_REDIS_USER || undefined,
      password: process.env.VECDSL_REDIS_PASSWORD, socket: { reconnectStrategy: false } });
    client.on("error", () => undefined);
    await client.connect();
    let closed = false;
    return {
      client,
      probe: async (c) => (await c.ping()) === "PONG",
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed && client.isOpen) client.close().catch(() => undefined); closed = true; },
    };
  }
  throw new Error(`no application client for ${target} in execute_opensearch_redis.mjs`);
}

// ---------------------------------------------------------------- T-SPI-1 (the Python adapter's check_spi1_calls)

const OS_CALLS = ["search", "fetch", "write", "recommend", "hybrid", "distanceMatrix", "importFile", "request"];
const OS_SPACE = { cosine: ["cosinesimil"], dot: ["innerproduct"], ip: ["innerproduct"], euclidean: ["l2"], l2: ["l2"],
  manhattan: ["l1"], hamming: ["hamming", "hammingbit"] };
/** The Redis runtime functions the generated code calls (the Python adapter's REDIS_CALLS; `delete` is the TypeScript
 * runtime's export of delete_). */
const REDIS_CALLS = ["command", "write", "update", "delete", "search", "scroll", "hybrid", "count", "get", "sample",
  "distanceMatrix", "describe", "awaitIndex", "importFile", "truncate", "dropCollection"];
const REDIS_METRIC = { cosine: "COSINE", dot: "IP", ip: "IP", euclidean: "L2", l2: "L2" };

/** What one OpenSearch runtime call says about its index (the Python adapter's _os_call): the index and key the runtime
 * functions take, and the mapping of an index the statement creates (a PUT of `/<index>` with `mappings`: knn_vector
 * fields with their dimension and space type). */
export function osCall(name, args) {
  const seen = { call: name, collection: args?.index ?? null, key: args?.key ?? null, field: args?.field ?? null };
  const body = args?.body;
  if (name === "request" && args?.method === "PUT" && body !== null && typeof body === "object" && "mappings" in body) {
    seen.collection = String(args.path ?? "").replace(/^\/+|\/+$/g, "").split("/")[0];
    const properties = body.mappings?.properties ?? {};
    seen.vectors = Object.fromEntries(Object.entries(properties).filter(([, p]) => p?.type === "knn_vector")
      .map(([n, p]) => [n, [p.dimension ?? null, p.method?.space_type ?? p.space_type ?? null]]));
  }
  return seen;
}

/** What one Redis runtime call says about its collection (the Python adapter's _redis_call): the index a command or
 * search names (or the key prefix of a write), the key field, the searched vector field of a KNN query with its metric,
 * and the vector attributes of an FT.CREATE with their dimension and DISTANCE_METRIC. */
export function redisCall(name, args) {
  const command = (args?.command ?? args?.args ?? []).map(String);
  const index = args?.index ?? (command.length > 1 && command[0].toUpperCase().startsWith("FT.") ? command[1] : null);
  const prefix = args?.prefix;
  const seen = { call: name, collection: index ?? (prefix ? String(prefix).replace(/:+$/, "") : null), key: args?.key ?? null,
    field: null, metric: null };
  const found = /KNN\s+\S+\s+@([A-Za-z0-9_]+)/.exec(command.join(" "));
  if (found) {
    seen.field = found[1];
    seen.metric = args?.metric ?? null;
  }
  if (command[0] === "FT.CREATE" && command.includes("SCHEMA")) {
    const vectors = {};
    const schema = command.slice(command.indexOf("SCHEMA") + 1);
    schema.forEach((token, position) => {
      if (token === "VECTOR" && position >= 2 && schema[position - 2] === "AS") {
        const attributes = schema.slice(position + 3, position + 3 + Number(schema[position + 2]));
        const pairs = {};
        for (let i = 0; i + 1 < attributes.length; i += 2) pairs[attributes[i]] = attributes[i + 1];
        vectors[schema[position - 1]] = [pairs.DIM ?? null, pairs.DISTANCE_METRIC ?? null];
      }
    });
    seen.vectors = vectors;
    seen.call = "createCollection";
  }
  return seen;
}

/** The plan's collection against the calls of one statement (the Python adapter's named_calls_spi1 for the two
 * vendors). */
export function namedCallsSpi1(target, label, info, calls) {
  const problems = [];
  const fields = info.vectorFields ?? {};
  const plannedMetric = Object.fromEntries(Object.entries(fields).map(([n, s]) => [n, String(s?.metric ?? "").toLowerCase()]));
  const plannedDim = Object.fromEntries(Object.entries(fields).map(([n, s]) => [n, s?.dimension ?? null]));
  for (const call of calls) {
    if (call.collection !== info.name) continue;
    if (call.key !== null && call.key !== undefined && call.key !== info.keyField) {
      problems.push(`${label}: ${call.call} key ${call.key} vs plan ${info.keyField}`);
    }
    const legs = call.field ? [[call.field, call.metric]] : [];
    for (const [field, metric] of legs) {
      if (!(field in fields)) {
        if (call.call !== "search") problems.push(`${label}: searched field ${field} is not a vector field of the plan`);
        continue;
      }
      const wanted = target === "redis" ? plannedMetric[field].toUpperCase() : undefined;
      if (wanted !== undefined && metric !== null && metric !== undefined && String(metric).toUpperCase() !== wanted) {
        problems.push(`${label}: metric ${metric} of ${field} vs plan ${plannedMetric[field]}`);
      }
    }
    for (const [field, created] of Object.entries(call.vectors ?? {})) {
      if (!(field in fields)) {
        problems.push(`${label}: created vector field ${field} is not in the plan`);
        continue;
      }
      const planned = plannedDim[field];
      if (planned !== null && planned !== undefined && created[0] !== null && created[0] !== undefined && Number(created[0]) !== Number(planned)) {
        problems.push(`${label}: dimension of ${field} ${created[0]} vs plan ${planned}`);
      }
      if (target === "opensearch" && plannedMetric[field] in OS_SPACE && !OS_SPACE[plannedMetric[field]].includes(created[1])) {
        problems.push(`${label}: space type of ${field} ${created[1]} vs plan ${plannedMetric[field]}`);
      }
      if (target === "redis" && plannedMetric[field] in REDIS_METRIC && String(created[1]).toUpperCase() !== REDIS_METRIC[plannedMetric[field]]) {
        problems.push(`${label}: distance metric of ${field} ${created[1]} vs plan ${plannedMetric[field]}`);
      }
    }
    if (call.call === "createCollection") {
      const dense = Object.keys(fields).filter((f) => !String(fields[f]?.type ?? "").toLowerCase().includes("sparse"));
      const missing = dense.filter((f) => !(f in (call.vectors ?? {})));
      if (missing.length > 0) problems.push(`${label}: dense vector fields ${JSON.stringify(missing.sort())} of the plan not created`);
    }
  }
  return problems;
}

/** T-SPI-1 for the two vendors: the runtime's functions are wrapped during one execution of every statement of the
 * target's demo and the collection they name compared with the plan's; `helpers` are execute.mjs's withFresh, counting,
 * sampleText, runnableSample and runtimeModule. */
export async function checkSpi1(url, helpers) {
  const target = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url)[1];
  const runtime = helpers.runtimeModule(target);
  const seen = [];
  const originals = {};
  const describe = target === "opensearch" ? osCall : redisCall;
  for (const name of target === "opensearch" ? OS_CALLS : REDIS_CALLS) {
    const fn = runtime[name];
    if (typeof fn !== "function") continue;
    originals[name] = fn;
    runtime[name] = function recorder(client, args, ...rest) {
      try {
        seen.push(describe(name, args));
      } catch (error) {
        seen.push({ call: name, collection: null, unreadable: `${error?.constructor?.name}: ${error?.message ?? error}` });
      }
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
      await helpers.counting(target, async (plans) => {
        for (const statement of prepared.statements()) {
          if (statement.kind === "SKIPPED") continue;
          const before = seen.length;
          await prepared.execute(statement.index);
          executed++;
          const plan = plans[plans.length - 1];
          for (const info of Object.values(plan.collections)) problems.push(...namedCallsSpi1(target, plan.label, info, seen.slice(before)));
        }
      });
    });
  } finally {
    for (const [name, fn] of Object.entries(originals)) runtime[name] = fn;
  }
  const how = target === "opensearch"
    ? "index and key of every runtime call, and the created mapping's knn_vector fields, dimensions and space types"
    : "index or key prefix, key field, KNN field and metric of every runtime call, and the vector attributes of the FT.CREATE "
      + "with their dimensions and distance metrics";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${sample} (${seen.length} runtime calls recorded): the plans' collections match the ${how}`];
}
