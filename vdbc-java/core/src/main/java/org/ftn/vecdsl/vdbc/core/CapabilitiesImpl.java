/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.CoverageRow;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.Session;

/** What a target can do (SPEC 7), from the coverage index the core ships and, for programs, from preparation. */
final class CapabilitiesImpl implements Capabilities {

	private final String target;
	private final CoverageIndex index;
	private final DriverView driver;
	private final Session session;
	private List<CoverageRow> rows;

	CapabilitiesImpl(String target, DriverView driver, Session session) {
		this.target = target;
		this.index = Pipeline.index(target);
		this.driver = driver;
		this.session = session;
	}

	@Override
	public String target() {
		return target;
	}

	@Override
	public Versions versions() {
		Map<String, Object> toolchain = Pipeline.toolchainInitialize();
		String server = driver != null && session != null ? driver.serverVersion(session) : null;
		String ir = Core.toolchainIr != null ? Core.toolchainIr : Core.IR_VERSION;
		return new Versions(Core.VDBC_VERSION, Core.CORE_VERSION, String.valueOf(toolchain.get("toolchain")),
				Core.VECDSL_RANGE, ir, Core.hostVersion(), driver != null ? driver.version() : null,
				driver != null ? driver.sdk() : null, server);
	}

	private synchronized List<CoverageRow> all() {
		if (rows == null) {
			List<CoverageRow> list = new ArrayList<>();
			for (CoverageIndex.Row row : index.rows) {
				list.add(index.row(row));
			}
			rows = List.copyOf(list);
		}
		return rows;
	}

	@Override
	public CoverageSummary coverage() {
		Map<CoverageRow.Status, Integer> counts = new EnumMap<>(CoverageRow.Status.class);
		for (CoverageRow.Status status : CoverageRow.Status.values()) {
			counts.put(status, 0);
		}
		int pending = 0;
		for (CoverageIndex.Row row : index.rows) {
			if ("construct".equals(row.pending())) {
				pending++;
			} else {
				CoverageRow.Status status = CoverageIndex.status(row.status());
				counts.put(status, counts.get(status) + 1);
			}
		}
		return new CoverageSummary(index.vendor, index.source, index.sourceSha256, index.rows.size(),
				java.util.Collections.unmodifiableMap(counts), pending);
	}

	@Override
	public Optional<CoverageRow> status(String construct) {
		CoverageIndex.Row row = index.byConstruct.get(construct);
		return row == null ? Optional.empty() : Optional.of(index.row(row));
	}

	@Override
	public List<CoverageRow> rows(String status, String prefix) {
		List<CoverageRow> found = new ArrayList<>();
		for (CoverageRow row : all()) {
			if ("pending".equals(status) && row.pending() == CoverageRow.Pending.NONE) {
				continue;
			}
			if (status != null && !"pending".equals(status) && !CoverageIndex.statusName(row.status()).equals(status)) {
				continue;
			}
			if (prefix != null && !row.construct().startsWith(prefix)) {
				continue;
			}
			found.add(row);
		}
		return found;
	}

	@Override
	public ProgramReport check(String text) {
		try {
			return CoreRegistry.detached(text, null, target).report();
		} catch (VdbcException.Prepare error) {
			return new ProgramReport(target, false, error.getDiagnostics(), List.of());
		}
	}

	@Override
	public ProgramReport check(PreparedProgram program) {
		return program.report();
	}

	@Override
	public Optional<DriverFeatures> features() {
		return driver == null ? Optional.empty() : Optional.of(driver.features());
	}
}
