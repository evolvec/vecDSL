"""A metric that EMetric does not have, and a vendor id that VendorId does not have."""

from vecdsl_builder import Script, VectorField

field = VectorField(name="embedding", type="float_vector", metric="cosin")  # E: Argument "metric" to "VectorField" has incompatible type "Literal['cosin']"
script = Script(name="p", targets=["duckdbb"])  # E: List item 0 has incompatible type "Literal['duckdbb']"
