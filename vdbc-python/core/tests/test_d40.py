"""D40: the SPI gives a driver the kind of each child of a BATCH plan (`vecdsl.spi.kind_of`), and
the core checks the VDBC version and vecDSL range a driver declares itself, never values it inherits from the core
(SPEC 5, item 10)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from vecdsl import _driver, _ir, spi, vdbc

ROOT = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------- the kind of a child of a BATCH plan


def test_kind_of_answers_the_table_of_spec_6_5() -> None:
    for kind, classes in _ir.KINDS.items():
        for cls in classes:
            assert spi.kind_of({"$type": cls}) is vdbc.ResultKind(kind), cls
    connection = {"$type": "Create", "definition": {"$type": "Connection", "name": "c"}}
    assert spi.kind_of(connection) is vdbc.ResultKind.SKIPPED
    assert spi.kind_of({"$type": "Create", "definition": {"$type": "Collection"}}) is vdbc.ResultKind.DONE
    assert spi.kind_of({"$type": "NoSuchConstruct"}) is vdbc.ResultKind.DONE


def test_kind_of_gives_each_child_of_a_batch_plan_the_kind_the_core_gives_it() -> None:
    batch = {"$type": "BatchQuery", "queries": [{"$type": "VectorSearch"}, {"$type": "Count"}, {"$type": "GetById"}]}
    transaction = {"$type": "Transaction", "methods": [{"$type": "Insert"}, {"$type": "Delete"}, {"$type": "Scroll"}]}
    for node, member in ((batch, "queries"), (transaction, "methods")):
        assert spi.kind_of(node) is vdbc.ResultKind.BATCH
        assert [spi.kind_of(child) for child in node[member]] == vdbc._child_kinds(node)


def test_kind_of_is_declared_in_the_spi_sketch() -> None:
    sketch = (ROOT / "vdbc/api/python/vecdsl/spi.pyi").read_text(encoding="utf-8")
    assert re.search(r"^def kind_of\(node: Mapping\[str, JsonValue\]\) -> ResultKind:", sketch, re.MULTILINE)


# ---------------------------------------------------------------- the versions a driver declares


class Declaring:
    """A driver that declares the given VDBC version and vecDSL range; open records that the core let it open."""

    def __init__(self, **declared: str) -> None:
        self.declared = declared
        self.opened = 0

    def descriptor(self) -> _driver.Descriptor:
        return _driver.Descriptor("pinecone", "0.0.1", _driver.sdk_info("pinecone", "pinecone>=7.0,<8"),
                                  **self.declared)

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=True)

    def accepts(self, url: str) -> bool:
        return url.startswith("vecdsl:pinecone:")

    def open(self, url: str, options: Any, env: Any) -> _driver.Session:
        self.opened += 1
        return _driver.Session(True, object(), None)

    def wrap(self, client: Any, options: Any) -> _driver.Session:
        return _driver.Session(False, client, client)

    def execute(self, session: Any, plan: Any, bindings: Any, context: Any) -> Any:
        return None

    def is_valid(self, session: Any, timeout_ms: Any = None) -> bool:
        return True

    def translate(self, error: BaseException) -> _driver.VendorFailure:
        return _driver.VendorFailure("VE000", False, None, str(error))

    def server_version(self, session: Any) -> str | None:
        return None

    def close(self, session: Any) -> None:
        pass


def install(monkeypatch: pytest.MonkeyPatch, fake: Declaring) -> None:
    monkeypatch.setattr(vdbc, "_driver_for", lambda vendor: vdbc._new(vdbc.Driver)._init(fake)
                        if vendor == "pinecone" else None)


def refused(fake: Declaring) -> vdbc.Error:
    with pytest.raises(vdbc.InternalError) as caught:
        vdbc.connect("vecdsl:pinecone:x")
    assert fake.opened == 0
    return caught.value


def test_a_driver_of_another_vdbc_version_is_refused_with_vi000(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Declaring(vdbc_version="0.2", vecdsl_range=">=1.0,<2.0")
    install(monkeypatch, fake)
    error = refused(fake)
    assert error.code == "VI000" and "implements VDBC 0.2" in str(error)


def test_a_driver_whose_vecdsl_range_excludes_the_core_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Declaring(vdbc_version="0.1", vecdsl_range=">=2.0,<3.0")
    install(monkeypatch, fake)
    assert refused(fake).code == "VI000"


def test_a_driver_that_declares_no_versions_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """before D40 the toolkit's Descriptor lent the core's own values, so this driver passed every check."""
    fake = Declaring()
    install(monkeypatch, fake)
    error = refused(fake)
    assert error.code == "VI000" and "declares no VDBC version" in str(error)


def test_a_driver_that_declares_the_core_s_versions_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Declaring(vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")
    install(monkeypatch, fake)
    with vdbc.connect("vecdsl:pinecone:x"):
        pass
    assert fake.opened == 1


def test_the_toolkit_descriptor_lends_no_version() -> None:
    descriptor = _driver.Descriptor("x", "0.0.1", _driver.sdk_info("x", "x>=1,<2"))
    assert descriptor.vdbc_version == "" and descriptor.vecdsl_range == ""


def test_every_python_driver_of_the_tree_declares_its_own_versions() -> None:
    packages = sorted((ROOT / "vdbc-python/drivers").glob("*/src/vecdsl_driver_*/__init__.py"))
    if not packages:
        pytest.skip("no Python driver in this tree")
    missing = []
    for path in packages:
        source = path.read_text(encoding="utf-8")
        if not (re.search(r'\bvdbc_version="\d+\.\d+"', source) and re.search(r'\bvecdsl_range="[^"]+"', source)):
            missing.append(path.parent.name)
        if re.search(r"\b_ir\b", source):
            missing.append(f"{path.parent.name} (imports vecdsl._ir)")
    assert missing == []
