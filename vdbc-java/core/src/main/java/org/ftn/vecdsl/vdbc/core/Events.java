/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.SecureRandom;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;

import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.StatementResult;

/**
 * Instrumentation (SPEC 13, D13). The core emits events to the listeners registered on the registry (every
 * connection) and on a connection. The API's {@link Listener.Event} carries the fields of SPEC 13, item 1; the fields
 * the recorder of the developer study added (statement label, outcome, provenance summary, calls, cache, driver name
 * and version, transient, vendor error type and code) are in {@link CoreEvent}, which a {@link CoreListener} receives.
 * The core's {@link JsonLinesRecorder} writes the same JSON objects as the Python core's recorder, field for field.
 * No event holds bound values, vectors, records, hit keys or fields, credentials, environment values, URLs, host
 * names or vendor error messages; program text only for a listener whose includeProgramText() is true.
 */
public final class Events {

	private Events() {
	}

	/** The value of {@code v} on every line the recorder writes. */
	public static final int RECORDER_FORMAT = 1;

	/** A random id per host process: the {@code session} of every recorded line. */
	public static final String SESSION;

	static {
		byte[] bytes = new byte[8];
		new SecureRandom().nextBytes(bytes);
		SESSION = HexFormat.of().formatHex(bytes);
	}

	static final String EVENTS_ENV = "VECDSL_EVENTS";

	/** Every field of an event, the API's and the recorder's. */
	public record CoreEvent(String name, long timestampNanos, String target, String programSha256, String programText,
			Integer statementIndex, String construct, StatementResult.Kind kind, Long size, Double durationMillis,
			List<String> codes, String label, String outcome, Map<String, Integer> provenance, List<String> calls,
			String cache, String driver, String driverVersion, Boolean transientFailure, String vendorErrorType,
			String vendorErrorCode) {

		public Listener.Event toApi() {
			return new Listener.Event(name, timestampNanos, target, programSha256, programText, statementIndex,
					construct, kind, size, durationMillis, codes);
		}

		/** The JSON object of the Python core's {@code Event._as_json}: the base fields, then the others when set. */
		public Map<String, Object> toJson() {
			Map<String, Object> value = new LinkedHashMap<>();
			value.put("name", name);
			value.put("timestamp_ns", timestampNanos);
			value.put("target", target);
			value.put("program_sha256", programSha256);
			value.put("program_text", programText);
			value.put("statement_index", statementIndex);
			value.put("construct", construct);
			value.put("kind", kind == null ? null : kind.name());
			value.put("size", size);
			value.put("duration_ms", durationMillis);
			value.put("codes", codes == null ? List.of() : codes);
			putIf(value, "label", label);
			putIf(value, "outcome", outcome);
			putIf(value, "provenance", provenance);
			putIf(value, "calls", calls == null || calls.isEmpty() ? null : calls);
			putIf(value, "cache", cache);
			putIf(value, "driver", driver);
			putIf(value, "driver_version", driverVersion);
			putIf(value, "transient", transientFailure);
			putIf(value, "vendor_error_type", vendorErrorType);
			putIf(value, "vendor_error_code", vendorErrorCode);
			return value;
		}

		private static void putIf(Map<String, Object> map, String key, Object value) {
			if (value != null) {
				map.put(key, value);
			}
		}
	}

	/** A listener that receives every field ({@link CoreEvent}); a plain {@link Listener} gets the API event. */
	public interface CoreListener extends Listener {
		void onCoreEvent(CoreEvent event);

		@Override
		default void onEvent(Listener.Event event) {
			// a CoreListener is called through onCoreEvent
		}
	}

	/**
	 * The core's opt-in recorder (SPEC 13, item 5): one JSON object per event and line, appended to a local file, each
	 * with {@code v}, {@code session} and {@code seq} (1, 2, ... per recorder). Register it with
	 * {@code Registry.addListener} or {@code Connection.addListener}, or set {@code VECDSL_EVENTS} to the file. Program
	 * text is written only when the constructor gets includeProgramText true; there is no environment variable for it.
	 */
	public static final class JsonLinesRecorder implements CoreListener {
		private final Path path;
		private final boolean includeProgramText;
		private long seq;

		public JsonLinesRecorder(Path path, boolean includeProgramText) {
			this.path = path;
			this.includeProgramText = includeProgramText;
		}

		public JsonLinesRecorder(Path path) {
			this(path, false);
		}

		public Path path() {
			return path;
		}

		@Override
		public boolean includeProgramText() {
			return includeProgramText;
		}

		@Override
		public synchronized void onCoreEvent(CoreEvent event) {
			seq++;
			Map<String, Object> line = new LinkedHashMap<>();
			line.put("v", RECORDER_FORMAT);
			line.put("session", SESSION);
			line.put("seq", seq);
			line.putAll(event.toJson());
			try (Writer out = Files.newBufferedWriter(path, StandardCharsets.UTF_8, StandardOpenOption.CREATE,
					StandardOpenOption.APPEND)) {
				out.write(Json.write(line) + "\n");
			} catch (IOException e) {
				throw new UncheckedIOException(e);
			}
		}
	}

	static final List<Listener> GLOBAL = new CopyOnWriteArrayList<>();

	static {
		String file = System.getenv(EVENTS_ENV);
		if (file != null && !file.isEmpty()) {
			GLOBAL.add(new JsonLinesRecorder(Path.of(file)));
		}
	}

	/** The builder of one event; {@link #emit} sends it to the global listeners and the given ones. */
	static final class Builder {
		final String name;
		String target = "";
		String text;
		Integer statementIndex;
		String construct;
		StatementResult.Kind kind;
		Long size;
		Double durationMillis;
		List<String> codes = List.of();
		String label;
		String outcome;
		Map<String, Integer> provenance;
		List<String> calls;
		String cache;
		String driver;
		String driverVersion;
		Boolean transientFailure;
		String vendorErrorType;
		String vendorErrorCode;
		boolean textGiven;

		Builder(String name, String target) {
			this.name = name;
			this.target = target == null ? "" : target;
		}

		Builder text(String value) {
			this.text = value;
			this.textGiven = value != null;
			return this;
		}

		Builder codes(List<String> value) {
			this.codes = List.copyOf(value);
			return this;
		}
	}

	static void emit(List<Listener> own, Builder b) {
		List<Listener> every = new ArrayList<>(GLOBAL);
		for (Listener listener : own) {
			if (!every.contains(listener)) {
				every.add(listener);
			}
		}
		if (every.isEmpty()) {
			return;
		}
		Instant now = Instant.now();
		long timestamp = now.getEpochSecond() * 1_000_000_000L + now.getNano();
		String sha = b.textGiven ? CoverageIndex.sha256(b.text.getBytes(StandardCharsets.UTF_8)) : null;
		for (Listener listener : every) {
			try {
				String text = b.textGiven && listener.includeProgramText() ? b.text : null;
				CoreEvent event = new CoreEvent(b.name, timestamp, b.target, sha, text, b.statementIndex, b.construct,
						b.kind, b.size, b.durationMillis, b.codes, b.label, b.outcome, b.provenance, b.calls, b.cache,
						b.driver, b.driverVersion, b.transientFailure, b.vendorErrorType, b.vendorErrorCode);
				if (listener instanceof CoreListener core) {
					core.onCoreEvent(event);
				} else {
					listener.onEvent(event.toApi());
				}
			} catch (RuntimeException e) {
				// a failing listener never changes the outcome of an operation
			}
		}
	}
}
