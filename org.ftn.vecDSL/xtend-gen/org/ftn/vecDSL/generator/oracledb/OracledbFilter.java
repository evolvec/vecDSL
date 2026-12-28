package org.ftn.vecDSL.generator.oracledb;

import com.google.common.collect.Iterables;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.xbase.lib.CollectionLiterals;
import org.eclipse.xtext.xbase.lib.Functions.Function1;
import org.eclipse.xtext.xbase.lib.IterableExtensions;
import org.eclipse.xtext.xbase.lib.ListExtensions;
import org.eclipse.xtext.xbase.lib.Pair;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.generator.oracledb.OracledbSql;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.AndCondition;
import org.ftn.vecDSL.vecDSL.Condition;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.ElementPredicate;
import org.ftn.vecDSL.vecDSL.ElementScope;
import org.ftn.vecDSL.vecDSL.EnvRef;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.FilterBlock;
import org.ftn.vecDSL.vecDSL.GeoPredicate;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.NotCondition;
import org.ftn.vecDSL.vecDSL.NullLit;
import org.ftn.vecDSL.vecDSL.OrCondition;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.Predicate;
import org.ftn.vecDSL.vecDSL.SparseLit;

/**
 * Translates a vecDSL filter into OracledbSql conditions, which OracledbSql renders as a WHERE clause with bind variables.
 * Fields are columns; a path below a nested or json field reads the JSON value with JSON_VALUE, returning the sub-field's
 * type. A negation matches rows where the negated condition is not true (CASE WHEN ... THEN 1 ELSE 0 END = 0), so rows with a null value match it,
 * as the other vecDSL targets treat records without the field. An element condition (the 'within' clause, the 'any'
 * predicate) tests the elements of a JSON array one at a time: its paths start at the element (MAPPING.md O34).
 */
@SuppressWarnings("all")
public class OracledbFilter {
  private static final Map<EScalarDType, String> PATH_KINDS = Collections.<EScalarDType, String>unmodifiableMap(CollectionLiterals.<EScalarDType, String>newHashMap(Pair.<EScalarDType, String>of(EScalarDType.INT, "number"), Pair.<EScalarDType, String>of(EScalarDType.BIGINT, "number"), Pair.<EScalarDType, String>of(EScalarDType.INT8, "number"), Pair.<EScalarDType, String>of(EScalarDType.FLOAT, "number"), Pair.<EScalarDType, String>of(EScalarDType.DOUBLE, "number"), Pair.<EScalarDType, String>of(EScalarDType.BOOL, "boolean"), Pair.<EScalarDType, String>of(EScalarDType.VARCHAR, "string"), Pair.<EScalarDType, String>of(EScalarDType.TEXT, "string"), Pair.<EScalarDType, String>of(EScalarDType.DATE, "date"), Pair.<EScalarDType, String>of(EScalarDType.DATETIME, "timestamp"), Pair.<EScalarDType, String>of(EScalarDType.TIMESTAMPTZ, "timestamptz"), Pair.<EScalarDType, String>of(EScalarDType.UUID, "string")));

  private final List<OracledbSql.Cond> collected = CollectionLiterals.<OracledbSql.Cond>newArrayList();

  /**
   * Whether the conditions translated here are those of one element of an array (paths relative to the element).
   */
  private final boolean inElement;

  public OracledbFilter() {
    this(false);
  }

  public OracledbFilter(final boolean inElement) {
    this.inElement = inElement;
  }

