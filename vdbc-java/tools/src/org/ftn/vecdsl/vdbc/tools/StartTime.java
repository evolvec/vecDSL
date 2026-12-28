/*
 * The start time of the Java core (D16). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tools;

import java.lang.management.ManagementFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.core.CoreRegistry;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.core.ToolchainBridge;

/**
 * One fresh JVM: the first prepare of a program (the injector created in this JVM, the initialize request, the
 * prepare and the generation of the Java module), a warm prepare of the same text (a cache hit) and of a changed text
 * (a cache miss), each in milliseconds, and the JVM's uptime when the first prepare returned. Prints one JSON line.
 *
 * <pre>
 * java -cp core.jar:vecdsl-cli.jar:tools StartTime program.vecDSL target cacheDir
 * </pre>
 */
public final class StartTime {

	private StartTime() {
	}

	public static void main(String[] args) throws Exception {
		java.io.PrintStream out = System.out;
		System.setOut(System.err);
		String text = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8);
		CoreRegistry registry = CoreRegistry.instance();
		registry.configure(new Registry.CoreOptions(Path.of(args[2]), null));
		long begin = System.nanoTime();
		registry.prepare(text, args[1]);
		double first = (System.nanoTime() - begin) / 1e6;
		long uptime = ManagementFactory.getRuntimeMXBean().getUptime();
		begin = System.nanoTime();
		registry.prepare(text, args[1]);
		double hit = (System.nanoTime() - begin) / 1e6;
		begin = System.nanoTime();
		registry.prepare(text.replaceFirst("script (\\w+)", "script $1Again"), args[1]);
		double miss = (System.nanoTime() - begin) / 1e6;
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("host", "java");
		result.put("firstPrepareMs", first);
		result.put("injectorAndInitializeMs", ToolchainBridge.BRIDGE.startNanos() / 1e6);
		result.put("jvmUptimeAtFirstPrepareMs", uptime);
		result.put("warmHitMs", hit);
		result.put("warmMissMs", miss);
		out.println(Json.write(result));
		System.exit(0);
	}
}
