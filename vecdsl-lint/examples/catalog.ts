// vecdsl-lint example (TypeScript): a product catalogue on DuckDB through VDBC.
//
// Detection forms (EMBEDDING.md, section 2): the language=vecdsl marker and the vecdsl tagged template hold valid
// programs; the first argument of connection.prepare holds a program with a deliberate error (the field name
// `embeding`).
import { connect } from "@vecdsl/driver";

declare function vecdsl(strings: TemplateStringsArray, ...values: unknown[]): string;

// language=vecdsl
const catalog = `script productCatalog
targets [ duckdb, qdrant ]
param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
param maxPrice : float = 60
createProducts: create collection products {
    primary id
    field id type int
    field title type varchar max-length 256
    field price type float
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector $queryVector using embedding
    output [title, price] where price lte $maxPrice
`;

const inventory = vecdsl`script inventory
names: list collections`;

export async function search(): Promise<void> {
  const connection = await connect("vecdsl:duckdb::memory:");
  await (await connection.prepare(catalog)).execute("createProducts");
  await connection.prepare(inventory);
  const statement = await connection.prepare(`script productSearch
param queryVector : vector = [0.9, 0.1, 0.0, 0.1]
createProducts: create collection products {
    primary id
    field id type int
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector $queryVector using embeding output [id]
`);
  statement.bind("queryVector", [0.8, 0.2, 0.1, 0.0]);
  console.log(await statement.execute("similar"));
  await connection.close();
}
