"""Fields that every grammar derivation of the class assigns, left out."""

from vecdsl_builder import Drop, OutputSpec, QueryInput, VectorSearch, vector

drop = Drop(name="dropOld")  # E: Missing named argument "target" for "Drop"
search = VectorSearch(collection="products", input=QueryInput(kind="vector", value=vector(0.1)), output=OutputSpec())  # E: Missing named argument "top_k" for "VectorSearch"
