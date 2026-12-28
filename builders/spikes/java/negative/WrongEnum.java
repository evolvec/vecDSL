// expect: incompatible types: String cannot be converted to EMetric
import org.ftn.vecdsl.builder.spike.IrSpike.EMetric;
class WrongEnum { EMetric metric = "cosin"; }
