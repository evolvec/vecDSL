// The README tutorial written with the vecdsl tag: spec/conformance/duckdb_demo as a tagged template, the three
// parameters of the program (query vector, maximum price, query text) interpolated instead of declared with defaults.
// Run as a script it prepares the program at level VDBC Core, prints its statements and slots and reaches VC005;
// test/duckdb.test.ts runs the same program on DuckDB through @vecdsl/driver-duckdb and compares every statement with
// the TCK's recording of duckdb_demo.
//   node vdbc-typescript/tag/build/examples/tutorial.js     (from the repository root, VECDSL_CLI_JAR set)
import { pathToFileURL } from "node:url";
import { CapabilityError, connect } from "@vecdsl/driver";
import { vecdsl, type Program } from "@vecdsl/tag";

export function tutorial(queryVector: readonly number[], maxPrice: number, queryText: string): Program {
  return vecdsl`script productCatalog
targets [ duckdb ]
version "1.0"
description "Product catalogue on embedded DuckDB with vss and fts: schema, writes, vector, keyword and hybrid search"

connectLocal: create connection local path "vecdsl.duckdb"

dropOld: drop products if-exists

createProducts: create collection products consistency strong {
    primary id
    analyzer english tokenizer standard language "en"
    field id type int
    field title type varchar max-length 256 full-text analyzer english
    field category type varchar max-length 64
    field price type float
    field tags type array element-type varchar field-limit tagLimit array_len = 8
    vector-field embedding type float_vector dim 4 metric cosine {
        vector-index embeddingIndex family hnsw max-degree 16 build-candidates 200
    }
    payload-index categoryIndex on category kind keyword
} if-not-exists

seed: insert into products values [
    { id: 1, title: "Milvus in action: vector database design", category: "books", price: 39.5, tags: ["vector", "database"], embedding: [0.9, 0.1, 0.0, 0.1] },
    { id: 2, title: "Approximate nearest neighbour search", category: "books", price: 52.0, tags: ["ann"], embedding: [0.8, 0.2, 0.1, 0.0] },
    { id: 3, title: "Espresso machine", category: "kitchen", price: 249.0, tags: ["coffee"], embedding: [0.0, 0.1, 0.9, 0.3] },
    { id: 4, title: "Graph databases explained", category: "books", price: 28.0, tags: ["graph", "database"], embedding: [0.5, 0.5, 0.2, 0.1] }
] wait

similar: vector-search in products top 3 query vector ${queryVector} using embedding
    score similarity bounds min 0.2
    output [title, category, price]
    where category eq "books" and price lte ${maxPrice}

keywords: search in products top 3 query text ${queryText} fields [title] output [title, price]

hybrid: hybrid-search in products top 3 fusion rrf fusion-k 60 {
    vector { query vector ${queryVector} using embedding }
    keyword { query text ${queryText} fields [title] }
} output [title, price]

byId: get from products ids [1, 2] output [title, price]

cheapBooks: count in products where category eq "books" and price lt 40

reprice: update products set { price: 35.0 } ids [1] wait

similarToFirst: recommend in products top 2 positive [1] negative [3] using embedding output [title]

browse: scroll in products limit 10 output [title, tags] where tags contains "database"

removeOne: delete from products ids [4] wait

remaining: count in products
`;
}

/** The parameter values of duckdb_demo's declarations. */
export const DEFAULTS = { queryVector: [0.9, 0.1, 0.0, 0.1], maxPrice: 60, queryText: "vector database" } as const;

async function main(): Promise<void> {
  const program = tutorial(DEFAULTS.queryVector, DEFAULTS.maxPrice, DEFAULTS.queryText);
  for (const slot of program.slots) {
    console.log(`$${slot.name}: ${slot.type} from \${...} number ${slot.expressions.map((e) => e + 1).join(" and ")}`);
  }
  const connection = await connect("vecdsl:duckdb::memory:");
  const statement = await program.prepare(connection);
  for (const info of statement.statements()) {
    if (info.parameters.length > 0) console.log(`${info.index} ${info.label} ${info.construct} reads ${info.parameters.map((p) => "$" + p).join(", ")}`);
  }
  try {
    await statement.execute();
  } catch (error) {
    if (error instanceof CapabilityError && error.code === "VC005") console.log(`${error.code}: ${error.message}`);
    else throw error;
  }
  await connection.close();
}

if (process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
