package org.ftn.vecdsl.builder;

/**
 * A value the node layer cannot hold: a missing required component, a reference that is not a qualified name, a null
 * list item. The message names the record and the component. Wrong types, enumeration literals and union membership
 * are compile errors in Java (BUILDERS.md, section 5).
 */
public final class BuilderError extends IllegalArgumentException {
    private static final long serialVersionUID = 1L;

    /** An error with its message. */
    public BuilderError(String message) {
        super(message);
    }
}
