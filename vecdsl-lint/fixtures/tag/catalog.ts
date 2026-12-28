// The vecdsl tag (EMBEDDING.md, section 9): every ${...} is a bound parameter, allowed in value positions only.
import { connect } from "@vecdsl/driver";
import { vecdsl } from "@vecdsl/tag";

export async function similar(embedding: number[], maxPrice: number, category: string) {
  const connection = await connect("vecdsl:duckdb::memory:");
  // value positions only: no finding
  const program = vecdsl`script catalog
targets [ duckdb ]
createProducts: create collection products {
    primary id
    field id type int
    field category type varchar max-length 64
    field price type float
    vector-field embedding type float_vector dim 4 metric cosine
} if-not-exists
similar: vector-search in products top 3 query vector ${embedding} using embedding
    output [category, price] where category eq ${category} and price lte ${maxPrice}
`;
  return program.prepare(connection);
}

export function refused(collection: string, k: number, word: string) {
  // a name, an INT clause and a string: three VL001 errors, the tag would throw at run time
  return vecdsl`script refused
targets [ duckdb ]
c: count in ${collection} where title eq "about ${word}"
v: vector-search in ${collection} top ${k} query vector [1.0, 0.0] using embedding output [title]
`;
}

export function typo(embedding: number[]) {
  // a vecDSL error at its host position; the interpolation is bound and reported by nobody
  return vecdsl`script typo
targets [ duckdb ]
createItems: create collection items {
    primary id
    field id type int
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists
v: vector-search in items top 2 query vector ${embedding} using embeding output [id]
`;
}
