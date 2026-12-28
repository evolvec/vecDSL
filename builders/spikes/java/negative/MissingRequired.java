// expect: method builder in record Count cannot be applied to given types
import org.ftn.vecdsl.builder.spike.IrSpike.Count;
class MissingRequired { Count count = Count.builder().name("c").build(); }
