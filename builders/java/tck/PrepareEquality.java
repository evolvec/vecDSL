package org.ftn.vecdsl.builder.tck;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;

import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ParameterInfo;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.core.ConnectionImpl;
import org.ftn.vecdsl.vdbc.core.CoreRegistry;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.core.PreparedImpl;

/**
 * Prepare equality in the Java core (BUILDERS.md, section 9): for a sample on its own target,
 * prepare(text) and prepareIr(builder.toIr()) give the same diagnostics (but for their source positions: for an IR
 * document the toolchain reports positions in the text it prints from the IR, SPEC 6.4), the same IR hash,
 * statements, parameters and provenance, and the same IR program. The Python builder's tests/test_prepare.py, in
 * Java. Compiled and run by builders/java/check.sh only when the Java core's jar exists
 * (bash vdbc-java/core/check.sh --no-tests); BuilderTck calls it by reflection, so the builder keeps no dependency.
 */
public final class PrepareEquality {

    private PrepareEquality() {
    }

    private static List<Object> diagnostics(List<Diagnostic> list) {
        List<Object> out = new ArrayList<>();
        for (Diagnostic d : list) {
            out.add(List.of(String.valueOf(d.severity()), d.code(), String.valueOf(d.detail()), String.valueOf(d.source()),
                d.message(), String.valueOf(d.statementIndex()), String.valueOf(d.statementLabel()),
                String.valueOf(d.construct()), String.valueOf(d.irPath()), d.range() == null));
        }
        return out;
    }

    private static List<Object> statements(PreparedImpl p) {
        List<Object> out = new ArrayList<>();
        for (StatementInfo s : p.statements()) {
            List<Object> findings = new ArrayList<>();
            for (Diagnostic d : s.findings()) {
                findings.add(List.of(d.code(), d.message()));
            }
            List<Object> provenance = new ArrayList<>();
            for (ProvenanceEntry e : s.provenance()) {
                provenance.add(List.of(e.construct(), e.irPath(), String.valueOf(e.status())));
            }
            out.add(List.of(s.index(), String.valueOf(s.label()), s.construct(), String.valueOf(s.kind()),
                s.parameters(), findings, provenance));
        }
        return out;
    }

    private static List<Object> parameters(PreparedImpl p) {
        List<Object> out = new ArrayList<>();
        for (ParameterInfo pi : p.parameters()) {
            out.add(List.of(pi.name(), String.valueOf(pi.type()), pi.hasDefault(), Json.write(pi.defaultValue())));
        }
        return out;
    }

    /** Null when prepare(text) and prepareIr(document) agree; otherwise what differs. */
    public static String compare(String text, Map<String, Object> document, String target) {
        try (ConnectionImpl connection = CoreRegistry.instance().coreConnection(target, null)) {
            PreparedImpl fromText = (PreparedImpl) connection.prepare(text);
            PreparedImpl fromBuilder = (PreparedImpl) connection.prepareIr(Json.parseObject(Json.write(document)),
                org.ftn.vecdsl.vdbc.Connection.PrepareOptions.DEFAULT);
            if (!fromText.irHash().equals(fromBuilder.irHash())) {
                return "IR hash " + fromBuilder.irHash() + " != " + fromText.irHash();
            }
            if (!diagnostics(fromText.diagnostics()).equals(diagnostics(fromBuilder.diagnostics()))) {
                return "diagnostics differ: " + diagnostics(fromBuilder.diagnostics()) + " != "
                    + diagnostics(fromText.diagnostics());
            }
            if (!statements(fromText).equals(statements(fromBuilder))) {
                return "statements differ";
            }
            if (!parameters(fromText).equals(parameters(fromBuilder))) {
                return "parameters differ: " + parameters(fromBuilder) + " != " + parameters(fromText);
            }
            if (!Objects.equals(fromText.ir().get("program"), fromBuilder.ir().get("program"))) {
                return "the IR program differs";
            }
            return null;
        }
    }
}
