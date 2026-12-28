"""Every rule of D38 against a clean synthetic driver per host and against one violation at a time. A violation marked
"real" is copied from a driver of the repository (file and line in the comment)."""

from __future__ import annotations

import unittest

from helpers import CLEAN, findings, make_repo


def rules_of(host: str, source: str) -> set[tuple[str, str]]:
    root = make_repo((host,), {host: source})
    return {(f.rule, f.symbol) for f in findings(root)}


def inject_py(text: str, before: str = "\nclass AcmeDriver:") -> str:
    return CLEAN["python"].replace(before, "\n" + text + "\n" + before, 1)


def inject_ts(text: str, before: str = "\nexport const driver") -> str:
    return CLEAN["typescript"].replace(before, "\n" + text + "\n" + before, 1)


def inject_java(text: str, before: str = "\n\t@Override\n\tpublic VendorFailure translate") -> str:
    return CLEAN["java"].replace(before, "\n" + text + "\n" + before, 1)


class CleanDrivers(unittest.TestCase):
    def test_clean_drivers_have_no_finding(self):
        root = make_repo()
        self.assertEqual([(f.rule, f.driver, f.symbol) for f in findings(root)], [])

    def test_crlf_line_ends_change_nothing(self):
        lf = {(f.rule, f.symbol, f.line) for f in findings(make_repo((), {}))}
        sources = {h: CLEAN[h].replace("        return None\n", "        print(1)\n        return None\n", 1)
                   if h == "python" else CLEAN[h] for h in CLEAN}
        a = {(f.rule, f.symbol, f.line) for f in findings(make_repo(overrides=sources))}
        crlf = {h: text.replace("\n", "\r\n") for h, text in sources.items()}
        b = {(f.rule, f.symbol, f.line) for f in findings(make_repo(overrides=crlf))}
        self.assertEqual(lf, set())
        self.assertEqual(a, b)
        self.assertIn(("ARCH-LOG", "call print", 50), b)


