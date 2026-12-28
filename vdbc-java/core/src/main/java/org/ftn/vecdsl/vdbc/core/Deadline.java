/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.function.Supplier;

/**
 * Core-owned deadlines (SPEC 6.3, item 13; 6.4, "Execution", item 6; D33). A port of the Python core's
 * vecdsl._deadline.
 * <p>
 * Every API entry point that can block on a vendor SDK runs the SDK call on a daemon platform thread and waits for it
 * with a deadline the core owns. On expiry the caller gets its error at once, the worker is interrupted (a blocking
 * gRPC stub, OkHttp and the JDK's HttpClient give up on an interrupt; a socket read in plain java.net does not) and
 * the call is abandoned: its result is discarded and the connection remembers it, so that the next call on the
 * connection waits for it within its own deadline instead of running a second call on the same client.
 * <p>
 * Platform threads, not virtual threads: an SDK that blocks inside a synchronized block pins the carrier of a virtual
 * thread in Java 21, and an abandoned pinned virtual thread would take a carrier of the shared scheduler with it. Cost
 * of an abandoned call: one daemon thread (its stack is reserved, tens of KB resident) and the vendor's socket, until
 * the SDK returns or the owned client is closed by close().
 * <p>
 * The statements and probes of a connection run on one thread the connection keeps (Worker), because a new thread costs
 * tens of microseconds per statement. The thread of an abandoned call was interrupted and is never reused.
 */
final class Deadline {

	private Deadline() {
	}

	static final Map<String, Long> DEFAULTS;
	static {
		Map<String, Long> d = new LinkedHashMap<>();
		d.put("deadline.connectMs", 60_000L);
		d.put("deadline.statementMs", 600_000L);
		d.put("deadline.validMs", 30_000L);
		d.put("deadline.closeMs", 30_000L);
		d.put("deadline.prepareMs", 300_000L);
		DEFAULTS = java.util.Collections.unmodifiableMap(d);
	}

	/** When the driver passes setTimeout to the SDK (features().timeout() VENDOR), the core waits this much longer. */
	static final long VENDOR_GRACE_MS = 2_000;
	/** After cancel(), the time the driver has to stop the vendor call before the core abandons it with VT002. */
	static final long CANCEL_GRACE_MS = 2_000;
	/** The time close() waits for an abandoned call before it closes the client under it. */
	static final long CLOSE_GRACE_MS = 2_000;
	/** The detail of an error raised at a deadline. */
	static final String DETAIL = "vecdsl.deadline";
	private static final long POLL_MS = 20;

	/** The deadlines of one connection (milliseconds). */
	record Deadlines(long connectMs, long statementMs, long validMs, long closeMs, long prepareMs) {

		static final Deadlines DEFAULT = of(null);

		static Deadlines of(Map<String, Object> options) {
			Map<String, Long> values = new LinkedHashMap<>(DEFAULTS);
			if (options != null) {
				for (String key : DEFAULTS.keySet()) {
					Object value = options.get(key);
					if (value == null) {
						continue;
					}
					if (!(value instanceof Number n) || value instanceof Double d && (d.isNaN() || d.isInfinite())
							|| n.doubleValue() <= 0) {
						throw Errors.of("VN000", "the option " + key + " is a positive number of milliseconds, not "
								+ value, null, null, null);
					}
					values.put(key, n.longValue());
				}
			}
			return new Deadlines(values.get("deadline.connectMs"), values.get("deadline.statementMs"),
					values.get("deadline.validMs"), values.get("deadline.closeMs"), values.get("deadline.prepareMs"));
		}
	}

	/** The options without the deadline keys (the driver never sees them). */
	static Map<String, Object> vendorOptions(Map<String, Object> options) {
		if (options == null || options.isEmpty()) {
			return Map.of();
		}
		Map<String, Object> rest = new LinkedHashMap<>(options);
		rest.keySet().removeAll(DEFAULTS.keySet());
		return java.util.Collections.unmodifiableMap(rest);
	}

	static long endAfter(long millis) {
		return System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(millis);
	}

	static long leftMillis(long end) {
		return Math.max(0, TimeUnit.NANOSECONDS.toMillis(end - System.nanoTime()));
	}

