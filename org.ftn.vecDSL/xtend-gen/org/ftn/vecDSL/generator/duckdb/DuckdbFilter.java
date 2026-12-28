package org.ftn.vecDSL.generator.duckdb;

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
import org.ftn.vecDSL.generator.duckdb.DuckdbSql;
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
 * Translates a vecDSL filter into DuckdbSql conditions, which DuckdbSql renders as a WHERE clause with bound parameters.
 * Fields are columns; a path below a nested or json field reads the JSON value with ->> and casts it to the sub-field's type.
 * A negation matches rows where the negated condition is not true, so rows with a null value match it, as the other vecDSL
 * targets treat records without the field. An element condition (the 'within' clause, the 'any' predicate) tests the
 * elements of a JSON array one at a time: its paths start at the element (MAPPING.md note 53).
 */
@SuppressWarnings("all")
public class DuckdbFilter {
  private static final Map<EScalarDType, String> PATH_TYPES = Collections.<EScalarDType, String>unmodifiableMap(CollectionLiterals.<EScalarDType, String>newHashMap(Pair.<EScalarDType, String>of(EScalarDType.INT, "INTEGER"), Pair.<EScalarDType, String>of(EScalarDType.BIGINT, "BIGINT"), Pair.<EScalarDType, String>of(EScalarDType.INT8, "TINYINT"), Pair.<EScalarDType, String>of(EScalarDType.FLOAT, "FLOAT"), Pair.<EScalarDType, String>of(EScalarDType.DOUBLE, "DOUBLE"), Pair.<EScalarDType, String>of(EScalarDType.BOOL, "BOOLEAN"), Pair.<EScalarDType, String>of(EScalarDType.VARCHAR, "VARCHAR"), Pair.<EScalarDType, String>of(EScalarDType.TEXT, "VARCHAR"), Pair.<EScalarDType, String>of(EScalarDType.DATE, "DATE"), Pair.<EScalarDType, String>of(EScalarDType.DATETIME, "TIMESTAMP"), Pair.<EScalarDType, String>of(EScalarDType.TIMESTAMPTZ, "TIMESTAMPTZ"), Pair.<EScalarDType, String>of(EScalarDType.UUID, "UUID")));

  private final List<DuckdbSql.Cond> collected = CollectionLiterals.<DuckdbSql.Cond>newArrayList();

  /**
   * Whether the conditions translated here are those of one element of an array (paths relative to the element).
   */
  private final boolean inElement;

  public DuckdbFilter() {
    this(false);
  }

  public DuckdbFilter(final boolean inElement) {
    this.inElement = inElement;
  }

