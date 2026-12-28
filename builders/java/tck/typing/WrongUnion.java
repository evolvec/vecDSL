// Typing case 3 of 4: a node that the union of the member does not admit.
import org.ftn.vecdsl.builder.nodes.ConditionAny;
import org.ftn.vecdsl.builder.nodes.Create;
import org.ftn.vecdsl.builder.nodes.FieldPath;
import org.ftn.vecdsl.builder.nodes.Insert;

class WrongUnion {
    ConditionAny condition = FieldPath.builder().field("products.price").build(); // E: incompatible types: FieldPath cannot be converted to ConditionAny
    Create create = Create.builder().definition(Insert.builder("products", null).build()).build(); // E: incompatible types: Insert cannot be converted to
}
