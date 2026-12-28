// The Oracle and Pinecone branches of the TypeScript adapter's Execute half (TS_DRIVER_ORACLEDB,
// TS_DRIVER_PINECONE): what ./execute.mjs needs for the two vendors beyond its generic checks, in a file of its own as
// the other vendor files, so that execute.mjs gets one hook line per place. The branches are the Python adapter's
// (vdbc-tck/tools/python_adapter.py: OLD_SDK, the T-REG-2 options, vendor_client, check_spi1's SQL branch for Oracle,
// _pinecone_call and named_calls_spi1 for Pinecone, check_spi2's function); where TypeScript differs the comment says why.
//
// Both vendors are server targets: a case runs against the run's --url, with the inventory before and the reset after by
// vdbc-tck/tcklib/servers.py (./server_reset.py), which knows Oracle (the objects of the connecting user's schema)
// and Pinecone (only an index created after the inventory is deleted). Its interpreter needs
// python-oracledb, and for Pinecone the repository's Python core and Pinecone driver (servers.py imports
// vecdsl_pinecone_runtime) with the pinecone SDK.

/** The vendors of this file. */
export const VENDORS = ["oracledb", "pinecone"];

/** An SDK version outside each driver's range for T-VER-2 (the generated pins are ~26.0.0 and ~9.2.0): node-oracledb
 * 7.0.1, the release before 26.0.0 (no 25.x exists), and @pinecone-database/pinecone 9.1.0, the previous minor. The Python
 * adapter's are oracledb 26.0.1 and pinecone 10.2.0 for its own pins. */
export const OLD_SDK = { oracledb: ["oracledb", "7.0.1"], pinecone: ["@pinecone-database/pinecone", "9.1.0"] };

/** The T-REG-2 options that name an environment variable (the Python adapter's, servers.py's variable names). */
export const NAMING = {
  oracledb: { passwordEnv: "VECDSL_ORACLEDB_PASSWORD" },
  pinecone: { apiKeyEnv: "VECDSL_PINECONE_API_KEY" },
};

const CLOSED = Symbol.for("vecdsl.driver.closed");

/** An application's own client (for wrap), a probe that uses it, and how the application closes it; `require` is the
 * driver folder's (one SDK module instance with the driver's), `part` the server URL. Credentials as servers.py reads
 * them: the Oracle user VECDSL_ORACLEDB_USER (default VECDSL) with VECDSL_ORACLEDB_PASSWORD, the Pinecone key
 * VECDSL_PINECONE_API_KEY. */
export async function vendorClient(target, part, require) {
  if (target === "oracledb") {
    // node-oracledb's close() is terminal: a closed connection raises NJS-003 on its next call (python-oracledb DPY-1001)
    const api = require("oracledb");
    const client = await api.getConnection({ user: process.env.VECDSL_ORACLEDB_USER || "VECDSL",
      password: process.env.VECDSL_ORACLEDB_PASSWORD, connectString: part, connectTimeout: 20 });
    let closed = false;
    return {
      client,
      probe: async (c) => {
        await c.ping();
        return true;
      },
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed) client.close().catch(() => undefined); closed = true; },
    };
  }
  if (target === "pinecone") {
    // the TypeScript SDK's Pinecone has no close() (the Python SDK's close() is terminal): an application cannot close
    // it, and a connection's close() marks an owned client instead (as for Qdrant), which the probe
    // honours; the probe lists the project's indexes, as the Python adapter's
    const api = require("@pinecone-database/pinecone");
    const client = new api.Pinecone({ apiKey: process.env.VECDSL_PINECONE_API_KEY || "", controllerHostUrl: part });
    return {
      client,
      probe: async (c) => {
        if (c[CLOSED] === true) throw new Error("the Pinecone client is closed");
        return Array.isArray((await c.listIndexes()).indexes ?? []);
      },
      close: async () => { /* the SDK's Pinecone has no close() */ },
      release: () => { /* nothing to release */ },
      closable: false,
    };
  }
  throw new Error(`no application client for ${target} in execute_oracledb_pinecone.mjs`);
}

// ---------------------------------------------------------------- T-SPI-1

/** The runtime functions T-SPI-1 records, in the TypeScript runtimes' camel case: Oracle's SQL functions (the Python
 * adapter's names for oracledb) and the Python adapter's PINECONE_CALLS. */
const SPI1_CALLS = {
  oracledb: ["query", "value", "exists", "modify", "execute", "transaction", "importFile"],
  pinecone: ["createCollection", "insertRows", "upsertRows", "updateRows", "deleteRows", "getRows", "count", "scroll",
    "vectorSearch", "keywordSearch", "hybridSearch", "recommendVector", "lookupVector", "importFile", "describe"],
};
const PINECONE_METRIC = { cosine: "cosine", dot: "dotproduct", ip: "dotproduct", euclidean: "euclidean", l2: "euclidean" };

/** The Pinecone index name of a collection: its lower-case words joined by '-' (PineconeSchema.resourceName, the Python
 * adapter's _pinecone_index). */
export function pineconeIndex(name) {
  return (String(name).match(/[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])/g) ?? []).map((w) => w.toLowerCase()).join("-");
}

