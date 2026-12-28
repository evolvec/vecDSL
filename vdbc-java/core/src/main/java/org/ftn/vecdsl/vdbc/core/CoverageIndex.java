/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import org.ftn.vecdsl.vdbc.CoverageRow;

/**
 * The coverage index files the core ships as resources of its jar, byte for byte as the toolchain's runtime bundle
 * holds them (SPEC 7.2, item 4, D10). Every construct answer of the core comes from these files and from nothing
 * else. {@code index/SHA256SUMS} lists the SHA-256 of each file; a file whose bytes differ from the list is refused
 * (VI000), so a damaged jar never answers. The SHA-256 of a file is what the toolchain reports in {@code initialize}
 * (coverageSha256), the proof that the core and the toolchain read the same index.
 */
public final class CoverageIndex {

	static final String FOLDER = "/org/ftn/vecdsl/vdbc/core/index/";

	/** One row of the index, as the core reads it. */
	record Row(String vendor, String construct, String status, String pending, String reason, String reference,
			Map<String, String> calls) {
	}

	private static final Map<String, CoverageIndex> CACHE = new ConcurrentHashMap<>();
	private static volatile Map<String, String> sums;

	final String vendor;
	final String source;
	final String sourceSha256;
	final String fileSha256;
	final List<Row> rows;
	final Map<String, Row> byConstruct;

	private CoverageIndex(String vendor, String source, String sourceSha256, String fileSha256, List<Row> rows) {
		this.vendor = vendor;
		this.source = source;
		this.sourceSha256 = sourceSha256;
		this.fileSha256 = fileSha256;
		this.rows = List.copyOf(rows);
		Map<String, Row> map = new LinkedHashMap<>();
		for (Row row : rows) {
			map.put(row.construct(), row);
		}
		this.byConstruct = map;
	}

	/** The SHA-256 of each shipped index file, by vendor, in name order (the vendors with an index). */
	static Map<String, String> sums() {
		Map<String, String> known = sums;
		if (known == null) {
			Map<String, String> read = new LinkedHashMap<>();
			String text = new String(resource("SHA256SUMS"), StandardCharsets.UTF_8);
			for (String line : text.split("\n")) {
				line = line.strip();
				if (line.isEmpty()) {
					continue;
				}
				String[] parts = line.split("\\s+");
				String file = parts[1].startsWith("*") ? parts[1].substring(1) : parts[1];
				read.put(file.substring(0, file.length() - ".json".length()), parts[0].toLowerCase(Locale.ROOT));
			}
			for (String vendor : read.keySet()) { // an overlay file stands for the shipped one
				java.nio.file.Path file = overlay(vendor);
				if (file != null) {
					read.put(vendor, sha256(fileBytes(vendor)));
				}
			}
			sums = known = Map.copyOf(new java.util.TreeMap<>(read));
		}
		return known;
	}

	/** The vendor ids with an index file, in name order. */
	public static List<String> vendors() {
		return new ArrayList<>(new java.util.TreeMap<>(sums()).keySet());
	}

	static byte[] resource(String name) {
		try (InputStream in = CoverageIndex.class.getResourceAsStream(FOLDER + name)) {
			if (in == null) {
				throw Errors.internal("the core's resource index/" + name + " is missing from its jar",
						"vecdsl.core.index", null);
			}
			return in.readAllBytes();
		} catch (IOException e) {
			throw Errors.internal("the core's resource index/" + name + " cannot be read: " + e.getMessage(),
					"vecdsl.core.index", e);
		}
	}

	/** Overlay: a folder of index files that replaces the shipped ones of the vendors it holds, for the TCK's synthetic coverage index fixtures (VC002 without a pending row); the toolchain reads the same variable, so both still read the same bytes. Leave it unset. */
	static final String OVERLAY_ENV = "VECDSL_COVERAGE_INDEX_OVERLAY";

	static java.nio.file.Path overlay(String vendor) {
		String folder = System.getenv(OVERLAY_ENV);
		if (folder == null || folder.isBlank()) {
			return null;
		}
		java.nio.file.Path file = java.nio.file.Path.of(folder, vendor + ".json");
		return java.nio.file.Files.isRegularFile(file) ? file : null;
	}

