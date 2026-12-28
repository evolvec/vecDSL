/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;

/** The application-facing view of a vendor driver (SPEC 6.2) over its SPI implementation (SPEC 9). */
final class DriverView implements Driver {

	final VendorDriver impl;

	DriverView(VendorDriver impl) {
		this.impl = impl;
	}

	@Override
	public String vendor() {
		return impl.descriptor().vendor();
	}

	@Override
	public String version() {
		return impl.descriptor().driverVersion();
	}

	@Override
	public String vdbcVersion() {
		return impl.descriptor().vdbcVersion();
	}

	@Override
	public String vecdslRange() {
		return impl.descriptor().vecdslRange();
	}

	@Override
	public SdkInfo sdk() {
		return impl.descriptor().sdk();
	}

	@Override
	public Conformance conformance() {
		return impl.descriptor().conformance();
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return impl.features();
	}

	@Override
	public boolean accepts(String url) {
		return impl.accepts(url);
	}

	/** The server's version, or null when it cannot be read within the default validity deadline (D33). */
	String serverVersion(org.ftn.vecdsl.vdbc.spi.Session session) {
		Deadline.Call<String> call = new Deadline.Call<>(() -> impl.serverVersion(session), "vecdsl-server-version");
		if (call.waitUntil(Deadline.endAfter(Deadline.DEFAULTS.get("deadline.validMs")), null) != Deadline.Outcome.DONE) {
			call.abandon(null);
			return null;
		}
		try {
			return call.result();
		} catch (RuntimeException e) {
			return null;
		}
	}

	/** Refuses a driver of another VDBC version, a vecDSL range outside the core's, or a newer Java (SPEC 5). */
	void check() {
		var descriptor = impl.descriptor();
		if (!Core.VDBC_VERSION.equals(descriptor.vdbcVersion())) {
			throw Errors.internal("the driver " + descriptor.vendor() + " " + descriptor.driverVersion()
					+ " implements VDBC " + descriptor.vdbcVersion() + ", the core VDBC " + Core.VDBC_VERSION);
		}
		Matcher low = Pattern.compile(">=\\s*(\\d+\\.\\d+)").matcher(String.valueOf(descriptor.vecdslRange()));
		if (!low.find() || !Pipeline.inRange(low.group(1))) {
			throw Errors.internal("the driver " + descriptor.vendor() + " declares the vecDSL range "
					+ descriptor.vecdslRange() + ", outside the core's " + Core.VECDSL_RANGE);
		}
		String minimum = descriptor.javaMin();
		if (minimum != null && !minimum.isEmpty()) {
			int wanted = Integer.parseInt(minimum.split("\\.")[0]);
			if (Runtime.version().feature() < wanted) {
				throw Errors.internal("the driver " + descriptor.vendor() + " needs Java " + minimum + " or later");
			}
		}
	}
}

