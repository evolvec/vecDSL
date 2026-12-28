package org.ftn.vecDSL.generator.pgvector;

import com.google.common.collect.Iterables;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import org.eclipse.emf.ecore.EObject;
import org.eclipse.xtext.xbase.lib.CollectionLiterals;
import org.eclipse.xtext.xbase.lib.Conversions;
import org.eclipse.xtext.xbase.lib.Functions.Function1;
import org.eclipse.xtext.xbase.lib.IterableExtensions;
import org.eclipse.xtext.xbase.lib.ListExtensions;
import org.eclipse.xtext.xbase.lib.Pair;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.AndCondition;
import org.ftn.vecDSL.vecDSL.BoolLit;
import org.ftn.vecDSL.vecDSL.Condition;
import org.ftn.vecDSL.vecDSL.EParamType;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.ElementPredicate;
import org.ftn.vecDSL.vecDSL.ElementScope;
import org.ftn.vecDSL.vecDSL.EnvRef;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.FilterBlock;
import org.ftn.vecDSL.vecDSL.GeoPredicate;
import org.ftn.vecDSL.vecDSL.ListLit;
import org.ftn.vecDSL.vecDSL.Literal;
import org.ftn.vecDSL.vecDSL.NotCondition;
import org.ftn.vecDSL.vecDSL.NullLit;
import org.ftn.vecDSL.vecDSL.NumberLit;
import org.ftn.vecDSL.vecDSL.OrCondition;
import org.ftn.vecDSL.vecDSL.ParamRef;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.Predicate;
import org.ftn.vecDSL.vecDSL.SparseLit;
import org.ftn.vecDSL.vecDSL.StringLit;

/**
 * Translates a vecDSL filter into PgvectorSql conditions, which PgvectorSql renders as a WHERE clause with bound
 * parameters. Fields are columns; a path below a nested or json field reads the jsonb value with #>> and casts it to the
 * sub-field's type. A negation matches rows where the negated condition is not true, so rows with a null value match it,
 * as the other vecDSL targets treat records without the field. An element condition (the 'within' clause, the 'any'
 * predicate) tests the elements of a jsonb array one at a time: its paths start at the element (MAPPING.md note 37).
 */
@SuppressWarnings("all")
public class PgvectorFilter {
  private static final Map<EScalarDType, String> PATH_TYPES = Collections.<EScalarDType, String>unmodifiableMap(CollectionLiterals.<EScalarDType, String>newHashMap(Pair.<EScalarDType, String>of(EScalarDType.INT, "integer"), Pair.<EScalarDType, String>of(EScalarDType.BIGINT, "bigint"), Pair.<EScalarDType, String>of(EScalarDType.INT8, "smallint"), Pair.<EScalarDType, String>of(EScalarDType.FLOAT, "real"), Pair.<EScalarDType, String>of(EScalarDType.DOUBLE, "double precision"), Pair.<EScalarDType, String>of(EScalarDType.BOOL, "boolean"), Pair.<EScalarDType, String>of(EScalarDType.VARCHAR, "text"), Pair.<EScalarDType, String>of(EScalarDType.TEXT, "text"), Pair.<EScalarDType, String>of(EScalarDType.DATE, "date"), Pair.<EScalarDType, String>of(EScalarDType.DATETIME, "timestamp"), Pair.<EScalarDType, String>of(EScalarDType.TIMESTAMPTZ, "timestamptz"), Pair.<EScalarDType, String>of(EScalarDType.UUID, "uuid")));

  private final List<PgvectorSql.Cond> collected = CollectionLiterals.<PgvectorSql.Cond>newArrayList();

  /**
   * Whether the conditions translated here are those of one element of an array (paths relative to the element).
   */
  private final boolean inElement;

  public PgvectorFilter() {
    this(false);
  }

  public PgvectorFilter(final boolean inElement) {
    this.inElement = inElement;
  }

