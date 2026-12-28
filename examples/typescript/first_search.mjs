// Create a collection, store two books and find the one closest to a query vector.
import { connect, registerDriver } from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-duckdb";

const program = `
script bookshop
param q : vector

create collection books {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 3 metric cosine
}

insert into books values [
    { id: 1, title: "Vector search in practice", embedding: [0.9, 0.1, 0.0] },
    { id: 2, title: "Graph databases",           embedding: [0.6, 0.7, 0.1] }
] wait

nearest: vector-search in books top 2 query vector $q using embedding output [title]
`;

registerDriver(driver);
const connection = await connect("vecdsl:duckdb::memory:");
try {
  const statement = await connection.prepare(program);
  statement.bind("q", [1.0, 0.0, 0.0]);
  const results = await statement.execute();
  for await (const hit of (await results.get("nearest")).rows) {
    console.log(hit.score.toFixed(3), hit.fields.title);
  }
} finally {
  await connection.close();
}
