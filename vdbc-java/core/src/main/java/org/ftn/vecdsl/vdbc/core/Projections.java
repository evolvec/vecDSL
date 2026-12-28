/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;

/**
 * The two normative projections of a diagnostic (SPEC 8.1): the conformance form of {@code vecdsl check --json}
 * (projection 1) and an LSP Diagnostic (projection 2). The Java API's Diagnostic is a record without methods, so the
 * core gives them here (the Python core has them as methods of its Diagnostic).
 */
public final class Projections {

	private Projections() {
	}

	/** Projection 1: severity, code (from detail), message, line, column. */
	public static Map<String, Object> toIrDiagnostic(Diagnostic d) {
		Map<String, Object> value = new LinkedHashMap<>();
		value.put("severity", d.severity().name().toLowerCase(Locale.ROOT));
		value.put("code", d.detail());
		value.put("message", d.message());
		value.put("line", d.range() != null ? d.range().line() : null);
		value.put("column", d.range() != null ? d.range().column() : null);
		return value;
	}

	/** Projection 2: an LSP Diagnostic with a zero-based range, the detail as code and the VDBC data. */
	public static Map<String, Object> toLspDiagnostic(Diagnostic d) {
		Map<String, Object> start = new LinkedHashMap<>();
		Map<String, Object> end = new LinkedHashMap<>();
		if (d.range() != null) {
			start.put("line", d.range().line() - 1);
			start.put("character", d.range().column() - 1);
			end.put("line", d.range().endLine() - 1);
			end.put("character", d.range().endColumn() - 1);
		} else {
			start.put("line", 0);
			start.put("character", 0);
			end.put("line", 0);
			end.put("character", 0);
		}
		Map<String, Object> range = new LinkedHashMap<>();
		range.put("start", start);
		range.put("end", end);
		Map<String, Object> data = new LinkedHashMap<>();
		data.put("vdbc", d.code());
		data.put("construct", d.construct());
		data.put("coverage", d.coverage() != null ? coverage(d.coverage()) : null);
		Map<String, Object> value = new LinkedHashMap<>();
		value.put("range", range);
		value.put("severity", switch (d.severity()) {
		case ERROR -> 1;
		case WARNING -> 2;
		case INFORMATION -> 3;
		});
		value.put("code", d.detail());
		value.put("source", "vecdsl");
		value.put("message", d.message());
		value.put("data", data);
		return value;
	}

	/** A coverage row as JSON (the Python core's CoverageRow._as_json). */
	public static Map<String, Object> coverage(CoverageRow row) {
		Map<String, Object> value = new LinkedHashMap<>();
		value.put("vendor", row.vendor());
		value.put("construct", row.construct());
		value.put("status", CoverageIndex.statusName(row.status()));
		value.put("pending", row.pending().name().toLowerCase(Locale.ROOT));
		value.put("reason", row.reason());
		value.put("reference", row.reference());
		value.put("sha256", row.indexSha256());
		return value;
	}

	/** The coverage status name of the index ("not-applicable" with its hyphen). */
	public static String status(CoverageRow.Status status) {
		return CoverageIndex.statusName(status);
	}
}
