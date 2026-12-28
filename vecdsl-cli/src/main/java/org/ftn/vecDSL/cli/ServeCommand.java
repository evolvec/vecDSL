package org.ftn.vecDSL.cli;

import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.PrintStream;
import java.util.Set;

/**
 * {@code vecdsl serve}: the toolchain process of the VDBC cores in Python and TypeScript, a {@link Server} on standard
 * input and output (PROTOCOL.md). Standard output carries responses only: before serving, System.out is pointed at
 * standard error, so that nothing the runtime prints reaches the protocol stream. Exits with 0 at the end of the input
 * or after a shutdown request.
 */
final class ServeCommand implements Command {

	private final Toolchain toolchain;
	private final PrintStream err;

	ServeCommand(Toolchain toolchain, PrintStream err) {
		this.toolchain = toolchain;
		this.err = err;
	}

	@Override
	public Args.Spec spec() {
		return Args.Spec.of(Set.of(), Set.of());
	}

	@Override
	public String usage() {
		return "vecdsl serve";
	}

	@Override
	public int run(Args args) throws IOException, UsageException {
		args.operands(0, 0, "nothing");
		OutputStream protocol = new FileOutputStream(FileDescriptor.out);
		System.setOut(err);
		new Server(toolchain, err).serve(System.in, protocol);
		return Vecdsl.OK;
	}
}
