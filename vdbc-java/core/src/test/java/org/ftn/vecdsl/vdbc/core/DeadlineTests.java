/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * Core-owned deadlines (D33): every entry point that can block on a vendor SDK returns within its
 * deadline plus a small bound, whatever the driver does, and an abandoned call never blocks close(). The fake driver's
 * chosen operation blocks until the test releases it, ignoring interrupts, as the Java Milvus insert of the AS probe
 * did (cancelled after 215 ms, not returned after 210 s). A main-class runner, as CoreTests; each API call runs
 * under a watchdog, so a regression fails after a few seconds instead of hanging the run.
 */
public final class DeadlineTests {

	private static final long BOUND_MS = 1_500;
	private static final String URL = "vecdsl:pinecone:x";
	private int passed;
	private int failed;
	private final CoreRegistry registry = CoreRegistry.instance();
	private static final List<CountDownLatch> RELEASES = new CopyOnWriteArrayList<>();

	interface Body {
		void run() throws Exception;
	}

	private void check(String name, Body body) {
		try {
			body.run();
			passed++;
			System.out.println("ok   " + name);
		} catch (Throwable e) {
			failed++;
			System.out.println("FAIL " + name + ": " + e);
			e.printStackTrace(System.out);
		}
	}

	static void require(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError(message);
		}
	}

	/** Blocks until released, ignoring interrupts (an SDK that does not honour them). */
	static void block(CountDownLatch release) {
		long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(120);
		while (release.getCount() > 0 && System.nanoTime() - end < 0) {
			try {
				release.await(50, TimeUnit.MILLISECONDS);
			} catch (InterruptedException e) {
				// ignored on purpose
			}
		}
	}

	record Timed<T>(long millis, T value, Throwable error) {
	}

	interface Action<T> {
		T run() throws Exception;
	}

	static <T> Timed<T> timed(Action<T> action, long limitMillis) throws InterruptedException {
		AtomicReference<T> value = new AtomicReference<>();
		AtomicReference<Throwable> error = new AtomicReference<>();
		long started = System.nanoTime();
		Thread worker = new Thread(() -> {
			try {
				value.set(action.run());
			} catch (Throwable e) {
				error.set(e);
			}
		}, "watchdog");
		worker.setDaemon(true);
		worker.start();
		worker.join(limitMillis);
		require(!worker.isAlive(), "the call did not return within " + limitMillis + " ms");
		return new Timed<>((System.nanoTime() - started) / 1_000_000, value.get(), error.get());
	}

	static String code(Throwable e) {
		require(e instanceof VdbcException, "expected a VdbcException, got " + e);
		return ((VdbcException) e).getCode();
	}

	static String detail(Throwable e) {
		return ((VdbcException) e).getDiagnostics().get(0).detail();
	}

	record FakeSession(boolean owned, Object client, Object runtimeClient, List<String> settings) implements Session {
	}

	/** A driver whose chosen operations block until released. */
	static class Fake implements VendorDriver {
		final Set<String> hanging = ConcurrentHashMap.newKeySet();
		final CountDownLatch release = new CountDownLatch(1);
		final List<String> calls = new CopyOnWriteArrayList<>();
		final List<Session> closed = new CopyOnWriteArrayList<>();
		final Capabilities.TimeoutEnforcement timeout;
		final boolean cancel;
		final AtomicReference<Map<String, Object>> opened = new AtomicReference<>();
		volatile boolean valid = true;

		Fake(Capabilities.TimeoutEnforcement timeout, boolean cancel, String... hang) {
			this.timeout = timeout;
			this.cancel = cancel;
			hanging.addAll(List.of(hang));
			RELEASES.add(release);
		}

		void maybe(String operation) {
			calls.add(operation);
			if (hanging.contains(operation)) {
				block(release);
			}
		}

		@Override
		public Descriptor descriptor() {
			return new Descriptor("pinecone", "0.0.1", "0.1", ">=1.0,<2.0", new Driver.SdkInfo("pinecone", "1", ">=1"),
					Driver.Conformance.EXECUTE, null);
		}

		@Override
		public Capabilities.DriverFeatures features() {
			return new Capabilities.DriverFeatures(Capabilities.Transactions.NONE, false, false, cancel, timeout,
					Capabilities.AsyncStyle.NONE, true, List.of());
		}

		@Override
		public boolean accepts(String url) {
			return url.startsWith("vecdsl:pinecone:");
		}

		@Override
		public Session open(String url, Map<String, Object> options, Function<String, String> env) {
			opened.set(options);
			maybe("open");
			return new FakeSession(true, new Object(), null, List.of());
		}

		@Override
		public Session wrap(Object client, Map<String, Object> options) {
			maybe("wrap");
			return new FakeSession(false, client, client, List.of());
		}

		@Override
		public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
				ExecutionContext context) {
			maybe("execute");
			return new RawResult.Value(7);
		}

		@Override
		public VendorFailure translate(Throwable error) {
			return new VendorFailure("VE000", false, null, String.valueOf(error));
		}

		@Override
		public boolean isValid(Session session, Integer timeoutMs) {
			maybe("isValid");
			return valid;
		}

		@Override
		public String serverVersion(Session session) {
			maybe("serverVersion");
			return "fake 1";
		}

		@Override
		public void close(Session session) {
			maybe("close");
			closed.add(session);
		}
	}

	ConnectionImpl connect(Fake fake, Map<String, Object> options) {
		CoreRegistry.register(fake);
		try {
			return (ConnectionImpl) registry.connect(URL, options, null);
		} finally {
			CoreRegistry.unregister(fake);
		}
	}

	static StatementInfo info(StatementResult.Kind kind) {
		return new StatementInfo(0, "s0", "VectorSearch", kind, List.of(), List.of(), List.of());
	}

	static RawResult call(ConnectionImpl connection, long timeoutMillis, StatementResult.Kind kind, AtomicBoolean cancel) {
		StatementInfo info = info(kind);
		Plan plan = new Plan(0, "s0", "VectorSearch", kind, Map.of(), Map.of(), List.of(), List.of(), null);
		Context context = new Context(timeoutMillis, false, System::getenv, cancel != null ? cancel : new AtomicBoolean());
		return connection.callDriver(connection.driver, plan, Map.of(), context, info);
	}

	static RawResult call(ConnectionImpl connection, long timeoutMillis) {
		return call(connection, timeoutMillis, StatementResult.Kind.ROWS, null);
	}

	void run() {
		check("a statement that never returns gets VT000 at the connection deadline", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "execute");
			ConnectionImpl c = connect(fake, Map.of("deadline.statementMs", 300));
			Timed<RawResult> t = timed(() -> call(c, 0), 300 + BOUND_MS + 3000);
			require("VT000".equals(code(t.error())) && ((VdbcException) t.error()).isTransient(), "error " + t.error());
			require("vecdsl.deadline".equals(detail(t.error())), "detail " + detail(t.error()));
			require(t.millis() >= 290 && t.millis() <= 300 + BOUND_MS, t.millis() + " ms");
		});
		check("no timeout set is not unbounded, even when the driver says vendor (AS probe: Milvus insert)", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.VENDOR, false, "execute");
			ConnectionImpl c = connect(fake, Map.of("deadline.statementMs", 200));
			Timed<RawResult> t = timed(() -> call(c, 0), 200 + BOUND_MS + 3000);
			require("VT000".equals(code(t.error())) && t.millis() <= 200 + BOUND_MS, t.millis() + " ms");
		});
		check("a vendor-enforced timeout gets its grace, then the core stops", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.VENDOR, false, "execute");
			ConnectionImpl c = connect(fake, Map.of());
			Timed<RawResult> t = timed(() -> call(c, 100), 100 + 2000 + BOUND_MS + 3000);
			require("VT000".equals(code(t.error())), "error " + t.error());
			require(t.millis() >= 100 + 2000 - 50 && t.millis() <= 100 + 2000 + BOUND_MS, t.millis() + " ms");
		});
		check("the worker is interrupted when the core abandons the call", () -> {
			AtomicBoolean interrupted = new AtomicBoolean();
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false) {
				@Override
				public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
						ExecutionContext context) {
					try {
						Thread.sleep(60_000);
					} catch (InterruptedException e) {
						interrupted.set(true);
					}
					return new RawResult.Value(7);
				}
			};
			ConnectionImpl c = connect(fake, Map.of());
			timed(() -> call(c, 100), 100 + BOUND_MS + 3000);
			Thread.sleep(200);
			require(interrupted.get(), "an SDK that honours interrupts stops its request");
		});
		check("close() returns after an abandoned call and closes the owned client under it", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "execute");
			ConnectionImpl c = connect(fake, Map.of("deadline.closeMs", 500));
			timed(() -> call(c, 100), 100 + BOUND_MS + 3000);
			Timed<Object> t = timed(() -> {
				c.close();
				return null;
			}, 500 + BOUND_MS + 3000);
			require(t.error() == null && c.isClosed() && t.millis() <= 500 + BOUND_MS, t.millis() + " ms " + t.error());
			require(fake.closed.size() == 1, "closed " + fake.closed);
		});
		check("close() returns when the driver's close never returns", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "close");
			ConnectionImpl c = connect(fake, Map.of("deadline.closeMs", 300));
			Timed<Object> t = timed(() -> {
				c.close();
				return null;
			}, 300 + BOUND_MS + 3000);
			require(t.error() == null && t.millis() <= 300 + BOUND_MS, t.millis() + " ms " + t.error());
		});
		check("the next call waits for an abandoned one only within its own deadline", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "execute");
			ConnectionImpl c = connect(fake, Map.of());
			timed(() -> call(c, 100), 100 + BOUND_MS + 3000);
			Timed<RawResult> second = timed(() -> call(c, 200), 200 + BOUND_MS + 3000);
			require("VT000".equals(code(second.error())) && second.error().getMessage().contains("did not start"),
					"second " + second.error());
			require(Collections.frequency(fake.calls, "execute") == 1, "no second vendor call on a busy client");
			fake.hanging.clear();
			fake.release.countDown();
			Timed<RawResult> third = timed(() -> call(c, 2000), 2000 + BOUND_MS + 3000);
			require(third.error() == null && third.value() instanceof RawResult.Value v && Integer.valueOf(7).equals(v.json()),
					"third " + third);
		});
		check("an abandoned write makes the next statement re-validate (VN001 when not valid)", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "execute");
			ConnectionImpl c = connect(fake, Map.of());
			Timed<RawResult> first = timed(() -> call(c, 100, StatementResult.Kind.COUNT, null), 100 + BOUND_MS + 3000);
			require("VT000".equals(code(first.error())) && first.error().getMessage().contains("may or may not"),
					"first " + first.error());
			require(c.dirty, "dirty");
			fake.hanging.clear();
			fake.release.countDown();
			fake.valid = false;
			Timed<RawResult> second = timed(() -> call(c, 1000), 1000 + BOUND_MS + 3000);
			require("VN001".equals(code(second.error())) && "vecdsl.deadline.dirty".equals(detail(second.error())),
					"second " + second.error());
			fake.valid = true;
			Timed<RawResult> third = timed(() -> call(c, 1000), 1000 + BOUND_MS + 3000);
			require(third.error() == null && !c.dirty, "third " + third);
		});
		check("cancel of a call that ignores it gets VT002 after the grace", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, true, "execute");
			ConnectionImpl c = connect(fake, Map.of());
			AtomicBoolean cancel = new AtomicBoolean();
			Thread canceller = new Thread(() -> {
				try {
					Thread.sleep(200);
				} catch (InterruptedException e) {
					return;
				}
				cancel.set(true);
			});
			canceller.start();
			Timed<RawResult> t = timed(() -> call(c, 0, StatementResult.Kind.ROWS, cancel), 200 + 2000 + BOUND_MS + 3000);
			require("VT002".equals(code(t.error())) && "vecdsl.cancelled".equals(detail(t.error())), "error " + t.error());
			require(t.millis() <= 200 + 2000 + BOUND_MS, t.millis() + " ms");
		});
		check("connect that never returns gets VT001, and a late session is closed", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "open");
			Timed<Connection> t = timed(() -> connect(fake, Map.of("deadline.connectMs", 300)), 300 + BOUND_MS + 3000);
			require("VT001".equals(code(t.error())) && ((VdbcException) t.error()).isTransient(), "error " + t.error());
			require(t.millis() <= 300 + BOUND_MS, t.millis() + " ms");
			fake.hanging.clear();
			fake.release.countDown();
			for (int i = 0; i < 100 && fake.closed.isEmpty(); i++) {
				Thread.sleep(20);
			}
			require(fake.closed.size() == 1, "the session opened after the deadline is closed by the core");
		});
		check("wrap that never returns gets VT001", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "wrap");
			CoreRegistry.register(fake);
			try {
				Timed<Connection> t = timed(() -> registry.wrap(new Object(), "pinecone", Map.of("deadline.connectMs", 200),
						null), 200 + BOUND_MS + 3000);
				require("VT001".equals(code(t.error())) && t.millis() <= 200 + BOUND_MS, t.millis() + " ms");
			} finally {
				CoreRegistry.unregister(fake);
			}
		});
		check("deadline options are checked and are not passed to the driver", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false);
			Map<String, Object> options = new LinkedHashMap<>();
			options.put("deadline.statementMs", 50);
			options.put("region", "eu");
			connect(fake, options).close();
			require(Map.of("region", "eu").equals(fake.opened.get()), "options " + fake.opened.get());
			try {
				connect(fake, Map.of("deadline.statementMs", 0));
				throw new AssertionError("accepted a deadline of 0");
			} catch (VdbcException e) {
				require("VN000".equals(e.getCode()), "code " + e.getCode());
			}
		});
		check("isValid that never answers is false within its timeout", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "isValid");
			ConnectionImpl c = connect(fake, Map.of());
			Timed<Boolean> t = timed(() -> c.isValid(200), 200 + BOUND_MS + 3000);
			require(Boolean.FALSE.equals(t.value()) && t.millis() <= 200 + BOUND_MS, t.millis() + " ms " + t.value());
			Timed<Object> closing = timed(() -> {
				c.close();
				return null;
			}, 2000 + BOUND_MS + 3000);
			require(closing.error() == null, "close " + closing.error());
		});
		check("isValid without a timeout uses the connection deadline", () -> {
			Fake fake = new Fake(Capabilities.TimeoutEnforcement.CORE, false, "isValid");
			ConnectionImpl c = connect(fake, Map.of("deadline.validMs", 250));
			Timed<Boolean> t = timed(() -> c.isValid(0), 250 + BOUND_MS + 3000);
			require(Boolean.FALSE.equals(t.value()) && t.millis() <= 250 + BOUND_MS, t.millis() + " ms");
		});
		check("a prepare whose toolchain request never returns raises VT000; a second prepare is bounded too", () -> {
			org.ftn.vecDSL.cli.Server server = new org.ftn.vecDSL.cli.Server(new org.ftn.vecDSL.cli.Toolchain(),
					new java.io.PrintStream(java.io.OutputStream.nullOutputStream()));
			CountDownLatch release = new CountDownLatch(1);
			RELEASES.add(release);
			ToolchainBridge.BRIDGE.replaceForTests(() -> line -> {
				if (line.contains("\"method\":\"prepare\"")) {
					block(release);
				}
				return server.handle(line);
			});
			try {
				String text = "script s\ncreate collection c { primary id field id type int } if-not-exists\n";
				ConnectionImpl c = (ConnectionImpl) registry.connect("vecdsl:duckdb::memory:",
						Map.of("deadline.prepareMs", 1500), null);
				List<Timed<Object>> first = new ArrayList<>();
				Thread firstThread = new Thread(() -> {
					try {
						first.add(timed(() -> c.prepare(text), 1500 + BOUND_MS + 5000));
					} catch (InterruptedException e) {
						Thread.currentThread().interrupt();
					}
				});
				firstThread.start();
				Thread.sleep(500);
				ConnectionImpl d = (ConnectionImpl) registry.connect("vecdsl:duckdb::memory:",
						Map.of("deadline.prepareMs", 300), null);
				Timed<Object> second = timed(() -> d.prepare(text), 300 + BOUND_MS + 3000);
				require("VT000".equals(code(second.error())) && second.millis() <= 300 + BOUND_MS,
						second.millis() + " ms " + second.error());
				firstThread.join(10_000);
				require(first.size() == 1, "first prepare");
				Timed<Object> one = first.get(0);
				require("VT000".equals(code(one.error())) && "vecdsl.deadline".equals(detail(one.error())),
						"first " + one.error());
				require(one.millis() <= 1500 + BOUND_MS, one.millis() + " ms");
				release.countDown();
				Thread.sleep(300);
			} finally {
				release.countDown();
				ToolchainBridge.BRIDGE.replaceForTests(null);
			}
		});
	}

	/** A driver whose execute runs the action the test gives it. */
	static class Scripted extends Fake {
		volatile Function<ExecutionContext, Object> action;

		Scripted(Function<ExecutionContext, Object> action) {
			super(Capabilities.TimeoutEnforcement.CORE, true);
			this.action = action;
		}

		@Override
		public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
				ExecutionContext context) {
			return new RawResult.Value(action.apply(context));
		}
	}

	static Object value(RawResult result) {
		return ((RawResult.Value) result).json();
	}

	static boolean ended(Thread thread, long limitMillis) throws InterruptedException {
		thread.join(limitMillis);
		return !thread.isAlive();
	}

	/** The connection's thread: the guarantees of the core-owned deadlines hold as with a thread per statement. */
	void worker() {
		check("the statements and probes of a connection share one thread, which close() ends", () -> {
			ConnectionImpl c = connect(new Scripted(context -> Thread.currentThread()), Map.of());
			Thread first = (Thread) value(call(c, 0));
			for (int i = 0; i < 10; i++) {
				require(value(call(c, 0)) == first && c.isValid(1000), "another thread");
			}
			require(first != Thread.currentThread() && first.isDaemon(), "a daemon thread of its own");
			c.close();
			require(!first.isAlive(), "the thread is alive after close()");
		});
		check("a statement after a timeout never gets the late result, and a stuck thread is replaced", () -> {
			CountDownLatch release = new CountDownLatch(1);
			RELEASES.add(release);
			AtomicReference<Thread> stuck = new AtomicReference<>();
			Scripted fake = new Scripted(null);
			fake.action = context -> {
				if (stuck.compareAndSet(null, Thread.currentThread())) {
					block(release);
					return "late";
				}
				return "own";
			};
			ConnectionImpl c = connect(fake, Map.of());
			require("VT000".equals(code(timed(() -> call(c, 100), 100 + BOUND_MS + 3000).error())), "no timeout");
			release.countDown();
			for (int i = 0; i < 3; i++) {
				require("own".equals(value(call(c, 3000))), "the late result");
			}
			c.close();
			require(ended(stuck.get(), 2000), "a thread is left");
		});
		check("cancel stops the statement and the next one runs", () -> {
			Scripted fake = new Scripted(context -> {
				while (!context.cancelled()) {
					Thread.onSpinWait();
				}
				Thread.currentThread().interrupt();
				throw new IllegalStateException("interrupted");
			});
			ConnectionImpl c = connect(fake, Map.of());
			AtomicBoolean cancel = new AtomicBoolean();
			Thread canceller = new Thread(() -> cancel.set(true));
			Timed<RawResult> t = timed(() -> {
				canceller.start();
				return call(c, 0, StatementResult.Kind.ROWS, cancel);
			}, 5000);
			require("VT002".equals(code(t.error())), "error " + t.error());
			fake.action = context -> Thread.currentThread().isInterrupted();
			require(Boolean.FALSE.equals(value(call(c, 0))), "an interrupt reached the next statement");
			c.close();
		});
		check("close() while a statement of another thread runs, which keeps its own result", () -> {
			CountDownLatch release = new CountDownLatch(1);
			CountDownLatch entered = new CountDownLatch(1);
			RELEASES.add(release);
			AtomicReference<Thread> used = new AtomicReference<>();
			Scripted fake = new Scripted(context -> {
				used.set(Thread.currentThread());
				entered.countDown();
				block(release);
				return "own";
			});
			ConnectionImpl c = connect(fake, Map.of());
			AtomicReference<Object> got = new AtomicReference<>();
			Thread running = new Thread(() -> got.set(value(call(c, 0))));
			running.start();
			require(entered.await(5, TimeUnit.SECONDS), "not started");
			Timed<Object> closing = timed(() -> {
				c.close();
				return null;
			}, 5000);
			require(closing.error() == null && fake.closed.size() == 1 && got.get() == null, "close " + closing.error());
			release.countDown();
			running.join(5000);
			require("own".equals(got.get()) && ended(used.get(), 2000), "result " + got.get());
		});
		check("statements of two threads that overlap do not wait for each other", () -> {
			java.util.concurrent.CyclicBarrier both = new java.util.concurrent.CyclicBarrier(2);
			ConnectionImpl c = connect(new Scripted(context -> {
				try {
					both.await(3, TimeUnit.SECONDS);
				} catch (Exception e) {
					return "alone";
				}
				return "both";
			}), Map.of());
			List<Object> got = new CopyOnWriteArrayList<>();
			Thread one = new Thread(() -> got.add(value(call(c, 0))));
			one.start();
			got.add(value(call(c, 0)));
			one.join(5000);
			require(List.of("both", "both").equals(got), "got " + got);
			c.close();
		});
		check("an idle thread ends by itself and the next statement gets a new one", () -> {
			Deadline.Worker worker = new Deadline.Worker("vecdsl-connection", 50);
			Thread first = worker.call(Thread::currentThread).thread();
			require(ended(first, 2000), "idle and alive");
			Deadline.Call<String> next = worker.call(() -> "next");
			require(next.waitUntil(Deadline.endAfter(2000), null) == Deadline.Outcome.DONE && "next".equals(next.result()),
					"the next call did not run");
			worker.stop();
		});
	}

	public static void main(String[] args) throws Exception {
		DeadlineTests tests = new DeadlineTests();
		long started = System.nanoTime();
		try {
			tests.run();
			tests.worker();
		} finally {
			for (CountDownLatch release : RELEASES) {
				release.countDown();
			}
		}
		System.out.println("deadline tests (java core): " + tests.passed + " passed, " + tests.failed + " failed ("
				+ (System.nanoTime() - started) / 1_000_000 + " ms)");
		System.exit(tests.failed > 0 ? 1 : 0);
	}
}