class Python(unittest.TestCase):
    def test_import_of_a_core_internal(self):
        # real: vdbc-python/drivers/qdrant/src/vecdsl_driver_qdrant/__init__.py:34 (all fourteen drivers)
        src = CLEAN["python"].replace("from vecdsl import _driver, vdbc", "from vecdsl import _driver, _ir, vdbc")
        self.assertIn(("ARCH-IMPORT", "import vecdsl._ir"), rules_of("python", src))

    def test_import_of_the_toolchain_and_its_bridge(self):
        self.assertIn(("ARCH-IMPORT", "import vecdsl._toolchain"), rules_of("python", inject_py(
            "from vecdsl._toolchain import Toolchain")))
        self.assertIn(("ARCH-IMPORT", "import vecdsl_toolchain"), rules_of("python", inject_py("import vecdsl_toolchain")))

    def test_the_driver_toolkit_and_public_api_are_allowed(self):
        self.assertEqual(rules_of("python", inject_py("from vecdsl import spi\nfrom vecdsl.vdbc import ResultKind")),
                         set())

    def test_process(self):
        got = rules_of("python", inject_py("import subprocess\n\ndef _gen():\n    subprocess.run(['vecdsl', 'gen'])"))
        self.assertIn(("ARCH-PROCESS", "import subprocess"), got)
        self.assertIn(("ARCH-PROCESS", "call subprocess.run"), got)

    def test_retry_loop_real(self):
        # real: vdbc-python/drivers/duckdb/src/vecdsl_driver_duckdb/__init__.py:159-170 (_end_aborted)
        got = rules_of("python", inject_py('''def _end_aborted(connection):
    for _ in range(3):
        try:
            connection.execute("ROLLBACK")
            return
        except Exception as error:
            lowered = str(error).lower()
            if "no transaction" in lowered:
                return'''))
        self.assertIn(("ARCH-RETRY", "loop in _end_aborted"), got)

    def test_retry_by_name_and_by_continue(self):
        got = rules_of("python", inject_py('''def _call(f):
    retries = 0
    while True:
        try:
            return f()
        except OSError:
            retries += 1
            continue'''))
        self.assertIn(("ARCH-RETRY", "name retries"), got)
        self.assertIn(("ARCH-RETRY", "loop in _call"), got)

    def test_alternatives_are_not_a_retry(self):
        # real shape: vdbc-python/drivers/vespa/src/vecdsl_driver_vespa/__init__.py:247 (two endpoints, each once)
        got = rules_of("python", inject_py('''def _version(client):
    for base in (client.config_url, client.url):
        try:
            status = client.request("GET", base)
        except OSError:
            continue
        if status:
            return status
    return None'''))
        self.assertNotIn("ARCH-RETRY", {r for r, _ in got})

    def test_cache(self):
        got = rules_of("python", inject_py('''import functools

_SEEN = {}


@functools.lru_cache(maxsize=None)
def _plan_of(text):
    _SEEN[text] = 1
    return text'''))
        self.assertIn(("ARCH-CACHE", "decorator functools.lru_cache on _plan_of"), got)
        self.assertIn(("ARCH-CACHE", "module state _SEEN"), got)

    def test_pool(self):
        got = rules_of("python", inject_py("from concurrent.futures import ThreadPoolExecutor\n_POOL = "
                                           "ThreadPoolExecutor(4)"))
        self.assertIn(("ARCH-POOL", "import concurrent.futures"), got)
        self.assertIn(("ARCH-POOL", "call ThreadPoolExecutor"), got)

    def test_logging(self):
        got = rules_of("python", inject_py("import logging\n\ndef _log(plan):\n    logging.info(plan.ir)\n    "
                                           "print(plan.ir)"))
        self.assertIn(("ARCH-LOG", "import logging"), got)
        self.assertIn(("ARCH-LOG", "call logging.info"), got)
        self.assertIn(("ARCH-LOG", "call print"), got)

    def test_secret_option(self):
        src = CLEAN["python"].replace('options.get("apiKeyEnv")', 'options.get("apiKey")').replace(
            '_OPTIONS = ("apiKeyEnv", "timeoutSeconds")', '_OPTIONS = ("apiKey", "timeoutSeconds")')
        got = rules_of("python", src)
        self.assertIn(("ARCH-SECRET", "option apiKey"), got)
        self.assertNotIn(("ARCH-SECRET", "option tokenHeader"), rules_of("python", CLEAN["python"].replace(
            '_OPTIONS = ("apiKeyEnv", "timeoutSeconds")', '_OPTIONS = ("tokenEnv", "tokenHeader")')))

    def test_sleep_and_visibility(self):
        got = rules_of("python", inject_py('''import time

def _visible(client):
    client.indices.refresh(index="x")
    client.search(index="x", refresh=True)
    time.sleep(1)'''))
        self.assertIn(("ARCH-SLEEP", "call time.sleep"), got)
        self.assertIn(("ARCH-VISIBILITY", "call refresh"), got)
        self.assertIn(("ARCH-VISIBILITY", "argument refresh"), got)

    def test_plan_fields(self):
        got = rules_of("python", CLEAN["python"].replace("return plan.compiled(", "_ = plan.text\n        return "
                                                                                    "plan.compiled("))
        self.assertIn(("ARCH-PLAN", "plan.text"), got)

    def test_execute_must_call_compiled(self):
        got = rules_of("python", CLEAN["python"].replace("return plan.compiled(session.runtime_client, bindings)",
                                                         "return session.client.search(bindings)"))
        self.assertIn(("ARCH-COMPILED", "execute"), got)

    def test_public_surface_real(self):
        # real: vdbc-python/drivers/qdrant/src/vecdsl_driver_qdrant/__init__.py:63 (is_local)
        got = rules_of("python", inject_py("def is_local(client):\n    return False"))
        self.assertIn(("ARCH-SPI", "public is_local"), got)
        self.assertEqual(rules_of("python", inject_py("def _is_local(client):\n    return False")), set())

    def test_extra_public_method_on_the_driver_class(self):
        got = rules_of("python", CLEAN["python"].replace("    def close(self", "    def reset(self):\n        "
                                                                                 "pass\n\n    def close(self"))
        self.assertIn(("ARCH-SPI", "method AcmeDriver.reset"), got)


