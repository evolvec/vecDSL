"""Tests through the toolchain process. They run when VECDSL_CLI_JAR names the vecdsl-cli jar (or JAVA_HOME and a
`vecdsl_toolchain` package provide one) and are skipped otherwise."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from typing import Any

import pytest

from vecdsl import _driver, _load, vdbc
from vecdsl._toolchain import BRIDGE

ROOT = Path(__file__).resolve().parents[3]
CONFORMANCE = ROOT / "spec" / "conformance"
PROGRAMS = ROOT / "vdbc-tck" / "programs"

pytestmark = pytest.mark.skipif(not os.environ.get("VECDSL_CLI_JAR") or not CONFORMANCE.is_dir(),
                                reason="set VECDSL_CLI_JAR and run from the repository (spec/conformance)")


def sample(name: str) -> str:
    return (CONFORMANCE / name / "program.vecDSL").read_text(encoding="utf-8")


@pytest.fixture(scope="module", autouse=True)
def cache(tmp_path_factory: pytest.TempPathFactory) -> None:
    folder = tmp_path_factory.mktemp("cache")
    vdbc.connect("vecdsl:pinecone:", options={"cache.dir": str(folder)}).close()  # level Core (conftest.py)


def test_prepare_duckdb_demo() -> None:
    with vdbc._core_connection("duckdb") as connection:
        statement = connection.prepare(sample("duckdb_demo"))
        labels = [s.label for s in statement.statements()]
        assert labels[0] == "connectLocal" and "similar" in labels
        similar = statement.statement("similar")
        assert similar.kind is vdbc.ResultKind.ROWS and "queryVector" in similar.parameters
        assert statement.statement("connectLocal").kind is vdbc.ResultKind.SKIPPED
        info = statement._score_info("similar")
        assert info is not None and info.form == "similarity" and info.metric == "cosine"
        assert info.range == (-1, 1)
        assert [c.name for c in statement.columns("similar")]
        sha = connection.capabilities().coverage().sha256
        assert {e.coverage.index_sha256 for s in statement.statements() for e in s.provenance} == {sha}
        with pytest.raises(vdbc.CapabilityError) as raised:
            statement.execute("createProducts")
        assert raised.value.code == "VC005"


def test_rejected_program_errors_equal_check() -> None:
    with pytest.raises(vdbc.PrepareError) as raised:
        vdbc.prepare(sample("wf_recall_one"), "qdrant")
    projected = [d.to_ir_diagnostic() for d in raised.value.diagnostics if d.severity is vdbc.Severity.ERROR]
    import json
    expected = json.loads((CONFORMANCE / "wf_recall_one" / "diagnostics.json").read_text(encoding="utf-8"))
    assert projected == expected["diagnostics"]
    assert raised.value.code == "VV000"


def test_excluded_target_is_vc004_only() -> None:
    with pytest.raises(vdbc.PrepareError) as raised:
        vdbc.prepare(sample("qdrant_demo"), "milvus")
    assert raised.value.code == "VC004"
    assert {d.code for d in raised.value.diagnostics if d.severity is vdbc.Severity.ERROR} == {"VC004"}


def test_binding_and_preflight() -> None:
    with vdbc._core_connection("duckdb") as connection:
        statement = connection.prepare((PROGRAMS / "T-BIND-3" / "program.vecDSL").read_text(encoding="utf-8"))
        with pytest.raises(vdbc.BindingError) as missing:
            statement.execute("similar")
        assert missing.value.code == "VB003" and missing.value.parameter == "queryVector"
        statement.bind("queryVector", [0.1, 0.2, 0.3, 0.4])
        with pytest.raises(vdbc.CapabilityError) as core:
            statement.execute("similar")
        assert core.value.code == "VC005"
        with pytest.raises(vdbc.BindingDataError) as dimension:
            statement.bind("queryVector", [0.1])
        assert dimension.value.code == "VB005"
        with pytest.raises(vdbc.BindingError) as unknown:
            statement.bind("nope", 1)
        assert unknown.value.code == "VB001"


def test_concealed_policy_and_pending(tmp_path: Path) -> None:  # tmp_path
    text = (PROGRAMS / "T-PREP-5" / "program.vecDSL").read_text(encoding="utf-8")
    with vdbc._core_connection("duckdb") as connection:
        denied = connection.prepare(text, concealed=vdbc.ConcealedPolicy.DENY)
        assert any(d.code == "VC006" and d.construct == "VectorSearch.bounds" for d in denied.diagnostics())
        with pytest.raises(vdbc.CapabilityError) as raised:
            denied.execute("similar")
        assert raised.value.code == "VC006"
        allowed = connection.prepare(text)
        assert not any(d.code == "VC006" for d in allowed.diagnostics())
    # No shipped row is pending; a child process whose toolchain and core read the synthetic coverage index
    # of the TCK (Snapshot.scope pending) prepares T-PREP-4 at level Core
    sys.path.insert(0, str(ROOT / "vdbc-tck" / "tools"))
    import pending_fixture
    folder = pending_fixture.write(tmp_path / "pending")
    script = ("import json, sys\nfrom pathlib import Path\nfrom vecdsl import vdbc\n"
              "with vdbc._core_connection('qdrant') as connection:\n"
              "    pending = connection.prepare(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
              "    report = pending.report()\n"
              "    print(json.dumps({'codes': [d.code for d in pending.statement('grouped').findings],"
              "                      'runnable': report.runnable, 'similar': report.statements[1].runnable}))\n")
    child = subprocess.run([sys.executable, "-c", script, str(PROGRAMS / "T-PREP-4" / "program.vecDSL")],
                           env={**os.environ, pending_fixture.OVERLAY_ENV: str(folder)}, capture_output=True, text=True,
                           timeout=600, check=False)
    assert child.returncode == 0, child.stderr[-3000:]
    answer = json.loads(child.stdout.strip().splitlines()[-1])
    assert answer["codes"].count("VC002") == 1 and not answer["runnable"] and answer["similar"], answer


def test_secret_literals_warn() -> None:
    literal = vdbc.prepare((PROGRAMS / "T-SEC-1" / "literal.vecDSL").read_text(encoding="utf-8"), "duckdb")
    assert sum(1 for d in literal.diagnostics() if d.code == "VN002") == 3
    environment = vdbc.prepare((PROGRAMS / "T-SEC-1" / "env.vecDSL").read_text(encoding="utf-8"), "duckdb")
    assert not any(d.code == "VN002" for d in environment.diagnostics())


def test_ir_version_range() -> None:
    import json
    document = json.loads((PROGRAMS / "T-VER-1" / "ir-2.0.json").read_text(encoding="utf-8"))
    with vdbc._core_connection("duckdb") as connection:
        with pytest.raises(vdbc.PrepareError) as raised:
            connection.prepare_ir(document)
        assert raised.value.code == "VV002"
        accepted = connection.prepare_ir(json.loads((PROGRAMS / "T-VER-1" / "ir-1.0.json").read_text(encoding="utf-8")))
        assert accepted.text


def test_one_process_reused_and_serialized() -> None:
    vdbc.prepare(sample("duckdb_demo"), "duckdb")
    pid = BRIDGE.pid
    starts = BRIDGE.starts
    errors: list[BaseException] = []

    def run(name: str, target: str) -> None:
        try:
            vdbc.prepare(sample(name), target)
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=run, args=("duckdb_full", "duckdb")),
               threading.Thread(target=run, args=("qdrant_full", "qdrant"))]
    begin = len(BRIDGE.served)
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert BRIDGE.pid == pid and BRIDGE.starts == starts
    served = BRIDGE.served[begin:]
    assert all(served[i].end_ns <= served[i + 1].begin_ns for i in range(len(served) - 1))


def test_versions_report_toolchain_and_host() -> None:
    import platform
    versions = vdbc.capabilities("duckdb").versions()
    assert versions.toolchain == "0.1.0" and versions.vdbc == "0.1" and versions.host == platform.python_version()
    assert versions.vecdsl_range == ">=1.0,<2.0" and versions.ir.split(".")[0] == "1"  # D21: any IR 1.x


def test_generator_failure_is_a_finding_not_a_rejection(monkeypatch: pytest.MonkeyPatch) -> None:
    import re

    from vecdsl import _toolchain

    # No sample makes a generator fail (the Weaviate generator refuses sparse literals instead of
    # stopping), so the toolchain's answer to a generator that throws is given here: a failed step (-32000) on the
    # request that generates; every other request goes to the toolchain. Vespa has no driver.
    original = vdbc.BRIDGE.request

    def request(method: str, params: dict[str, Any] | None = None, end: float | None = None) -> dict[str, Any]:
        if method == "prepare" and (params or {}).get("generate"):
            raise _toolchain.ToolchainFailure("the generator failed: IllegalStateException", rpc_code=-32000)
        return original(method, params)

    monkeypatch.setattr(vdbc.BRIDGE, "request", request)
    text = re.sub(r"(?m)^targets \[[^\]]*\]$", "targets [ oracledb ]", sample("pinecone_full"))
    with vdbc.connect("vecdsl:oracledb:") as connection:
        statement = connection.prepare(text)
        unplanned = [d for d in statement.diagnostics() if d.code == "VI000"]
        assert len(unplanned) == 1 and unplanned[0].severity is vdbc.Severity.WARNING
        assert any(d.code == "VC001" for d in statement.diagnostics())
        assert not statement.report().runnable
        with pytest.raises(vdbc.DriverInternalError) as raised:
            statement.execute(1)
        assert raised.value.code == "VI000"


# ---------------------------------------------------------------- a fake driver (level Execute without a vendor SDK)


class FakeDriver:
    """A fake driver for pinecone that counts the plans it receives (the real one, is hidden from the test)."""

    def __init__(self) -> None:
        self.plans: list[Any] = []

    def descriptor(self) -> _driver.Descriptor:
        return _driver.Descriptor("pinecone", "0.0.1", _driver.sdk_info("pinecone", "pinecone>=7.0,<8"),
                                  vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=True)

    def accepts(self, url: str) -> bool:
        return url.startswith("vecdsl:pinecone:")

    def open(self, url: str, options: Any, env: Any) -> _driver.Session:
        return _driver.Session(True, {"rows": 3}, {"rows": 3})

    def wrap(self, client: Any, options: Any) -> _driver.Session:
        return _driver.Session(False, client, client)

    def execute(self, session: Any, plan: Any, bindings: Any, context: Any) -> Any:
        self.plans.append(plan)
        return plan.compiled(session.runtime_client, bindings)

    def translate(self, error: BaseException) -> _driver.VendorFailure:
        return _driver.VendorFailure("VE000", False, None, str(error))

    def server_version(self, session: Any) -> str | None:
        return "fake 1"

    def close(self, session: Any) -> None:
        return None


def test_fake_driver_without_its_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDriver()
    monkeypatch.setattr(vdbc, "_driver_for", lambda vendor: vdbc._new(vdbc.Driver)._init(fake)
                        if vendor == "pinecone" else None)
    # the real Pinecone driver installs the runtime: hide it, as for a driver that does not ship it
    real_find_spec = _load.importlib.util.find_spec
    monkeypatch.setattr(_load.importlib.util, "find_spec", lambda name, *rest: None if name == "vecdsl_pinecone_runtime"
                        else real_find_spec(name, *rest))
    text = sample("pinecone_demo")
    with vdbc.connect("vecdsl:pinecone:fake") as connection:
        assert connection.capabilities().versions().server == "fake 1"
        assert connection.capabilities().features() is not None
        statement = connection.prepare(text)
        warning = next(d for d in statement.diagnostics() if d.code == "VI000")
        assert warning.severity is vdbc.Severity.WARNING and warning.detail in ("vecdsl.core.runtime",
                                                                               "vecdsl.core.import")
        assert not statement.report().runnable
        clean = next(s.index for s in statement.statements() if s.kind is not vdbc.ResultKind.SKIPPED and not any(
            d.code in ("VC001", "VC002", "VC003") for d in s.findings))
        with pytest.raises(vdbc.DriverInternalError) as raised:
            statement.execute(clean)
        assert raised.value.code == "VI000"
    assert fake.plans == []


NULL_PROGRAM = """script nullParameters
targets [ duckdb ]
param cat : text = null
param anyCat : json = "a"
param cats : json = ["a"]
connectLocal: create connection local uri "duckdb://:memory:"
createItems: create collection items { primary id field id type int field cat type varchar vector-field v type float_vector dim 2 } if-not-exists
byCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat eq $cat
notCat: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat neq $anyCat
inCats: vector-search in items top 2 query vector [1.0, 0.0] using v output [id] where cat not_in $cats
"""


def test_a_null_bound_to_a_compared_parameter_is_refused_in_the_preflight_check() -> None:
    """a parameter bound to null in eq, neq, in or not_in gets the code and message of the check-time refusal of a
    comparison with null (VV000, detail wf.cmp.nullLiteral), before any vendor call; a value passes on to VC005."""
    with vdbc._core_connection("duckdb") as connection:
        statement = connection.prepare(NULL_PROGRAM)
        for label, name, value in (("byCat", None, None), ("notCat", "anyCat", None), ("inCats", "cats", ["a", None])):
            if name is not None:
                statement.bind(name, value)
            with pytest.raises(vdbc.PrepareError) as refused:
                statement.execute(label)
            assert refused.value.code == "VV000"
            assert refused.value.diagnostics[0].detail == "wf.cmp.nullLiteral"
            assert str(refused.value) == "comparison with null is constant; use is_null or is_not_null"
            assert refused.value.diagnostics[0].statement_label == label
        statement.bind("cat", "a").bind("anyCat", "b").bind("cats", ["a", "b"])
        for label in ("byCat", "notCat", "inCats"):
            with pytest.raises(vdbc.CapabilityError) as core:
                statement.execute(label)
            assert core.value.code == "VC005"
