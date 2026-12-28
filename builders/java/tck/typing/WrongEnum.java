// Typing case 1 of 4: an enumeration literal that the enumeration does not have.
import org.ftn.vecdsl.builder.nodes.EMetric;
import org.ftn.vecdsl.builder.nodes.EVectorDType;
import org.ftn.vecdsl.builder.nodes.VectorField;

class WrongEnum {
    EMetric metric = "cosin"; // E: incompatible types: String cannot be converted to EMetric
    VectorField field = VectorField.builder(EVectorDType.FLOAT_VECTOR).name("embedding").metric(EMetric.COSIN).build(); // E: cannot find symbol
}