class TypeScript(unittest.TestCase):
    def test_import_of_the_internal_entry_real(self):
        # real: vdbc-typescript/drivers/qdrant/src/index.ts:38 (all twelve drivers)
        got = rules_of("typescript", inject_ts('import { ir } from "@vecdsl/driver/internal";'))
        self.assertIn(("ARCH-IMPORT", "import @vecdsl/driver/internal"), got)

    def test_import_in_a_comment_or_string_is_not_an_import(self):
        got = rules_of("typescript", inject_ts('// import { ir } from "@vecdsl/driver/internal";\n'
                                               'const NOTE = `from "@vecdsl/driver/internal"`;'))
        self.assertEqual(got, set())

    def test_process_and_pool(self):
        got = rules_of("typescript", inject_ts('import { spawn } from "node:child_process";\n'
                                               'const agent = new https.Agent({ keepAlive: true });'))
        self.assertIn(("ARCH-PROCESS", "import node:child_process"), got)
        self.assertIn(("ARCH-POOL", "new Agent"), got)

    def test_retry_real(self):
        # real: vdbc-typescript/drivers/duckdb/src/index.ts:232-242 (endAborted)
        got = rules_of("typescript", inject_ts('''async function endAborted(connection: { run(s: string): Promise<void> }) {
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await connection.run("ROLLBACK");
      return;
    } catch (error) {
      const lowered = String(error).toLowerCase();
      if (lowered.includes("no transaction")) return;
    }
  }
}'''))
        self.assertIn(("ARCH-RETRY", "name attempt"), got)
        self.assertIn(("ARCH-RETRY", "loop in endAborted"), got)

    def test_for_of_over_alternatives_is_not_a_retry(self):
        got = rules_of("typescript", inject_ts('''async function version(client: { request(a: string): Promise<number> },
    bases: string[]) {
  for (const base of bases) {
    try {
      return await client.request(base);
    } catch {
      continue;
    }
  }
  return null;
}'''))
        self.assertNotIn("ARCH-RETRY", {r for r, _ in got})

    def test_module_state(self):
        got = rules_of("typescript", inject_ts('''let lastPlan: unknown = null;
const RESULTS = new Map<string, unknown>();
const CODES = new Set(["E1", "E2"]);
function remember(key: string, value: unknown) { RESULTS.set(key, value); lastPlan = value; }'''))
        self.assertIn(("ARCH-CACHE", "module let lastPlan"), got)
        self.assertIn(("ARCH-CACHE", "module Map RESULTS"), got)
        self.assertNotIn(("ARCH-CACHE", "module Set CODES"), got)

    def test_logging_sleep_visibility(self):
        got = rules_of("typescript", inject_ts('''async function visible(client: any) {
  console.log("statement", client);
  await client.indices.refresh({ index: "x" });
  await client.index({ index: "x", refresh: true, document: {} });
  await new Promise((resolve) => setTimeout(resolve, 100));
}'''))
        self.assertIn(("ARCH-LOG", "console.log"), got)
        self.assertIn(("ARCH-VISIBILITY", "call refresh"), got)
        self.assertIn(("ARCH-VISIBILITY", "property refresh"), got)
        self.assertIn(("ARCH-SLEEP", "setTimeout"), got)

    def test_secret_option(self):
        src = CLEAN["typescript"].replace("options.apiKeyEnv", "options.password")
        self.assertIn(("ARCH-SECRET", "option password"), rules_of("typescript", src))

    def test_plan_fields_and_compiled(self):
        src = CLEAN["typescript"].replace("return await plan.compiled(session.runtimeClient, bindings);",
                                          "return await (session.client as any).query(plan.source, bindings);")
        got = rules_of("typescript", src)
        self.assertIn(("ARCH-PLAN", "plan.source"), got)
        self.assertIn(("ARCH-COMPILED", "execute"), got)

    def test_exports_real(self):
        # real: vdbc-typescript/drivers/qdrant/src/index.ts (installedVersion, adapt; open item BH-OI-2)
        got = rules_of("typescript", inject_ts('''export function installedVersion(name: string): string | null { return name; }
export interface QdrantClientLike { close(): void; }
export const DEFAULT_PORT = 6333;
export const SETTINGS = ["a", "b"] as const;
export const CLOSED: unique symbol = Symbol.for("vecdsl.driver.closed");'''))
        self.assertIn(("ARCH-SPI", "export installedVersion"), got)
        self.assertIn(("ARCH-SPI", "export QdrantClientLike"), got)
        self.assertIn(("ARCH-SPI", "export CLOSED"), got)
        self.assertNotIn(("ARCH-SPI", "export DEFAULT_PORT"), got)
        self.assertNotIn(("ARCH-SPI", "export SETTINGS"), got)

    def test_extra_method_on_the_driver_object(self):
        src = CLEAN["typescript"].replace("  async close(): Promise<void> {},", "  async close(): Promise<void> {},\n"
                                                                            "  reset(): void {},")
        self.assertIn(("ARCH-SPI", "method driver.reset"), rules_of("typescript", src))