	static byte[] fileBytes(String vendor) {
		java.nio.file.Path file = overlay(vendor);
		if (file != null) {
			try {
				return java.nio.file.Files.readAllBytes(file);
			} catch (IOException e) {
				throw Errors.internal("the coverage index overlay " + file + " cannot be read: " + e.getMessage(), "vecdsl.core.index", e);
			}
		}
		return resource(vendor + ".json");
	}

	static String sha256(byte[] bytes) {
		try {
			return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
		} catch (NoSuchAlgorithmException e) {
			throw new IllegalStateException(e);
		}
	}

	/** The index of a vendor, or null when the core ships none. */
	static CoverageIndex find(String vendor) {
		if (vendor == null || !sums().containsKey(vendor)) {
			return null;
		}
		return CACHE.computeIfAbsent(vendor, CoverageIndex::read);
	}

	@SuppressWarnings("unchecked")
	private static CoverageIndex read(String vendor) {
		byte[] data = fileBytes(vendor);
		String sha = sha256(data);
		if (!sha.equals(sums().get(vendor))) {
			throw Errors.internal("the core's coverage index of " + vendor + " has the SHA-256 " + sha
					+ ", its SHA256SUMS lists " + sums().get(vendor), "vecdsl.core.index", null);
		}
		Map<String, Object> document = Json.parseObject(new String(data, StandardCharsets.UTF_8));
		List<Row> rows = new ArrayList<>();
		for (Object item : (List<Object>) document.get("constructs")) {
			Map<String, Object> entry = (Map<String, Object>) item;
			Map<String, String> calls = new LinkedHashMap<>();
			Object given = entry.get("calls");
			if (given instanceof Map<?, ?> map) {
				for (Map.Entry<?, ?> call : map.entrySet()) {
					if (call.getValue() != null) {
						calls.put(String.valueOf(call.getKey()), String.valueOf(call.getValue()));
					}
				}
			}
			rows.add(new Row(vendor, String.valueOf(entry.get("construct")), String.valueOf(entry.get("status")),
					String.valueOf(entry.get("pending")), text(entry.get("reason")), text(entry.get("reference")),
					calls));
		}
		return new CoverageIndex(String.valueOf(document.get("vendor")), String.valueOf(document.get("source")),
				String.valueOf(document.get("sourceSha256")), sha, rows);
	}

	private static String text(Object value) {
		return value == null ? null : String.valueOf(value);
	}

	static CoverageRow.Status status(String value) {
		return switch (value) {
		case "native" -> CoverageRow.Status.NATIVE;
		case "concealed" -> CoverageRow.Status.CONCEALED;
		case "unsupported" -> CoverageRow.Status.UNSUPPORTED;
		case "not-applicable" -> CoverageRow.Status.NOT_APPLICABLE;
		default -> throw Errors.internal("unknown coverage status " + value);
		};
	}

	static String statusName(CoverageRow.Status status) {
		return status == CoverageRow.Status.NOT_APPLICABLE ? "not-applicable" : status.name().toLowerCase(Locale.ROOT);
	}

	static CoverageRow.Pending pending(String value) {
		return switch (value) {
		case "none" -> CoverageRow.Pending.NONE;
		case "part" -> CoverageRow.Pending.PART;
		case "construct" -> CoverageRow.Pending.CONSTRUCT;
		default -> throw Errors.internal("unknown pending value " + value);
		};
	}

	/** The API row of an index row: calls of the three hosts, the index's source and SHA-256. */
	CoverageRow row(Row row) {
		Map<String, String> calls = new LinkedHashMap<>();
		for (String host : List.of("python", "typescript", "java")) {
			if (row.calls().containsKey(host)) {
				calls.put(host, row.calls().get(host));
			}
		}
		return new CoverageRow(row.vendor(), row.construct(), status(row.status()), pending(row.pending()),
				row.reason(), row.reference(), Map.copyOf(calls), source, sourceSha256);
	}
}