  /**
   * The 'within' clause of a vector search: the records with an element of the array that satisfies the clause's condition
   * (MAPPING.md O34). 'collapse' combines element scores, which these elements do not have.
   */
  public OracledbFilter within(final ElementScope scope) {
    OracledbFilter _xblockexpression = null;
    {
      if ((scope != null)) {
        if ((ModelUtil.written(scope, "collapse") || ModelUtil.written(scope, "collapseK"))) {
          throw Unsupported.of(OracledbStatements.NO_ELEMENT_SCORES);
        }
        OracledbSql.Cond _element = this.element(scope.getField(), ModelUtil.fieldName(scope.getField()), Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList()), scope.getCondition());
        this.collected.add(_element);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public OracledbFilter where(final FilterBlock block) {
    OracledbFilter _xblockexpression = null;
    {
      if ((block != null)) {
        OracledbSql.Cond _condition = this.condition(block.getCondition());
        this.collected.add(_condition);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  /**
   * A slice condition: tenant, namespace or partitions.
   */
  public OracledbFilter slice(final String column, final List<Code.Expr> values) {
    OracledbFilter _xblockexpression = null;
    {
      OracledbSql.Raw _raw = new OracledbSql.Raw(column, values);
      this.collected.add(_raw);
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public List<OracledbSql.Cond> parts() {
    return this.collected;
  }

  public boolean isEmpty() {
    return this.collected.isEmpty();
  }

  public OracledbSql.Cond condition(final Condition node) {
    OracledbSql.Cond _switchResult = null;
    boolean _matched = false;
    if (node instanceof AndCondition) {
      _matched=true;
      OracledbSql.Cond _condition = this.condition(((AndCondition)node).getLeft());
      OracledbSql.Cond _condition_1 = this.condition(((AndCondition)node).getRight());
      _switchResult = new OracledbSql.And(Collections.<OracledbSql.Cond>unmodifiableList(CollectionLiterals.<OracledbSql.Cond>newArrayList(_condition, _condition_1)));
    }
    if (!_matched) {
      if (node instanceof OrCondition) {
        _matched=true;
        OracledbSql.Cond _condition = this.condition(((OrCondition)node).getLeft());
        OracledbSql.Cond _condition_1 = this.condition(((OrCondition)node).getRight());
        _switchResult = new OracledbSql.Or(Collections.<OracledbSql.Cond>unmodifiableList(CollectionLiterals.<OracledbSql.Cond>newArrayList(_condition, _condition_1)));
      }
    }
    if (!_matched) {
      if (node instanceof NotCondition) {
        _matched=true;
        OracledbSql.Cond _condition = this.condition(((NotCondition)node).getOperand());
        _switchResult = new OracledbSql.Not(_condition);
      }
    }
    if (!_matched) {
      if (node instanceof Predicate) {
        _matched=true;
        _switchResult = this.test(((Predicate)node));
      }
    }
    if (!_matched) {
      if (node instanceof GeoPredicate) {
        _matched=true;
        throw Unsupported.of("geo predicates; not generated for Oracle by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to SDO_WITHIN_DISTANCE of Oracle Spatial");
      }
    }
    if (!_matched) {
      if (node instanceof ElementPredicate) {
        _matched=true;
        _switchResult = this.element(((ElementPredicate)node).getTarget());
      }
    }
    if (!_matched) {
      throw Unsupported.of(node.eClass().getName());
    }
    return _switchResult;
  }

  /**
   * The 'any' predicate: some element of the array at the path satisfies the condition.
   */
  private OracledbSql.Cond element(final FieldPath path) {
    OracledbSql.Cond _xblockexpression = null;
    {
      if (this.inElement) {
        throw Unsupported.of("element predicates (\'any\') inside an element condition");
      }
      String _rawPath = path.getRawPath();
      boolean _tripleNotEquals = (_rawPath != null);
      if (_tripleNotEquals) {
        throw Unsupported.of("raw paths; the generator filters declared fields and their sub-fields");
      }
      final Function1<Field, String> _function = (Field it) -> {
        return ModelUtil.fieldName(it);
      };
      EObject _eContainer = path.eContainer();
      _xblockexpression = this.element(ModelUtil.leaf(path), ModelUtil.fieldName(path.getField()), IterableExtensions.<String>toList(ListExtensions.<Field, String>map(path.getSubFields(), _function)), 
        ((ElementPredicate) _eContainer).getCondition());
    }
    return _xblockexpression;
  }

  private OracledbSql.Cond element(final Field array, final String column, final List<String> below, final Condition condition) {
    OracledbSql.Element _xblockexpression = null;
    {
      if ((((!(array instanceof PayloadField)) || (!Objects.equals(((PayloadField) array).getType(), EScalarDType.ARRAY))) || (!Collections.<EScalarDType>unmodifiableList(CollectionLiterals.<EScalarDType>newArrayList(EScalarDType.STRUCT, EScalarDType.JSON, EScalarDType.MAP)).contains(((PayloadField) array).getElementType())))) {
        String _fieldName = ModelUtil.fieldName(array);
        String _plus = ("elements of " + _fieldName);
        String _plus_1 = (_plus + ", which is not an array of structs");
        throw Unsupported.of(_plus_1);
      }
      OracledbSql.Cond _xifexpression = null;
      if ((condition == null)) {
        _xifexpression = null;
      } else {
        _xifexpression = new OracledbFilter(true).condition(condition);
      }
      _xblockexpression = new OracledbSql.Element(column, below, _xifexpression);
    }
    return _xblockexpression;
  }

  private OracledbSql.Cond test(final Predicate p) {
    OracledbSql.Test _xblockexpression = null;
    {
      final FieldPath path = p.getTarget();
      String _rawPath = path.getRawPath();
      boolean _tripleNotEquals = (_rawPath != null);
      if (_tripleNotEquals) {
        throw Unsupported.of("raw paths; the generator filters declared fields and their sub-fields");
      }
      String _xifexpression = null;
      if (this.inElement) {
        _xifexpression = null;
      } else {
        _xifexpression = ModelUtil.fieldName(path.getField());
      }
      final String column = _xifexpression;
      List<String> _xifexpression_1 = null;
      if (this.inElement) {
        String _fieldName = ModelUtil.fieldName(path.getField());
        final Function1<Field, String> _function = (Field it) -> {
          return ModelUtil.fieldName(it);
        };
        List<String> _map = ListExtensions.<Field, String>map(path.getSubFields(), _function);
        _xifexpression_1 = IterableExtensions.<String>toList(Iterables.<String>concat(Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList(_fieldName)), _map));
      } else {
        final Function1<Field, String> _function_1 = (Field it) -> {
          return ModelUtil.fieldName(it);
        };
        _xifexpression_1 = IterableExtensions.<String>toList(ListExtensions.<Field, String>map(path.getSubFields(), _function_1));
      }
      final List<String> segments = _xifexpression_1;
      String _xifexpression_2 = null;
      boolean _isEmpty = segments.isEmpty();
      if (_isEmpty) {
        _xifexpression_2 = null;
      } else {
        _xifexpression_2 = OracledbFilter.leafKind(path);
      }
      final String pathKind = _xifexpression_2;
      Literal _text = p.getText();
      boolean _tripleNotEquals_1 = (_text != null);
      if (_tripleNotEquals_1) {
        String _literal = p.getTextOp().getLiteral();
        boolean _equals = Objects.equals(_literal, "fuzzy");
        if (_equals) {
          throw Unsupported.of("the fuzzy text operator; not generated for Oracle by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to the FUZZY operator of Oracle Text");
        }
        String _literal_1 = p.getTextOp().getLiteral();
        Code.Expr _operand = this.operand(p.getText());
        return new OracledbSql.Test(column, segments, pathKind, _literal_1, _operand, null);
      }
      Literal _lower = p.getLower();
      boolean _tripleNotEquals_2 = (_lower != null);
      if (_tripleNotEquals_2) {
        Code.Expr _operand_1 = this.operand(p.getLower());
        Code.Expr _operand_2 = this.operand(p.getUpper());
        return new OracledbSql.Test(column, segments, pathKind, "between", _operand_1, _operand_2);
      }
      boolean _written = ModelUtil.written(p, "lengthOp");
      if (_written) {
        boolean _contains = Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList("eq", "neq", "gt", "gte", "lt", "lte")).contains(p.getLengthOp().getLiteral());
        boolean _not = (!_contains);
        if (_not) {
          String _literal_2 = p.getLengthOp().getLiteral();
          String _plus = ("length " + _literal_2);
          String _plus_1 = (_plus + "; length tests compare with a number");
          throw Unsupported.of(_plus_1);
        }
        String _literal_3 = p.getLengthOp().getLiteral();
        String _plus_2 = ("length_" + _literal_3);
        Code.Num _num = Code.num(p.getLength());
        return new OracledbSql.Test(column, segments, pathKind, _plus_2, _num, null);
      }
      Literal _value = p.getValue();
      boolean _tripleEquals = (_value == null);
      if (_tripleEquals) {
        String _literal_4 = p.getUnaryOp().getLiteral();
        return new OracledbSql.Test(column, segments, pathKind, _literal_4, null, null);
      }
      Literal _value_1 = p.getValue();
      if ((_value_1 instanceof NullLit)) {
        throw Unsupported.of("comparisons with null; write is_null or is_not_null");
      }
      String _literal_5 = p.getOp().getLiteral();
      Code.Expr _operand_3 = this.operand(p.getValue());
      _xblockexpression = new OracledbSql.Test(column, segments, pathKind, _literal_5, _operand_3, null);
    }
    return _xblockexpression;
  }

  /**
   * The kind of a sub-field read with JSON_VALUE: its declared scalar type.
   */
  public static String leafKind(final FieldPath path) {
    String _xblockexpression = null;
    {
      final Field leaf = ModelUtil.leaf(path);
      if ((!(leaf instanceof PayloadField))) {
        throw Unsupported.of("a vector field below a nested field");
      }
      final String type = OracledbFilter.PATH_KINDS.get(((PayloadField) leaf).getType());
      if ((type == null)) {
        String _fieldName = ModelUtil.fieldName(leaf);
        String _plus = ("filters on sub-field " + _fieldName);
        String _plus_1 = (_plus + " of type ");
        String _literal = ((PayloadField) leaf).getType().getLiteral();
        String _plus_2 = (_plus_1 + _literal);
        throw Unsupported.of(_plus_2);
      }
      _xblockexpression = type;
    }
    return _xblockexpression;
  }

  private Code.Expr operand(final Literal literal) {
    Code.Expr _switchResult = null;
    boolean _matched = false;
    if (literal instanceof SparseLit) {
      _matched=true;
      throw Unsupported.of("sparse vectors in a filter");
    }
    if (!_matched) {
      if (literal instanceof EnvRef) {
        _matched=true;
        throw Unsupported.of("environment references in a filter");
      }
    }
    if (!_matched) {
      _switchResult = Literals.of(literal);
    }
    return _switchResult;
  }
}