  /**
   * The 'within' clause of a vector search: the records with an element of the array that satisfies the clause's condition
   * (MAPPING.md note 37). 'collapse' combines element scores, which these elements do not have.
   */
  public PgvectorFilter within(final ElementScope scope) {
    PgvectorFilter _xblockexpression = null;
    {
      if ((scope != null)) {
        if ((ModelUtil.written(scope, "collapse") || ModelUtil.written(scope, "collapseK"))) {
          throw Unsupported.of(PgvectorStatements.NO_ELEMENT_SCORES);
        }
        PgvectorSql.Cond _element = this.element(scope.getField(), ModelUtil.fieldName(scope.getField()), Collections.<String>unmodifiableList(CollectionLiterals.<String>newArrayList()), scope.getCondition());
        this.collected.add(_element);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public PgvectorFilter where(final FilterBlock block) {
    PgvectorFilter _xblockexpression = null;
    {
      if ((block != null)) {
        PgvectorSql.Cond _condition = this.condition(block.getCondition());
        this.collected.add(_condition);
      }
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  /**
   * A slice condition: tenant, namespace or partitions.
   */
  public PgvectorFilter slice(final String column, final List<Code.Expr> values) {
    PgvectorFilter _xblockexpression = null;
    {
      PgvectorSql.Raw _raw = new PgvectorSql.Raw(column, values);
      this.collected.add(_raw);
      _xblockexpression = this;
    }
    return _xblockexpression;
  }

  public List<PgvectorSql.Cond> parts() {
    return this.collected;
  }

  public boolean isEmpty() {
    return this.collected.isEmpty();
  }

  public PgvectorSql.Cond condition(final Condition node) {
    PgvectorSql.Cond _switchResult = null;
    boolean _matched = false;
    if (node instanceof AndCondition) {
      _matched=true;
      PgvectorSql.Cond _condition = this.condition(((AndCondition)node).getLeft());
      PgvectorSql.Cond _condition_1 = this.condition(((AndCondition)node).getRight());
      _switchResult = new PgvectorSql.And(Collections.<PgvectorSql.Cond>unmodifiableList(CollectionLiterals.<PgvectorSql.Cond>newArrayList(_condition, _condition_1)));
    }
    if (!_matched) {
      if (node instanceof OrCondition) {
        _matched=true;
        PgvectorSql.Cond _condition = this.condition(((OrCondition)node).getLeft());
        PgvectorSql.Cond _condition_1 = this.condition(((OrCondition)node).getRight());
        _switchResult = new PgvectorSql.Or(Collections.<PgvectorSql.Cond>unmodifiableList(CollectionLiterals.<PgvectorSql.Cond>newArrayList(_condition, _condition_1)));
      }
    }
    if (!_matched) {
      if (node instanceof NotCondition) {
        _matched=true;
        PgvectorSql.Cond _condition = this.condition(((NotCondition)node).getOperand());
        _switchResult = new PgvectorSql.Not(_condition);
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
        throw Unsupported.of("geo predicates; not generated for pgvector by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to earthdistance in contrib");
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
  private PgvectorSql.Cond element(final FieldPath path) {
    PgvectorSql.Cond _xblockexpression = null;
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

  private PgvectorSql.Cond element(final Field array, final String column, final List<String> below, final Condition condition) {
    PgvectorSql.Element _xblockexpression = null;
    {
      if ((((!(array instanceof PayloadField)) || (!Objects.equals(((PayloadField) array).getType(), EScalarDType.ARRAY))) || (!Collections.<EScalarDType>unmodifiableList(CollectionLiterals.<EScalarDType>newArrayList(EScalarDType.STRUCT, EScalarDType.JSON, EScalarDType.MAP)).contains(((PayloadField) array).getElementType())))) {
        String _fieldName = ModelUtil.fieldName(array);
        String _plus = ("elements of " + _fieldName);
        String _plus_1 = (_plus + ", which is not an array of structs");
        throw Unsupported.of(_plus_1);
      }
      PgvectorSql.Cond _xifexpression = null;
      if ((condition == null)) {
        _xifexpression = null;
      } else {
        _xifexpression = new PgvectorFilter(true).condition(condition);
      }
      _xblockexpression = new PgvectorSql.Element(column, below, _xifexpression);
    }
    return _xblockexpression;
  }

  private PgvectorSql.Cond test(final Predicate p) {
    PgvectorSql.Test _xblockexpression = null;
    {
      final FieldPath path = p.getTarget();
      String _rawPath = path.getRawPath();
      boolean _tripleNotEquals = (_rawPath != null);
      if (_tripleNotEquals) {
        if (this.inElement) {
          throw Unsupported.of("a raw path inside an element condition; name the sub-field of the element");
        }
        return this.raw(p);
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
        _xifexpression_2 = PgvectorFilter.leafType(path);
      }
      final String pathType = _xifexpression_2;
      Literal _text = p.getText();
      boolean _tripleNotEquals_1 = (_text != null);
      if (_tripleNotEquals_1) {
        String _literal = p.getTextOp().getLiteral();
        boolean _equals = Objects.equals(_literal, "fuzzy");
        if (_equals) {
          throw Unsupported.of("the fuzzy text operator; not generated for pgvector by vecDSL 2.0; leave it out, or run the program on a target that generates it; a later release could map it to pg_trgm in contrib");
        }
        String _literal_1 = p.getTextOp().getLiteral();
        Code.Expr _operand = this.operand(p.getText());
        return new PgvectorSql.Test(column, segments, pathType, _literal_1, _operand, null);
      }
      Literal _lower = p.getLower();
      boolean _tripleNotEquals_2 = (_lower != null);
      if (_tripleNotEquals_2) {
        Code.Expr _operand_1 = this.operand(p.getLower());
        Code.Expr _operand_2 = this.operand(p.getUpper());
        return new PgvectorSql.Test(column, segments, pathType, "between", _operand_1, _operand_2);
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
        return new PgvectorSql.Test(column, segments, pathType, _plus_2, _num, null);
      }
      Literal _value = p.getValue();
      boolean _tripleEquals = (_value == null);
      if (_tripleEquals) {
        String _literal_4 = p.getUnaryOp().getLiteral();
        return new PgvectorSql.Test(column, segments, pathType, _literal_4, null, null);
      }
      Literal _value_1 = p.getValue();
      if ((_value_1 instanceof NullLit)) {
        throw Unsupported.of("comparisons with null; write is_null or is_not_null");
      }
      String _literal_5 = p.getOp().getLiteral();
      Code.Expr _operand_3 = this.operand(p.getValue());
      _xblockexpression = new PgvectorSql.Test(column, segments, pathType, _literal_5, _operand_3, null);
    }
    return _xblockexpression;
  }

  /**
   * A test on a raw path, typed by the kind of the value it is written with.
   */
  private PgvectorSql.Cond raw(final Predicate p) {
    PgvectorSql.Test _xblockexpression = null;
    {
      final List<String> segments = IterableExtensions.<String>toList(((Iterable<String>)Conversions.doWrapArray(p.getTarget().getRawPath().split("\\."))));
      Literal _text = p.getText();
      boolean _tripleNotEquals = (_text != null);
      if (_tripleNotEquals) {
        String _rawType = PgvectorFilter.rawType(p.getText());
        String _literal = p.getTextOp().getLiteral();
        Code.Expr _operand = this.operand(p.getText());
        return new PgvectorSql.Test(PgvectorSql.UNDECLARED, segments, _rawType, _literal, _operand, null);
      }
      Literal _lower = p.getLower();
      boolean _tripleNotEquals_1 = (_lower != null);
      if (_tripleNotEquals_1) {
        String _rawType_1 = PgvectorFilter.rawType(p.getLower());
        String _rawType_2 = PgvectorFilter.rawType(p.getUpper());
        boolean _notEquals = (!Objects.equals(_rawType_1, _rawType_2));
        if (_notEquals) {
          String _rawPath = p.getTarget().getRawPath();
          String _plus = ("between on the path " + _rawPath);
          String _plus_1 = (_plus + " with bounds of two kinds");
          throw Unsupported.of(_plus_1);
        }
        String _rawType_3 = PgvectorFilter.rawType(p.getLower());
        Code.Expr _operand_1 = this.operand(p.getLower());
        Code.Expr _operand_2 = this.operand(p.getUpper());
        return new PgvectorSql.Test(PgvectorSql.UNDECLARED, segments, _rawType_3, "between", _operand_1, _operand_2);
      }
      boolean _written = ModelUtil.written(p, "lengthOp");
      if (_written) {
        String _rawPath_1 = p.getTarget().getRawPath();
        String _plus_2 = ("length on the path " + _rawPath_1);
        String _plus_3 = (_plus_2 + "; the field has no declared type to read it by. Declare the field");
        throw Unsupported.of(_plus_3);
      }
      Literal _value = p.getValue();
      boolean _tripleEquals = (_value == null);
      if (_tripleEquals) {
        String _literal_1 = p.getUnaryOp().getLiteral();
        return new PgvectorSql.Test(PgvectorSql.UNDECLARED, segments, (PgvectorSql.RAW + "text"), _literal_1, null, null);
      }
      Literal _value_1 = p.getValue();
      if ((_value_1 instanceof NullLit)) {
        throw Unsupported.of("comparisons with null; write is_null or is_not_null");
      }
      String _rawType_4 = PgvectorFilter.rawType(p.getValue());
      String _literal_2 = p.getOp().getLiteral();
      Code.Expr _operand_3 = this.operand(p.getValue());
      _xblockexpression = new PgvectorSql.Test(PgvectorSql.UNDECLARED, segments, _rawType_4, _literal_2, _operand_3, null);
    }
    return _xblockexpression;
  }

  /**
   * The type a value of a raw path is read by: that of the literal, of the parameter, or of the items of a list.
   */
  private static String rawType(final Literal literal) {
    String _switchResult = null;
    boolean _matched = false;
    if (literal instanceof NumberLit) {
      _matched=true;
      _switchResult = "numeric";
    }
    if (!_matched) {
      if (literal instanceof BoolLit) {
        _matched=true;
        _switchResult = "boolean";
      }
    }
    if (!_matched) {
      if (literal instanceof StringLit) {
        _matched=true;
        _switchResult = "text";
      }
    }
    if (!_matched) {
      if (literal instanceof ListLit) {
        _matched=true;
        String _xblockexpression = null;
        {
          final Function1<Literal, String> _function = (Literal it) -> {
            return PgvectorFilter.rawType(it);
          };
          final Set<String> kinds = IterableExtensions.<String>toSet(ListExtensions.<Literal, String>map(((ListLit)literal).getItems(), _function));
          int _size = kinds.size();
          boolean _greaterThan = (_size > 1);
          if (_greaterThan) {
            throw Unsupported.of("a list with values of several kinds on a raw path; write one list per kind");
          }
          String _xifexpression = null;
          boolean _isEmpty = kinds.isEmpty();
          if (_isEmpty) {
            _xifexpression = "text";
          } else {
            _xifexpression = IterableExtensions.<String>head(kinds).substring(PgvectorSql.RAW.length());
          }
          _xblockexpression = _xifexpression;
        }
        _switchResult = _xblockexpression;
      }
    }
    if (!_matched) {
      if (literal instanceof ParamRef) {
        _matched=true;
        String _switchResult_1 = null;
        EParamType _type = ((ParamRef)literal).getParam().getType();
        if (_type != null) {
          switch (_type) {
            case INT:
            case FLOAT:
              _switchResult_1 = "numeric";
              break;
            case BOOL:
              _switchResult_1 = "boolean";
              break;
            case TEXT:
            case STRING_LIST:
              _switchResult_1 = "text";
              break;
            default:
              String _literal = ((ParamRef)literal).getParam().getType().getLiteral();
              String _plus = ("a " + _literal);
              String _plus_1 = (_plus + " parameter on a raw path");
              throw Unsupported.of(_plus_1);
          }
        } else {
          String _literal = ((ParamRef)literal).getParam().getType().getLiteral();
          String _plus = ("a " + _literal);
          String _plus_1 = (_plus + " parameter on a raw path");
          throw Unsupported.of(_plus_1);
        }
        _switchResult = _switchResult_1;
      }
    }
    if (!_matched) {
      throw Unsupported.of("a value of this kind on a raw path");
    }
    return (PgvectorSql.RAW + _switchResult);
  }

  /**
   * The SQL type of a sub-field read from jsonb: its declared scalar type.
   */
  public static String leafType(final FieldPath path) {
    String _xblockexpression = null;
    {
      final Field leaf = ModelUtil.leaf(path);
      if ((!(leaf instanceof PayloadField))) {
        throw Unsupported.of("a vector field below a nested field");
      }
      final String type = PgvectorFilter.PATH_TYPES.get(((PayloadField) leaf).getType());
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
