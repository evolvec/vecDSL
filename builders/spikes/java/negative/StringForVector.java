// expect: incompatible types: String cannot be converted to LiteralAny
import org.ftn.vecdsl.builder.spike.IrSpike.FieldPath;
import org.ftn.vecdsl.builder.spike.IrSpike.Predicate;
class StringForVector { Predicate p = Predicate.builder(FieldPath.builder().field("p.v").build()).value("0.9, 0.1").build(); }
