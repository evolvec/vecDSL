// expect: incompatible types: FieldPath cannot be converted to ConditionAny
import org.ftn.vecdsl.builder.spike.IrSpike.ConditionAny;
import org.ftn.vecdsl.builder.spike.IrSpike.FieldPath;
class WrongUnion { ConditionAny condition = FieldPath.builder().field("products.price").build(); }
