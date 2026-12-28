/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.function.Function;

import org.ftn.vecdsl.vdbc.spi.ExecutionContext;

/** spi.ExecutionContext. */
record Context(long timeoutMillis, boolean nativeScore, Function<String, String> env,
		java.util.concurrent.atomic.AtomicBoolean cancel) implements ExecutionContext {

	@Override
	public boolean cancelled() {
		return cancel.get();
	}
}
