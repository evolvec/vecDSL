/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.List;

import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.Diagnostic;

/**
 * A diagnostic while the pipeline builds it: the statement, construct and coverage row are attributed after the
 * toolchain reported it (SPEC 6.4), as the Python core sets them on its diagnostic objects. {@link #freeze()} gives
 * the API record.
 */
final class Finding {

	Diagnostic.Severity severity;
	String code;
	String detail;
	Diagnostic.Source source;
	String message;
	Integer statementIndex;
	String statementLabel;
	String construct;
	String irPath;
	Diagnostic.SourceRange range;
	CoverageRow coverage;
	Diagnostic.VendorDetail vendor;

	private Diagnostic frozen;

	Finding(Diagnostic.Severity severity, String code, String detail, Diagnostic.Source source, String message) {
		this.severity = severity;
		this.code = code;
		this.detail = detail == null ? code : detail;
		this.source = source;
		this.message = message;
	}

	Finding statement(int index, String label) {
		this.statementIndex = index;
		this.statementLabel = label;
		return this;
	}

	Finding at(String construct, String irPath, Diagnostic.SourceRange range, CoverageRow coverage) {
		this.construct = construct;
		this.irPath = irPath;
		this.range = range;
		this.coverage = coverage;
		return this;
	}

	Finding range(Diagnostic.SourceRange value) {
		this.range = value;
		return this;
	}

	/** The record; the same instance on every call after the first (a finding is attributed before it is frozen). */
	Diagnostic freeze() {
		if (frozen == null) {
			frozen = new Diagnostic(severity, code, detail, source, message, statementIndex, statementLabel, construct,
					irPath, range, coverage, vendor);
		}
		return frozen;
	}

	static List<Diagnostic> freeze(List<Finding> findings) {
		List<Diagnostic> out = new ArrayList<>(findings.size());
		for (Finding f : findings) {
			out.add(f.freeze());
		}
		return List.copyOf(out);
	}
}