class Java(unittest.TestCase):
    def test_import_of_the_core_and_the_toolchain(self):
        src = CLEAN["java"].replace("import org.ftn.vecdsl.vdbc.Capabilities;",
                                    "import org.ftn.vecdsl.vdbc.Capabilities;\nimport org.ftn.vecdsl.vdbc.core.Pipeline;\n"
                                    "import org.ftn.vecDSL.generator.VecDSLGenerator;")
        got = rules_of("java", src)
        self.assertIn(("ARCH-IMPORT", "import org.ftn.vecdsl.vdbc.core.Pipeline"), got)
        self.assertIn(("ARCH-IMPORT", "import org.ftn.vecDSL.generator.VecDSLGenerator"), got)

    def test_fully_qualified_and_reflective_references(self):
        got = rules_of("java", inject_java('''	static Object toolchain() throws Exception {
		Object a = org.ftn.vecdsl.vdbc.core.Errors.class;
		return Class.forName("org.ftn.vecDSL.VecDSLStandaloneSetup");
	}'''))
        self.assertIn(("ARCH-IMPORT", "reference org.ftn.vecdsl.vdbc.core.Errors.class"), got)
        self.assertIn(("ARCH-IMPORT", "reflection org.ftn.vecDSL.VecDSLStandaloneSetup"), got)

    def test_sleep_real(self):
        # real: vdbc-java/drivers/duckdb/src/main/java/org/ftn/vecdsl/vdbc/driver/duckdb/DuckdbDriver.java:502
        got = rules_of("java", inject_java('''	static void tick() {
		try {
			Thread.sleep(5);
		} catch (InterruptedException e) {
			return;
		}
	}'''))
        self.assertIn(("ARCH-SLEEP", "Thread.sleep"), got)

    def test_retry_real(self):
        # real: DuckdbDriver.java:251-264 (endAborted)
        got = rules_of("java", inject_java('''	static void endAborted(java.sql.Connection connection) {
		for (int attempt = 0; attempt < 3; attempt++) {
			try (java.sql.Statement statement = connection.createStatement()) {
				statement.execute("ROLLBACK");
				return;
			} catch (java.sql.SQLException e) {
				if (String.valueOf(e.getMessage()).contains("no transaction")) {
					return;
				}
			}
		}
	}'''))
        self.assertIn(("ARCH-RETRY", "loop in endAborted"), got)

    def test_superclass_walk_is_not_a_retry(self):
        # real shape: vdbc-java/drivers/qdrant/src/main/java/org/ftn/vecdsl/vdbc/driver/qdrant/Adopt.java:49
        got = rules_of("java", inject_java('''	static java.lang.reflect.Field field(Class<?> type, String name) throws NoSuchFieldException {
		for (Class<?> c = type; c != null; c = c.getSuperclass()) {
			try {
				return c.getDeclaredField(name);
			} catch (NoSuchFieldException e) {
				// the superclass
			}
		}
		throw new NoSuchFieldException(name);
	}'''))
        self.assertNotIn("ARCH-RETRY", {r for r, _ in got})

    def test_cache_pool_log_process(self):
        got = rules_of("java", inject_java('''	private static final java.util.Map<String, Object> PLANS = new java.util.concurrent.ConcurrentHashMap<>();
	private static Object last;
	private static final java.util.Set<String> CODES = java.util.Set.of("a", "b");

	static void work(String key) {
		PLANS.computeIfAbsent(key, k -> new Object());
		java.util.concurrent.ExecutorService pool = java.util.concurrent.Executors.newFixedThreadPool(4);
		System.out.println(key);
		new ProcessBuilder("vecdsl", "gen");
	}'''))
        self.assertIn(("ARCH-CACHE", "static ConcurrentHashMap PLANS"), got)
        self.assertIn(("ARCH-CACHE", "static field last"), got)
        self.assertNotIn(("ARCH-CACHE", "static Set CODES"), got)
        self.assertIn(("ARCH-CACHE", "computeIfAbsent"), got)
        self.assertIn(("ARCH-POOL", "Executors.newFixedThreadPool"), got)
        self.assertIn(("ARCH-LOG", "System.out"), got)
        self.assertIn(("ARCH-PROCESS", "ProcessBuilder"), got)

    def test_secret_option_and_visibility(self):
        got = rules_of("java", inject_java('''	static void open(java.util.Map<String, Object> options, Object client) {
		Object key = options.get("password");
		((Indices) client).refresh();
	}'''))
        self.assertIn(("ARCH-SECRET", "option password"), got)
        self.assertIn(("ARCH-VISIBILITY", "call refresh"), got)

    def test_plan_and_compiled(self):
        src = CLEAN["java"].replace("return (RawResult) plan.compiled().invoke(session.runtimeClient(), bindings);",
                                    "return (RawResult) plan.text();")
        got = rules_of("java", src)
        self.assertIn(("ARCH-PLAN", "plan.text"), got)
        self.assertIn(("ARCH-COMPILED", "execute"), got)

    def test_public_surface_real(self):
        # real: vdbc-java/drivers/duckdb/src/main/java/org/ftn/vecdsl/vdbc/driver/duckdb/DuckdbDriver.java:86
        got = rules_of("java", CLEAN["java"].replace(
            '	public static final String VENDOR = "acme";',
            '	public static final String VENDOR = "acme";\n'
            '	public static final List<String> SESSION_SETTINGS = List.of("a");\n'
            '	public static final String NOTE = "a" + "b";\n'
            '	public static boolean isClosed(Object client) {\n		return false;\n	}\n'
            '	public static final class Helper {\n	}'))
        self.assertIn(("ARCH-SPI", "field AcmeDriver.SESSION_SETTINGS"), got)
        self.assertIn(("ARCH-SPI", "method AcmeDriver.isClosed"), got)
        self.assertIn(("ARCH-SPI", "public nested type Helper"), got)
        self.assertNotIn(("ARCH-SPI", "field AcmeDriver.NOTE"), got)
        fixed = CLEAN["java"].replace('	public static final String VENDOR = "acme";',
                                      '	public static final String VENDOR = "acme";\n'
                                      '	static final List<String> SESSION_SETTINGS = List.of("a");')
        self.assertEqual(rules_of("java", fixed), set())

    def test_a_second_public_class(self):
        root = make_repo(("java",))
        extra = root / "vdbc-java/drivers/acme/src/main/java/org/ftn/vecdsl/vdbc/driver/acme/Helper.java"
        extra.write_text("package org.ftn.vecdsl.vdbc.driver.acme;\npublic final class Helper {\n}\n", encoding="utf-8")
        self.assertIn(("ARCH-SPI", "public type Helper"), {(f.rule, f.symbol) for f in findings(root)})


