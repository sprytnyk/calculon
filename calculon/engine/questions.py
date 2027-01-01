from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING

from .context import ParseError, QuestionOperandError
from .currency import RateTable
from .operations import _rebase_rate
from .values import CalcError, Q, Value, convert

if TYPE_CHECKING:
    from .interpreter import Parser


type _QuestionOperand = Value | CalcError


def _operand(parser: Parser, *stop: str) -> _QuestionOperand:
    try:
        return parser.expr(0, frozenset(stop))
    except CalcError as exc:
        if parser.done() or parser.at(*stop):
            return exc
        raise QuestionOperandError(exc.diagnostic.template, *exc.diagnostic.args) from exc


def _quantity(value: _QuestionOperand) -> Q:
    if isinstance(value, CalcError):
        raise value
    if not isinstance(value, Q):
        raise ParseError("number expected")
    return value


def _fraction(value: _QuestionOperand) -> Decimal:
    quantity = _quantity(value)
    if quantity.pct or quantity.unitless:
        return quantity.mag
    raise ParseError("percent expected")


def _ratio(left: _QuestionOperand, right: _QuestionOperand, rates: RateTable) -> Decimal:
    numerator = _quantity(left)
    denominator = _quantity(right)
    if numerator.units and denominator.units and numerator.units != denominator.units:
        numerator = convert(numerator, denominator.units, rates)
    if denominator.mag == 0:
        raise CalcError("division by zero")
    return numerator.mag / denominator.mag


def _change(parser: Parser) -> Value | None:
    before = _operand(parser, "to")
    parser.expect("to")
    after = _operand(parser, "is", "as")
    if parser.take("is"):
        parser.expect("what")
    else:
        parser.expect("as")
    percent = parser.take("%", "percent")
    if not percent and not parser.take("x", "multiplier"):
        return None
    if not parser.done():
        return None
    ratio = _ratio(after, before, parser.rates)
    return Q(ratio - 1, pct=True) if percent else Q(ratio, fmt="x")


def _take_relation(parser: Parser) -> str | None:
    word = parser.peek()
    if word is None or word.key not in ("of", "on", "off"):
        return None
    parser.pos += 1
    return word.key


def _relative_amount(parser: Parser, value: _QuestionOperand) -> Decimal | None:
    relation = _take_relation(parser)
    if relation is None:
        return None
    ratio = _ratio(value, _operand(parser), parser.rates)
    return {"of": ratio, "on": ratio - 1, "off": 1 - ratio}[relation]


def _what_pct(parser: Parser) -> Value | None:
    value = _operand(parser, "is")
    parser.expect("is")
    parser.expect("what")
    parser.expect("%", "percent")
    if parser.done():
        return Q(_quantity(value).mag, pct=True)
    amount = _relative_amount(parser, value)
    return Q(amount, pct=True) if amount is not None else None


def _as_pct_of(parser: Parser) -> Value | None:
    value = _operand(parser, "as")
    parser.expect("as")
    parser.take("a")
    percent = parser.take("%", "percent")
    if not percent and not parser.take("x", "multiplier"):
        return None
    amount = _relative_amount(parser, value)
    if amount is None:
        return None
    return Q(amount, pct=True) if percent else Q(amount, fmt="x")


def _of_what(parser: Parser) -> Value | None:
    value = _operand(parser, "is")
    parser.expect("is")
    percentage = _operand(parser, "of", "on", "off")
    relation = _take_relation(parser)
    if relation is None:
        return None
    parser.expect("what")
    fraction = _fraction(percentage)
    quantity = _quantity(value)
    base = {"of": fraction, "on": 1 + fraction, "off": 1 - fraction}[relation]
    if base == 0:
        raise CalcError("division by zero")
    return Q(quantity.mag / base, quantity.units)


def _one_in(parser: Parser) -> Value | None:
    value = _operand(parser, "is")
    parser.expect("is")
    one = parser.peek()
    if one is None or one.kind != "num" or one.tok.value != 1:
        return None
    parser.pos += 1
    parser.expect("in")
    parser.expect("what")
    fraction = _fraction(value)
    if fraction == 0:
        raise CalcError("division by zero")
    return Q(fraction, fmt="one_in")


def _in_what_pct(parser: Parser) -> Value | None:
    part = _operand(parser, "in")
    parser.expect("in")
    whole = _operand(parser, "is")
    parser.expect("is")
    parser.expect("what")
    parser.expect("%", "percent")
    return Q(_ratio(part, whole, parser.rates), pct=True)


def _proportion(parser: Parser) -> Value | None:
    parser.take("if")
    value = _operand(parser, "is")
    parser.expect("is")
    original = _operand(parser, ",", "what")
    parser.take(",")
    parser.expect("what")
    parser.expect("is")
    target = _operand(parser)
    if not parser.done():
        return None
    quantity = _quantity(value)
    source = _quantity(original)
    destination = _quantity(target)
    if source.pct or destination.pct:
        if source.mag == 0:
            raise CalcError("division by zero")
        ratio = destination.mag / source.mag
    else:
        ratio = _ratio(destination, source, parser.rates)
    return Q(quantity.mag * ratio, quantity.units, pct=quantity.pct)


def _what_per(parser: Parser) -> Value | None:
    value = _operand(parser, "is")
    parser.expect("is")
    parser.expect("what")
    parser.expect("per", "a")
    unit = parser.unit_expr()
    if unit is None:
        return None
    return _rebase_rate(_quantity(value), unit, parser.rates)


PATTERNS: list[Callable[[Parser], Value | None]] = [
    _change,
    _what_pct,
    _as_pct_of,
    _of_what,
    _one_in,
    _in_what_pct,
    _proportion,
    _what_per,
]
