import org.ftn.vecdsl.vdbc.*;
class Crlf {
    Object p = conn.prepare("""
        script crlf
          n: count in c
        """);
}
