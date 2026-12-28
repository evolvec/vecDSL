"""Synthetic repositories for the tests of the architecture check: a driver per host that passes every rule, into which
a test writes one violation at a time."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
REPO = TOOL.parents[1]
sys.path.insert(0, str(TOOL))

PY_DRIVER = '''"""vecdsl-driver-acme: a clean driver."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vecdsl import _driver, vdbc
from vecdsl._driver import Descriptor, Session, VendorFailure

__version__ = "0.1.0"
VENDOR = "acme"
SUPPORTED = "acme-sdk>=1,<2"
_OPTIONS = ("apiKeyEnv", "timeoutSeconds")


def _runtime():
    import vecdsl_acme_runtime as runtime
    return runtime


class AcmeDriver:
    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info("acme-sdk", SUPPORTED))

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False)

    def accepts(self, url: str) -> bool:
        return url.startswith("vecdsl:acme:")

    def open(self, url: str, options: Mapping[str, Any], env) -> Session:
        key = env(str(options.get("apiKeyEnv") or "VECDSL_ACME_API_KEY"))
        client = _runtime().connect(url, api_key=key)
        return Session(True, client, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        return Session(False, client, client, [])

    def execute(self, session: Session, plan: Any, bindings: Mapping[str, Any], context: Any) -> Any:
        return plan.compiled(session.runtime_client, bindings)

    def translate(self, error: BaseException) -> VendorFailure:
        return VendorFailure("VE000", False, type(error).__name__, str(error))

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        return True

    def server_version(self, session: Session) -> str | None:
        return None

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()


driver = AcmeDriver()
'''

TS_DRIVER = '''// @vecdsl/driver-acme: a clean driver.
import { driverError, driverFeatures, type CoreVendorDriver, type Session } from "@vecdsl/driver";

export const VERSION = "0.1.0";
export const VENDOR = "acme";
export const SDK_PACKAGE = "acme-sdk";
const OPTIONS = ["apiKeyEnv", "timeoutSeconds"] as const;

function runtime(): { connect(uri: string): Promise<unknown> } {
  return require("./runtime/vecdslAcmeRuntime.js");
}

export const driver: CoreVendorDriver = {
  descriptor() {
    return { vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: null,
      conformance: "VDBC Execute" } as never;
  },
  features() {
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },
  accepts(url: string): boolean {
    return url.startsWith("vecdsl:acme:");
  },
  async open(url, options, env): Promise<Session> {
    const key = env(String(options.apiKeyEnv || "VECDSL_ACME_API_KEY"));
    const client = await runtime().connect(url + (key ?? ""));
    return { owned: true, client, runtimeClient: client, settings: [] };
  },
  async wrap(client, options): Promise<Session> {
    if (Object.keys(options).length > 0) throw driverError("VN000", "no options");
    return { owned: false, client, runtimeClient: client, settings: [] };
  },
  async execute(session, plan, bindings, context) {
    return await plan.compiled(session.runtimeClient, bindings);
  },
  translate(error: unknown) {
    return { code: "VE000", transient: false, vendorCode: null, vendorMessage: String(error) };
  },
  async isValid(session): Promise<boolean> {
    return session.client !== null;
  },
  async serverVersion(): Promise<string | null> {
    return null;
  },
  async close(): Promise<void> {},
};
'''

JAVA_DRIVER = '''/*
 * vecdsl-driver-acme for Java: a clean driver.
 */
package org.ftn.vecdsl.vdbc.driver.acme;

import java.util.List;
import java.util.Map;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

public final class AcmeDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "acme";
	private static final List<String> OPTIONS = List.of("apiKeyEnv", "timeoutSeconds");

	@Override
	public Descriptor descriptor() {
		return null;
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return null;
	}

	@Override
	public boolean accepts(String url) {
		return url.startsWith("vecdsl:acme:");
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		String key = env.apply(String.valueOf(options.getOrDefault("apiKeyEnv", "VECDSL_ACME_API_KEY")));
		return null;
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		return null;
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		try {
			return (RawResult) plan.compiled().invoke(session.runtimeClient(), bindings);
		} catch (Throwable e) {
			throw new IllegalStateException(e);
		}
	}

	@Override
	public VendorFailure translate(Throwable error) {
		return new VendorFailure("VE000", false, error.getClass().getSimpleName(), String.valueOf(error.getMessage()));
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		return true;
	}

	@Override
	public String serverVersion(Session session) {
		return null;
	}

	@Override
	public void close(Session session) {
	}
}
'''

BUILD = {
    "python": ("pyproject.toml", '[project]\nname = "vecdsl-driver-acme"\ndependencies = ["vecdsl>=0.2.0,<0.3", '
                                 '"acme-sdk>=1,<2"]\n'),
    "typescript": ("package.json", json.dumps({"name": "@vecdsl/driver-acme", "dependencies": {"acme-sdk": "~1.0.0"},
                                               "peerDependencies": {"@vecdsl/driver": ">=0.1.0 <0.2.0"}})),
    "java": ("pom.xml", "<project><dependencies><dependency><groupId>io.github.evolvec.vecdsl</groupId>"
                        "<artifactId>vecdsl-driver</artifactId></dependency></dependencies></project>\n"),
}
HAND = {
    "python": "src/vecdsl_driver_acme/__init__.py",
    "typescript": "src/index.ts",
    "java": "src/main/java/org/ftn/vecdsl/vdbc/driver/acme/AcmeDriver.java",
}
RUNTIME = {
    "python": ("src/vecdsl_acme_runtime.py", "def connect(url, api_key=None):\n    return object()\n"),
    "typescript": ("runtime/vecdslAcmeRuntime.ts", "export async function connect(uri: string) { return {}; }\n"),
    "java": ("src/main/java/org/ftn/vecdsl/vdbc/driver/acme/runtime/AcmeRuntime.java",
             "package org.ftn.vecdsl.vdbc.driver.acme.runtime;\npublic final class AcmeRuntime {\n}\n"),
}
CLEAN = {"python": PY_DRIVER, "typescript": TS_DRIVER, "java": JAVA_DRIVER}
SYNC = {
    "python": ("vdbc-python/drivers/tools/sync_runtime.py", 'SHAPES = ("mongodb", "opensearch")\n'),
    "typescript": ("vdbc-typescript/drivers/tools/sync_runtime.mjs", 'const SHAPES = ["mongodb", "opensearch"];\n'),
    "java": ("vdbc-java/drivers/tools/sync_runtime.py", 'VENDORS = {"acme": "Acme"}\n'),
}


def make_repo(hosts: tuple[str, ...] = ("python", "typescript", "java"), overrides: dict[str, str] | None = None,
              vendor: str = "acme") -> Path:
    """A repository with one clean driver per host (vendor acme); overrides maps a host to the driver's source."""
    root = Path(tempfile.mkdtemp(prefix="archcheck "))  # a space in the path, as on Windows
    (root / "vdbc").mkdir()
    for host in hosts:
        base = root / f"vdbc-{host}" / "drivers" / vendor
        name, text = BUILD[host]
        (base).mkdir(parents=True)
        (base / name).write_text(text.replace("acme", vendor), encoding="utf-8")
        source = (overrides or {}).get(host, CLEAN[host])
        path = base / HAND[host].replace("acme", vendor)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        rel, text = RUNTIME[host]
        path = base / rel.replace("acme", vendor).replace("Acme", vendor.capitalize())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        rel, text = SYNC[host]
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace("acme", vendor).replace("Acme", vendor.capitalize()), encoding="utf-8")
    return root


def findings(root: Path):
    from archcheck import model, rules
    return rules.check_all(root, model.discover(root))
