// Typing case 4 of 4: a string where a vector literal is expected, and a number where a reference is expected.
import org.ftn.vecdsl.builder.nodes.Count;
import org.ftn.vecdsl.builder.nodes.EQueryInputMode;
import org.ftn.vecdsl.builder.nodes.QueryInput;

class StringForVector {
    QueryInput query = QueryInput.builder(EQueryInputMode.VECTOR, "0.9, 0.1, 0.0").build(); // E: incompatible types: String cannot be converted to LiteralAny
    Count count = Count.builder(42).build(); // E: incompatible types: int cannot be converted to String
}