	static long positive(long value, long fallback) {
		return value > 0 ? value : fallback;
	}

	enum Outcome {
		DONE, DEADLINE, CANCELLED
	}

	/** One blocking call on a daemon thread: a thread of its own, or the thread of a Worker. */
	static final class Call<T> {
		private final CountDownLatch done = new CountDownLatch(1);
		private final Supplier<T> work;
		private volatile Thread thread;
		private final Object lock = new Object();
		private volatile T value;
		private volatile Throwable error;
		private boolean abandoned;
		private Consumer<T> late;

		Call(Supplier<T> work, String name) {
			this.work = work;
			thread = daemon(this::execute, name);
		}

		/** The mark that ends a Worker's thread; it is never run. */
		private Call() {
			work = null;
		}

		private Call(Supplier<T> work, Worker worker) {
			this.work = work;
			thread = worker.run(this);
		}

		/** The body of the call, on its thread. */
		private void execute() {
			try {
				value = work.get();
			} catch (Throwable e) {
				error = e;
			} finally {
				Consumer<T> reclaim;
				synchronized (lock) {
					done.countDown();
					reclaim = abandoned ? late : null;
				}
				if (reclaim != null && error == null) {
					try {
						reclaim.accept(value);
					} catch (RuntimeException e) {
						// reclaiming a late result never raises anywhere
					}
				}
			}
		}

		Thread thread() {
			return thread;
		}

		boolean done() {
			return done.getCount() == 0;
		}

		/** Wait until the call ends, end passes, or, after cancelled turned true, the cancel grace passes. */
		Outcome waitUntil(long end, BooleanSupplier cancelled) {
			long cancelEnd = Long.MAX_VALUE;
			boolean cancelSeen = false;
			try {
				while (true) {
					long now = System.nanoTime();
					if (cancelled != null && !cancelSeen && cancelled.getAsBoolean()) {
						cancelSeen = true;
						cancelEnd = now + TimeUnit.MILLISECONDS.toNanos(CANCEL_GRACE_MS);
					}
					long limit = Math.min(end, cancelEnd);
					long step = Math.max(0, limit - now);
					if (cancelled != null && !cancelSeen) {
						step = Math.min(step, TimeUnit.MILLISECONDS.toNanos(POLL_MS));
					}
					if (done.await(step, TimeUnit.NANOSECONDS)) {
						return Outcome.DONE;
					}
					now = System.nanoTime();
					if (cancelSeen && now - cancelEnd >= 0) {
						return Outcome.CANCELLED;
					}
					if (now - end >= 0) {
						return Outcome.DEADLINE;
					}
				}
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				return done() ? Outcome.DONE : Outcome.DEADLINE;
			}
		}

		/** Discard the result and interrupt the worker; late receives a value that arrives after this. */
		void abandon(Consumer<T> reclaim) {
			abandon(reclaim, true);
		}

		/** Discard the result, interrupting the worker or not (the in-process toolchain is never interrupted). */
		void abandon(Consumer<T> reclaim, boolean interrupt) {
			boolean finished;
			synchronized (lock) {
				abandoned = true;
				late = reclaim;
				finished = done();
				if (!finished && interrupt) {
					// under the lock the call ends under, so that the interrupt never reaches a later call of the thread
					thread.interrupt();
				}
			}
			if (finished) {
				if (reclaim != null && error == null) {
					try {
						reclaim.accept(value);
					} catch (RuntimeException e) {
						// see above
					}
				}
			}
		}

		/** The value, or the worker's exception rethrown (unchecked as it was thrown). */
		T result() {
			Throwable e = error;
			if (e instanceof RuntimeException r) {
				throw r;
			}
			if (e instanceof Error r) {
				throw r;
			}
			if (e != null) {
				throw new IllegalStateException(e);
			}
			return value;
		}
	}

	private static Thread daemon(Runnable body, String name) {
		Thread thread = new Thread(body, name);
		thread.setDaemon(true);
		thread.start();
		return thread;
	}

