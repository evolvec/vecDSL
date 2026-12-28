"""Find the passages that answer a question and build the prompt for a language model (retrieval-augmented generation)."""

import hashlib
import math
import re

from vecdsl import vdbc

PASSAGES = [
    "Employees have 25 days of paid vacation per year.",
    "Vacation requests go to the team lead at least two weeks in advance.",
    "The office is closed between Christmas and New Year.",
    "Laptops are replaced every four years.",
]
QUESTION = "How many days of vacation do employees have?"
SIZE = 64

PROGRAM = """
script handbook
param rows : records
param q : vector

create collection passages {
    primary id
    field id type int
    field body type varchar
    vector-field embedding type float_vector dim 64 metric cosine
}

insert into passages from-param $rows wait

relevant: vector-search in passages top 2 query vector $q using embedding output [body]
"""


def embed(text: str) -> list[float]:
    """Counts words in 64 buckets, so that the example needs no model. Use a real embedding model in your application."""
    vector = [0.0] * SIZE
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % SIZE] += 1.0
    length = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / length for x in vector]


with vdbc.connect("vecdsl:duckdb::memory:") as connection:
    statement = connection.prepare(PROGRAM)
    statement.bind("rows", [{"id": i, "body": text, "embedding": embed(text)} for i, text in enumerate(PASSAGES, 1)])
    statement.bind("q", embed(QUESTION))
    hits = statement.execute()["relevant"].rows()

    context = "\n".join(f"- {hit.fields['body']}" for hit in hits)
    print(f"Answer the question from these passages only.\n\n{context}\n\nQuestion: {QUESTION}")
    # Send this text to the language model of your choice.
