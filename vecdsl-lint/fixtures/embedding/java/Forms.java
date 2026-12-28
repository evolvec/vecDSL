// Fixture of EMBEDDING.md: every Java form, text blocks, escapes, and the cases that are not fragments.
package example;

import static org.ftn.vecdsl.vdbc.Vdbc.prepare;

class Forms {
    char quote = '"';
    // language=vecdsl
    String catalog = """
        script catalog
          targets [ duckdb ]\s
        n: count in items \
        continued
        """;
    String inline = /* language=vecdsl */ """
            script inline
            n: count in items""";
    String tabs = /* language=vecdsl */ """
	script tabs
	  n: count in x
	""";
    Object first = prepare("script esc\n\tn: count in caf\u00e9 \351 \"q\"", "duckdb");
    Object second = conn.prepare("""
        script call
        n: count in items
        """);
    Object fmt = conn.prepare("script fmt %s".formatted(name));
    Object plus = conn.prepare("script plus " + suffix);
    // language=vecdsl
    int none = 1; String later = "the marker stops at ;";
    Object sql = statement.prepare("SELECT 1");
}
