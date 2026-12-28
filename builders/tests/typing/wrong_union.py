"""A node that the union of the field does not admit."""

from vecdsl_builder import Count, Create, Insert, PayloadField, Script, VectorSearch, QueryInput, vector

create = Create(definition=Insert(collection="products", source=None))  # E: Argument "definition" to "Create" has incompatible type "Insert"
search = VectorSearch(collection="products", top_k=3, input=QueryInput(kind="vector", value=vector(0.1)), output=PayloadField(name="x", type="int"))  # E: Argument "output" to "VectorSearch" has incompatible type "PayloadField"; expected "OutputSpec"
script = Script(name="p", methods=[Count(collection="products"), PayloadField(name="x", type="int")])  # E: List item 1 has incompatible type "PayloadField"
