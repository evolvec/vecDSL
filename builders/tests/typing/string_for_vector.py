"""A string where a vector literal is expected, and a number where a reference is expected."""

from vecdsl_builder import Count, QueryInput, vector

query = QueryInput(kind="vector", value="0.9, 0.1, 0.0")  # E: Argument "value" to "QueryInput" has incompatible type "str"
dense = vector("0.9", "0.1")  # E: Argument 1 to "vector" has incompatible type "str"; expected "float"
count = Count(collection=42)  # E: Argument "collection" to "Count" has incompatible type "int"; expected "str"