  /**
   * The 'within' clause of a vector search: the records with an element of the array that satisfies the clause's condition
   * (MAPPING.md note 53). 'collapse' combines element scores, which these elements do not have.
   */
  public DuckdbFilter within(final ElementScope scope) {
    DuckdbFilter _xblockexpression = null;
    {
      if ((scope != null)) {
        if ((ModelUtil.written(scope, "collapse") || ModelUtil.written(scope, "collapseK"))) {
          throw Unsupported.of(DuckdbStatements.NO_ELEMENT_SCORES);
        }
        DuckdbSql.Cond _element = this.element(scope.getField(), ModelUtil.fieldName(scope.getField()), Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList()), scope.getCondition());
        this.collected.add(_element);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public DuckdbFilter where(final FilterBlock block) {
    DuckdbFilter _xblockexpression = null;
    {
      if ((block != null)) {
        DuckdbSql.Cond _condition = this.condition(block.getCondition());
        this.collected.add(_condition);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  /**
   * A slice condition: tenant or namespace.
   */
  public DuckdbFilter slice(final String column, final List<Code.Expr> values) {
    DuckdbFilter _xblockexpression = null;
    {
      DuckdbSql.Raw _raw = new DuckdbSql.Raw(column, values);
      this.collected.add(_raw);
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public List<DuckdbSql.Cond> parts() {
    return this.collected;
  }

  public boolean isEmpty() {
    return this.collected.isEmpty();
  }

  public DuckdbSql.Cond condition(final Condition node) {
    DuckdbSql.Cond _switchResult = null;
    boolean _matched = false;
    if (node instanceof AndCondition) {
      _matched=true;
      DuckdbSql.Cond _condition = this.condition(((AndCondition)node).getLeft());
      DuckdbSql.Cond _condition_1 = this.condition(((AndCondition)node).getRight());
      _switchResult = new DuckdbSql.And(Collections.<DuckdbSql.Cond>unmodifiableList(CollectionLiterals.<DuckdbSql.Cond>newArrayList(_condition, _condition_1)));
    }
    if (!_matched) {
      if (node instanceof OrCondition) {
        _matched=true;
        DuckdbSql.Cond _condition = this.condition(((OrCondition)node).getLeft());
        DuckdbSql.Cond _condition_1 = this.condition(((OrCondition)node).getRight());
        _switchResult = new DuckdbSql.Or(Collections.<DuckdbSql.Cond>unmodifiableList(CollectionLiterals.<DuckdbSql.Cond>newArrayList(_condition, _condition_1)));
      }
    }
    if (!_matched) {
      if (node instanceof NotCondition) {
        _matched=true;
        DuckdbSql.Cond _condition = this.condition(((NotCondition)node).getOperand());
        _switchResult = new DuckdbSql.Not(_condition);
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
        throw Unsupported.of(("geo predicates; " + DuckdbStatements.NO_SPATIAL));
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
  private DuckdbSql.Cond element(final FieldPath path) {
    DuckdbSql.Cond _xblockexpression = null;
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

  private DuckdbSql.Cond element(final Field array, final String column, final List<String> below, final Condition condition) {
    DuckdbSql.Element _xblockexpression = null;
    {
      if ((((!(array instanceof PayloadField)) || (!Objects.equals(((PayloadField) array).getType(), EScalarDType.ARRAY))) || (!Collections.<EScalarDType>unmodifiableList(CollectionLiterals.<EScalarDType>newArrayList(EScalarDType.STRUCT, EScalarDType.JSON, EScalarDType.MAP)).contains(((PayloadField) array).getElementType())))) {
        String _fieldName = ModelUtil.fieldName(array);
        String _plus = ("elements of " + _fieldName);
        String _plus_1 = (_plus + ", which is not an array of structs");
        throw Unsupported.of(_plus_1);
      }
      DuckdbSql.Cond _xifexpression = null;
      if ((condition == null)) {
        _xifexpression = null;
      } else {
        _xifexpression = new DuckdbFilter(true).condition(condition);
      }
      _xblockexpression = new DuckdbSql.Element(column, below, _xifexpression);
    }
    return _xblockexpression;
  }

  private DuckdbSql.Cond test(final Predicate p) {
    DuckdbSql.Test _xblockexpression = null;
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
        _xifexpression_2 = DuckdbFilter.leafType(path);
      }
      final String pathType = _xifexpression_2;
      Literal _text = p.getText();
      boolean _tripleNotEquals_1 = (_text != null);
      if (_tripleNotEquals_1) {
        String _literal = p.getTextOp().getLiteral();
        boolean _equals = Objects.equals(_literal, "fuzzy");
        if (_equals) {
          throw Unsupported.of(("the fuzzy text operator; " + DuckdbStatements.NO_FUZZY));
        }
        String _literal_1 = p.getTextOp().getLiteral();
        Code.Expr _operand = this.operand(p.getText());
        return new DuckdbSql.Test(column, segments, pathType, _literal_1, _operand, null);
      }
      Literal _lower = p.getLower();
      boolean _tripleNotEquals_2 = (_lower != null);
      if (_tripleNotEquals_2) {
        Code.Expr _operand_1 = this.operand(p.getLower());
        Code.Expr _operand_2 = this.operand(p.getUpper());
        return new DuckdbSql.Test(column, segments, pathType, "between", _operand_1, _operand_2);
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
        return new DuckdbSql.Test(column, segments, pathType, _plus_2, _num, null);
      }
      Literal _value = p.getValue();
      boolean _tripleEquals = (_value == null);
      if (_tripleEquals) {
        String _literal_4 = p.getUnaryOp().getLiteral();
        return new DuckdbSql.Test(column, segments, pathType, _literal_4, null, null);
      }
      Literal _value_1 = p.getValue();
      if ((_value_1 instanceof NullLit)) {
        throw Unsupported.of("comparisons with null; write is_null or is_not_null");
      }
      String _literal_5 = p.getOp().getLiteral();
      Code.Expr _operand_3 = this.operand(p.getValue());
      _xblockexpression = new DuckdbSql.Test(column, segments, pathType, _literal_5, _operand_3, null);
    }
    return _xblockexpression;
  }

  /**
   * The SQL type of a sub-field read from JSON: its declared scalar type.
   */
  public static String leafType(final FieldPath path) {
    String _xblockexpression = null;
    {
      final Field leaf = ModelUtil.leaf(path);
      if ((!(leaf instanceof PayloadField))) {
        throw Unsupported.of("a vector field below a nested field");
      }
      final String type = DuckdbFilter.PATH_TYPES.get(((PayloadField) leaf).getType());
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
