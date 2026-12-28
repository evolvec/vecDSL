// Typing case 2 of 4: members that every grammar derivation of the class assigns, left out.
import org.ftn.vecdsl.builder.nodes.Count;
import org.ftn.vecdsl.builder.nodes.Drop;

class MissingRequired {
    Count count = Count.builder().name("c").build(); // E: method builder in record Count cannot be applied to given types
    Drop drop = Drop.builder().name("dropOld").build(); // E: method builder in record Drop cannot be applied to given types
}