class Manifests(unittest.TestCase):
    def test_toolchain_dependency_per_host(self):
        root = make_repo()
        py = root / "vdbc-python/drivers/acme/pyproject.toml"
        py.write_text(py.read_text().replace('"acme-sdk>=1,<2"', '"acme-sdk>=1,<2", "vecdsl-toolchain>=0.1"'))
        ts = root / "vdbc-typescript/drivers/acme/package.json"
        ts.write_text(ts.read_text().replace('"acme-sdk": "~1.0.0"', '"acme-sdk": "~1.0.0", "@vecdsl/toolchain": "*"'))
        pom = root / "vdbc-java/drivers/acme/pom.xml"
        pom.write_text(pom.read_text().replace("</dependencies>", "<dependency><groupId>org.ftn</groupId><artifactId>"
                                                                  "vecdsl-cli</artifactId></dependency></dependencies>"))
        got = {(f.rule, f.driver) for f in findings(root)}
        self.assertEqual(got, {("ARCH-MANIFEST", "python/acme"), ("ARCH-MANIFEST", "typescript/acme"),
                               ("ARCH-MANIFEST", "java/acme")})


class RuntimeSync(unittest.TestCase):
    def test_a_runtime_the_sync_tool_does_not_cover(self):
        root = make_repo(("java", "python"))
        (root / "vdbc-java/drivers/tools/sync_runtime.py").write_text('VENDORS = {"other": "Other"}\n')
        (root / "vdbc-python/drivers/acme/src/vecdsl_shapes.py").write_text("X = 1\n")
        got = {(f.rule, f.symbol) for f in findings(root)}
        self.assertIn(("ARCH-RUNTIME-SYNC", "runtime AcmeRuntime.java"), got)
        self.assertIn(("ARCH-RUNTIME-SYNC", "runtime vecdsl_shapes.py"), got)

    def test_a_driver_without_runtime(self):
        root = make_repo(("python",))
        (root / "vdbc-python/drivers/acme/src/vecdsl_acme_runtime.py").unlink()
        self.assertIn(("ARCH-RUNTIME-SYNC", "runtime"), {(f.rule, f.symbol) for f in findings(root)})


if __name__ == "__main__":
    unittest.main()