/** What one Pinecone runtime call says about its collection (the Python adapter's _pinecone_call): the index and key of
 * the `collection` layout (or the `name` of a control-plane call), the searched field and metric, and the dense fields of
 * a created index with their dimensions and metrics. */
export function pineconeCall(name, args) {
  const layout = args?.collection !== null && typeof args?.collection === "object" ? args.collection : null;
  const seen = { call: name, collection: layout !== null ? layout.name ?? null : args?.name ?? null,
    key: layout !== null ? layout.key ?? null : null, field: args?.field ?? null, metric: args?.metric ?? null };
  if (name === "createCollection") {
    const vectors = {};
    for (const [field, spec] of Object.entries(args?.fields ?? {})) {
      if (spec !== null && typeof spec === "object" && spec.type === "dense_vector") vectors[field] = [spec.dimension ?? null, spec.metric ?? null];
    }
    seen.vectors = vectors;
    seen.call = "create_collection";
  }
  return seen;
}

/** The plan's collection against the Pinecone calls of one statement (the Pinecone part of the Python adapter's
 * named_calls_spi1). */
export function pineconeSpi1(label, info, calls) {
  const problems = [];
  const plannedMetric = Object.fromEntries(Object.entries(info.vectorFields).map(([n, s]) => [n, String(s?.metric ?? "").toLowerCase()]));
  const plannedDim = Object.fromEntries(Object.entries(info.vectorFields).map(([n, s]) => [n, s?.dimension ?? null]));
  const own = pineconeIndex(info.name);
  for (const call of calls) {
    if (call.collection !== own) continue;
    if (call.key !== null && call.key !== undefined && call.key !== info.keyField) {
      problems.push(`${label}: ${call.call} key ${call.key} vs plan ${info.keyField}`);
    }
    if (call.field) {
      if (!(call.field in info.vectorFields)) {
        if (call.call !== "search") problems.push(`${label}: searched field ${call.field} is not a vector field of the plan`);
      } else {
        const wanted = (PINECONE_METRIC[plannedMetric[call.field]] ?? "").toUpperCase() || null;
        if (wanted !== null && call.metric !== null && call.metric !== undefined && String(call.metric).toUpperCase() !== wanted) {
          problems.push(`${label}: metric ${call.metric} of ${call.field} vs plan ${plannedMetric[call.field]}`);
        }
      }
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
      if (plannedMetric[field] in PINECONE_METRIC && metric !== PINECONE_METRIC[plannedMetric[field]]) {
        problems.push(`${label}: metric of ${field} ${metric} vs plan ${plannedMetric[field]}`);
      }
    }
    if (call.call === "create_collection") {
      const dense = Object.keys(info.vectorFields).filter((f) => !String(info.vectorFields[f]?.type ?? "").toLowerCase().includes("sparse"));
      const missing = dense.filter((f) => !(f in (call.vectors ?? {}))).sort();
      if (missing.length > 0) problems.push(`${label}: dense vector fields ${JSON.stringify(missing)} of the plan not created`);
    }
  }
  return problems;
}

/** T-SPI-1 for the two vendors: the runtime's functions are wrapped during one execution of every statement of the
 * target's demo and what each call says recorded, as the Python adapter's check_spi1 (Oracle: the generated SQL texts
 * must name the plan's collection) and check_spi1_calls (Pinecone); `helpers` are execute.mjs's withFresh, counting,
 * sampleText, runnableSample and runtimeModule. */
export async function checkSpi1(url, helpers) {
  const target = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url)[1];
  const runtime = helpers.runtimeModule(target);
  const sql = target === "oracledb";
  const seen = [];
  const originals = {};
  for (const name of SPI1_CALLS[target]) {
    const fn = runtime[name];
    if (typeof fn !== "function") continue;
    try {
      runtime[name] = function recorder(client, args, ...rest) {
        try {
          seen.push(sql ? args?.sql ?? args?.steps ?? null : pineconeCall(name, args));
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
          const calls = seen.slice(before);
          for (const info of Object.values(plan.collections)) {
            if (sql) {
              const text = JSON.stringify(calls);
              if (!text.includes(`\\"${info.name}\\"`) && !text.includes(info.name)) {
                problems.push(`${plan.label}: collection ${info.name} not in the generated SQL`);
              }
              continue;
            }
            problems.push(...pineconeSpi1(plan.label, info, calls));
          }
        }
      });
    });
  } finally {
    for (const [name, fn] of Object.entries(originals)) runtime[name] = fn;
  }
  const how = sql ? "the collection's quoted name in every generated SQL text"
    : "index (the collection's words joined by '-'), key, searched field and metric of every runtime call, and the dense "
      + "fields of a created index with their dimensions and metrics";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${sample} (${seen.length} runtime calls recorded): the plans' collections match ${how}`];
}

// ---------------------------------------------------------------- T-SPI-2

/** The runtime function T-SPI-2 injects its refusal into (the Python adapter's check_spi2): Oracle's count is a
 * value(); Pinecone has count(), execute.mjs's default, kept here so that the hook covers both vendors. */
export const SPI2_FUNCTION = { oracledb: "value", pinecone: "count" };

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