	/**
	 * A daemon thread that runs the calls of one connection one after another. A call never waits for another one: when
	 * the thread still runs one (an abandoned call, or a call of another thread), the thread is left to it and the new
	 * call gets a new thread. The thread ends with stop(), after the call it runs, or when it was idle for IDLE_MS, so a
	 * connection that is never closed does not keep it.
	 */
	static final class Worker {
		static final long IDLE_MS = 10_000;
		private final String name;
		private final long idleMillis;
		private Loop loop;
		private CountDownLatch last;
		private boolean stopped;

		Worker(String name) {
			this(name, IDLE_MS);
		}

		Worker(String name, long idleMillis) {
			this.name = name;
			this.idleMillis = idleMillis;
		}

		<T> Call<T> call(Supplier<T> work) {
			return new Call<>(work, this);
		}

		private synchronized Thread run(Call<?> call) {
			boolean reusable = loop != null && (last == null || last.getCount() == 0) && loop.offer(call);
			if (!reusable) {
				if (loop != null) {
					loop.offer(null);
				}
				loop = new Loop(idleMillis);
				loop.offer(call);
				loop.thread = daemon(loop, name);
			}
			last = call.done;
			Thread thread = loop.thread;
			if (stopped) {
				loop.offer(null);
				loop = null;
			}
			return thread;
		}

		/** Ends the thread after the call it runs; an idle thread has ended when this returns. */
		void stop() {
			Loop ending;
			boolean idle;
			synchronized (this) {
				stopped = true;
				ending = loop;
				idle = last == null || last.getCount() == 0;
				loop = null;
			}
			if (ending == null) {
				return;
			}
			ending.offer(null);
			if (idle && ending.thread != Thread.currentThread()) {
				try {
					ending.thread.join(CLOSE_GRACE_MS);
				} catch (InterruptedException e) {
					Thread.currentThread().interrupt();
				}
			}
		}
	}

	/** The body of a Worker's thread. It does not refer to the Worker, and it keeps nothing of a finished call. */
	private static final class Loop implements Runnable {
		private static final Call<?> END = new Call<>();
		private final BlockingQueue<Call<?>> calls = new LinkedBlockingQueue<>();
		private final long idleMillis;
		private boolean ended;
		private Thread thread;

		Loop(long idleMillis) {
			this.idleMillis = idleMillis;
		}

		/** Hands over a call, or the end (null); false when the thread has ended or will not take another call. */
		synchronized boolean offer(Call<?> call) {
			if (ended) {
				return false;
			}
			ended = call == null;
			return calls.add(call == null ? END : call);
		}

		private synchronized boolean endWhenIdle() {
			ended = ended || calls.isEmpty();
			return calls.isEmpty();
		}

		@Override
		public void run() {
			ClassLoader loader = Thread.currentThread().getContextClassLoader();
			while (true) {
				Call<?> call = null;
				try {
					call = calls.poll(idleMillis, TimeUnit.MILLISECONDS);
				} catch (InterruptedException e) {
					// an interrupt that arrived after the call it was meant for ended
					continue;
				}
				if (call == END || call == null && endWhenIdle()) {
					return;
				}
				if (call != null) {
					call.execute();
					// what a call left on the thread does not reach the next one
					Thread.interrupted();
					Thread.currentThread().setContextClassLoader(loader);
				}
			}
		}
	}

	private static final ThreadLocal<Long> PREPARE_END = new ThreadLocal<>();

	/** The end (System.nanoTime) of the prepare deadline of the calling thread, else of the default prepare deadline. */
	static long prepareEnd() {
		Long end = PREPARE_END.get();
		return end != null ? end : endAfter(DEFAULTS.get("deadline.prepareMs"));
	}

	/** Run work under a prepare deadline; an enclosing one that ends sooner wins. */
	static <T> T withPrepareDeadline(long millis, Supplier<T> work) {
		Long saved = PREPARE_END.get();
		long end = endAfter(millis);
		PREPARE_END.set(saved == null ? end : (saved - end < 0 ? saved : end));
		try {
			return work.get();
		} finally {
			if (saved == null) {
				PREPARE_END.remove();
			} else {
				PREPARE_END.set(saved);
			}
		}
	}
}
