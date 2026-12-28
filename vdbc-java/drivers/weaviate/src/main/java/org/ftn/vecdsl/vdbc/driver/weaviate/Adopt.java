/*
 * vecdsl-driver-weaviate for Java (io.github.evolvec.vecdsl:vecdsl-driver-weaviate 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.weaviate;

import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Map;

/**
 * Adopting a generated runtime's Client over a connection the driver already holds: the Java counterpart of the
 * Python driver's {@code Client.__new__(Client)} and attribute assignment. The runtime's Client has no
 * constructor that adopts a connection, and its fields are package-private and final, so the instance is allocated
 * without running a constructor and its fields are set by reflection. The generated classes are in the unnamed module
 * of the core's module class loader (or of the driver's), so reflection reaches them.
 */
final class Adopt {

	private Adopt() {
	}

	private static final Object UNSAFE;
	private static final Method ALLOCATE;

	static {
		try {
			Class<?> unsafe = Class.forName("sun.misc.Unsafe");
			Field the = unsafe.getDeclaredField("theUnsafe");
			the.setAccessible(true);
			UNSAFE = the.get(null);
			ALLOCATE = unsafe.getMethod("allocateInstance", Class.class);
		} catch (ReflectiveOperationException | RuntimeException e) {
			throw new ExceptionInInitializerError(e);
		}
	}

	/** An instance of type whose constructor has not run. */
	static Object allocate(Class<?> type) {
		try {
			return ALLOCATE.invoke(UNSAFE, type);
		} catch (InvocationTargetException e) {
			throw new IllegalStateException("cannot allocate " + type.getName() + ": " + e.getCause(), e.getCause());
		} catch (IllegalAccessException e) {
			throw new IllegalStateException("cannot allocate " + type.getName(), e);
		}
	}

	private static Field field(Class<?> type, String name) throws NoSuchFieldException {
		for (Class<?> c = type; c != null; c = c.getSuperclass()) {
			try {
				Field f = c.getDeclaredField(name);
				f.setAccessible(true);
				return f;
			} catch (NoSuchFieldException e) {
				// the superclass
			}
		}
		throw new NoSuchFieldException(type.getName() + "." + name);
	}

	static void set(Object target, String name, Object value) {
		try {
			field(target.getClass(), name).set(target, value);
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("the generated runtime's " + target.getClass().getName() + " has no field "
					+ name + " the driver can set (" + e + ")", e);
		}
	}

	static Object get(Object target, String name) {
		try {
			return field(target.getClass(), name).get(target);
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("the generated runtime's " + target.getClass().getName() + " has no field "
					+ name + " (" + e + ")", e);
		}
	}

	/** Calls a method of the generated runtime's Client (one String argument), unwrapping its exception. */
	static Object call(Object target, String name, String argument) {
		try {
			Method m = target.getClass().getDeclaredMethod(name, String.class);
			m.setAccessible(true);
			return m.invoke(target, argument);
		} catch (InvocationTargetException e) {
			Throwable cause = e.getCause();
			if (cause instanceof RuntimeException r) {
				throw r;
			}
			if (cause instanceof Error err) {
				throw err;
			}
			throw new IllegalStateException(cause.getMessage(), cause);
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("the generated runtime's Client has no method " + name, e);
		}
	}

	/** The nested class of a generated runtime class, for example DuckdbRuntime$Client. */
	static Class<?> nested(Class<?> runtime, String simple) {
		for (Class<?> c : runtime.getDeclaredClasses()) {
			if (c.getSimpleName().equals(simple)) {
				return c;
			}
		}
		throw new IllegalStateException("the generated runtime " + runtime.getName() + " has no class " + simple);
	}

	/** The runtime's own refusal (UnsupportedFeature, SPEC 9.4 rule 2), of the driver's copy or a module's. */
	static boolean isRuntimeRefusal(Throwable error) {
		return error instanceof UnsupportedOperationException && error.getClass().getSimpleName().equals("UnsupportedFeature")
				&& error.getClass().getEnclosingClass() != null
				&& error.getClass().getEnclosingClass().getSimpleName().endsWith("Runtime");
	}

	/**
	 * A static map of a generated runtime class (its private endpoint table), for the driver's own copy and for each
	 * generated module's copy alike.
	 */
	@SuppressWarnings("unchecked")
	static <K, V> Map<K, V> table(Class<?> runtime, String name) {
		try {
			Field f = runtime.getDeclaredField(name);
			f.setAccessible(true);
			return (Map<K, V>) f.get(null);
		} catch (ReflectiveOperationException | ClassCastException e) {
			throw new IllegalStateException("the generated runtime " + runtime.getName() + " has no table " + name + " ("
					+ e + ")", e);
		}
	}

	/** An instance of a private nested class of a generated runtime (its Endpoint record), by its constructor. */
	static Object construct(Class<?> type, Class<?>[] parameters, Object... arguments) {
		try {
			java.lang.reflect.Constructor<?> c = type.getDeclaredConstructor(parameters);
			c.setAccessible(true);
			return c.newInstance(arguments);
		} catch (InvocationTargetException e) {
			throw new IllegalStateException("cannot build " + type.getName() + ": " + e.getCause(), e.getCause());
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("cannot build " + type.getName() + " (" + e + ")", e);
		}
	}
}
