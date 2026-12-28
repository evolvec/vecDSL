/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.List;
import java.util.Map;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver.Conformance;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * D40: a driver of the vendor pinecone that declares the given VDBC version and vecDSL range; it counts
 * the sessions the core let it open, so a test sees that a refused driver was never opened (SPEC 5, item 10).
 */
final class Declaring implements VendorDriver {

	private final String vdbcVersion;
	private final String vecdslRange;
	int opened;

	Declaring(String vdbcVersion, String vecdslRange) {
		this.vdbcVersion = vdbcVersion;
		this.vecdslRange = vecdslRange;
	}

	record FakeSession(boolean owned, Object client, Object runtimeClient, List<String> settings) implements Session {
	}

	@Override
	public Descriptor descriptor() {
		return new Descriptor("pinecone", "0.0.1-test", vdbcVersion, vecdslRange,
				Spi.sdkInfo("io.pinecone:pinecone-client", ">=6.0.0,<7.0.0"), Conformance.EXECUTE, null);
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(false, Capabilities.TimeoutEnforcement.CORE, true, List.of(), false);
	}

	@Override
	public boolean accepts(String url) {
		return url.startsWith("vecdsl:pinecone:");
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		opened++;
		return new FakeSession(true, new Object(), null, List.of());
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		return new FakeSession(false, client, client, List.of());
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		return new RawResult.Nothing();
	}

	@Override
	public VendorFailure translate(Throwable error) {
		return new VendorFailure("VE000", false, null, String.valueOf(error));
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
		// nothing to release
	}
}
