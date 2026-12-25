from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta, tzinfo
from decimal import Decimal
from itertools import pairwise

from . import ukrainian as UK
from . import units as U
from .classification import (
    ADD_OPS,
    AGGREGATES,
    CONSTANTS,
    CONVERT_WORDS,
    DATE_RANGE_SEPARATORS,
    DIV_OPS,
    LIST_SEPARATORS,
    MATH_OPERATORS,
    MUL_OPS,
    ROUNDERS,
    SOFT,
    SYMBOL_OPERATORS,
    WEEKDAYS,
    WORD_SCALES,
    Context,
    Item,
    ParseError,
    QuestionOperandError,
)
from .classification import FUNCTIONS as FUNCTIONS
from .classification import KEYWORDS as KEYWORDS
from .classification import VALUE_KEYWORDS as VALUE_KEYWORDS
from .classification import VALUE_KINDS as VALUE_KINDS
from .classification import Config as Config
from .classification import classify as classify
from .classification import var_key as var_key
from .currency import KNOWN_CODES, RateTable
from .lexer import GENERAL_SCALES, SCALES, Tok, tokenize
from .months import MONTHS
from .operations import _apply_fn, _apply_format, _custom_rate, _rebase_rate, _round, aggregate
from .values import (
    ONE,
    CalcError,
    DateVal,
    Q,
    Value,
    add,
    convert,
    date_diff,
    div,
    modulo,
    mul,
    negate,
    power,
    simplify,
)


def _city_zone(item: Item) -> tzinfo | None:
    from zoneinfo import ZoneInfo

    return ZoneInfo(str(item.extra)) if item.extra else None


class Parser:
    def __init__(self, items: list[Item], ctx: Context):
        self.items = items
        self.pos = 0
        self.ctx = ctx
        self.rates = ctx.rates
        self.plain: list[int] = []

    def read_lines(self, lines: list[int]) -> list[Value]:
        return [v for i in lines if (v := self.ctx.line_values[i]) is not None]

    def read_line(self, i: int) -> Value:
        value = self.ctx.line_values[i]
        assert value is not None
        return value

    def read_var(self, key: str) -> Value:
        if key in self.ctx.invalid_variables:
            raise CalcError("{0} has no value", self.ctx.var_names.get(key, key))
        return self.ctx.variables[key]

    def rewind(self, pos: int) -> None:
        self.pos = pos
        self.plain = [i for i in self.plain if i < pos]

    def skip_plain(self) -> None:
        self.plain.append(self.pos)
        self.pos += 1

    def peek(self, offset: int = 0) -> Item | None:
        p = self.pos + offset
        return self.items[p] if p < len(self.items) else None

    def at(self, *keys: str, offset: int = 0) -> bool:
        it = self.peek(offset)
        return it is not None and it.kind in ("kw", "op") and it.key in keys

    def take(self, *keys: str) -> bool:
        if self.at(*keys):
            self.pos += 1
            return True
        return False

    def expect(self, *keys: str) -> None:
        if not self.take(*keys):
            raise ParseError("expected {0}", ", ".join(keys))

    def done(self) -> bool:
        return self.pos >= len(self.items)

    def statement(self) -> Value:
        operand_error = None
        for pattern in PATTERNS:
            self.rewind(0)
            try:
                value = pattern(self)
            except QuestionOperandError as exc:
                if operand_error is None:
                    operand_error = exc
                continue
            except CalcError:
                if self.done():
                    raise
                continue
            except ParseError, ArithmeticError, ValueError:
                continue
            if value is not None and self.done():
                return value
        self.rewind(0)
        try:
            value = self.expr(0, frozenset())
            if not self.done():
                raise ParseError("unexpected text")
            return value
        except ParseError as exc:
            if operand_error is not None:
                raise operand_error from exc
            raise

    def expr(self, min_bp: int, stops: frozenset[str]) -> Value:
        left = self.prefix(stops)
        while True:
            it = self.peek()
            if it is None:
                break
            if it.kind in ("kw", "op") and it.key in stops:
                break
            save = self.pos
            try:
                result = self.infix(left, it, min_bp, stops)
            except ParseError:
                self.rewind(save)
                if it.kind == "kw" and it.key in SOFT:
                    self.skip_plain()
                    continue
                raise
            if result is None:
                self.rewind(save)
                if it.kind == "kw" and it.key in SOFT and min_bp == 0:
                    self.skip_plain()
                    continue
                break
            left = result
        return left

    def infix(self, left: Value, it: Item, min_bp: int, stops: frozenset[str]) -> Value | None:
        key = it.key
        kind = it.kind
        r = self.rates
        if kind in ("kw", "op"):
            if key in ("^", "**") or (key == "to" and self.at("the", offset=1)):
                if min_bp > 30:
                    return None
                self.pos += 1
                if key == "to":
                    self.expect("the")
                    self.expect("power")
                    self.expect("of")
                right = self.expr(30, stops)
                return power(left, right)
            if key in CONVERT_WORDS or key == "cast":
                if min_bp > 5:
                    return None
                self.pos += 1
                return self.conversion(left, key, stops)
            if key in ("for", "at", "@"):
                if min_bp > 8:
                    return None
                self.pos += 1
                right = self.expr(9, stops)
                return self.rate_apply(left, right, key)
            if key in ADD_OPS:
                if min_bp > 10:
                    return None
                self.pos += 1
                right = self.expr(11, stops)
                return add(left, right, r, ADD_OPS[key])
            if key in MUL_OPS or key in DIV_OPS or key in ("multiplied", "divided", "mod", "per"):
                if min_bp > 20:
                    return None
                self.pos += 1
                if key in ("multiplied", "divided"):
                    self.expect("by")
                if key == "per":
                    unit = self.unit_expr()
                    if unit is None:
                        raise ParseError("per what")
                    return div(left, Q(ONE, unit), r)
                if key in DIV_OPS and not isinstance(left, DateVal):
                    unit = self.unit_expr(allow_currency_code=True)
                    if unit is not None and not self._starts_value():
                        return div(left, Q(ONE, unit), r)
                right = self.expr(21, stops)
                if key == "mod":
                    return modulo(left, right, r)
                if key in MUL_OPS or key == "multiplied":
                    return mul(left, self._money_rate(right), r)
                return div(left, right, r)
            if key == "%" and self._percent_is_mod():
                if min_bp > 20:
                    return None
                self.pos += 1
                return modulo(left, self.expr(21, stops), r)
            if key in ("a", "an") and isinstance(left, Q):
                if min_bp > 20:
                    return None
                self.pos += 1
                unit = self.unit_expr()
                if unit is None:
                    raise ParseError("a what")
                return div(left, Q(ONE, unit), r)
            if key == "of":
                if min_bp > 20:
                    return None
                self.pos += 1
                right = self.expr(21, stops)
                return mul(left, right, r)
            if key in ("on", "off"):
                if min_bp > 20 or not (isinstance(left, Q) and left.pct):
                    return None
                self.pos += 1
                right = self.expr(21, stops)
                return add(right, left, r, 1 if key == "on" else -1)
            if key == "(":
                if min_bp > 20:
                    return None
                return mul(left, self.expr(21, stops), r)
            if key in ("squared", "cubed"):
                self.pos += 1
                return power(left, Q(Decimal(2 if key == "squared" else 3)))
            if key == "!" and isinstance(left, Q):
                self.pos += 1
                return _apply_fn("fact", left)
            if key == "ago":
                self.pos += 1
                return add(self.now_val(), left, r, -1)
            if key in ("after", "before") and isinstance(left, Q):
                self.pos += 1
                base = self.expr(6, stops)
                if not isinstance(base, DateVal):
                    raise ParseError("after what")
                return add(base, left, r, 1 if key == "after" else -1)
            if key == "from" and isinstance(left, Q):
                self.pos += 1
                if self.take("now"):
                    return add(self.now_val(), left, r)
                base = self.expr(6, stops)
                if not isinstance(base, DateVal):
                    raise ParseError("from what")
                return add(base, left, r)
            if key == "through" and isinstance(left, DateVal):
                self.pos += 1
                end = self.expr(6, stops)
                if not isinstance(end, DateVal):
                    raise ParseError("through what")
                return date_diff(left, DateVal(end.dt + timedelta(days=1), end.has_date))
            if key in WORD_SCALES and isinstance(left, Q):
                self.pos += 1
                return replace(left, mag=left.mag * WORD_SCALES[key])
            return None
        if kind == "num" and isinstance(left, Q) and left.units:
            save = self.pos
            try:
                right = self.prefix(stops)
            except ParseError:
                self.rewind(save)
                return None
            if (
                isinstance(right, Q)
                and right.units
                and U.dims_of(right.units) == U.dims_of(left.units)
            ):
                return add(left, right, r)
            self.rewind(save)
            return None
        if kind == "city" and isinstance(left, DateVal):
            self.pos += 1
            return DateVal(left.dt.replace(tzinfo=_city_zone(it)), left.has_date, left.has_time)
        return None

    def _starts_value(self) -> bool:
        it = self.peek()
        return it is not None and it.kind in ("num", "cur", "var", "const", "date", "time")

    def _percent_is_mod(self) -> bool:
        it = self.peek()
        prev = self.items[self.pos - 1] if self.pos else None
        if it is None or prev is None:
            return False
        nxt = self.peek(1)
        spaced = prev.end < it.start
        return spaced and nxt is not None and nxt.kind in ("num", "var", "const")

    def prefix(self, stops: frozenset[str]) -> Value:
        it = self.peek()
        if it is None:
            raise ParseError("expected a value")
        kind, key = it.kind, it.key
        if kind in ("kw", "op") and key in stops:
            raise ParseError("expected a value")
        if kind == "op" and key in ("-", "−", "–"):
            self.pos += 1
            return negate(self.expr(25, stops))
        if kind == "op" and key == "+":
            self.pos += 1
            return self.expr(25, stops)
        if kind == "kw" and key == "minus":
            self.pos += 1
            return negate(self.expr(25, stops))
        if kind == "op" and key == "(":
            self.pos += 1
            value = self.expr(0, frozenset())
            self.expect(")")
            return self.postfix(value)
        if kind == "num":
            return self.postfix(self.number())
        if kind == "cur":
            return self.money()
        if kind == "var":
            self.pos += 1
            return self.postfix(self.read_var(key))
        if kind == "const":
            self.pos += 1
            return self.postfix(Q(CONSTANTS[key]))
        if kind == "lineref":
            self.pos += 1
            return self.postfix(self.line_ref(Decimal(key)))
        if kind == "fn":
            return self.postfix(self.function())
        if kind == "date":
            self.pos += 1
            return self.postfix(self.numeric_date(it.tok))
        if kind == "time":
            self.pos += 1
            h, m, s = it.tok.value
            now = self.ctx.config.now()
            return DateVal(now.replace(hour=h, minute=m, second=s, microsecond=0), False, True)
        if kind == "month":
            return self.postfix(self.month_date())
        if kind == "weekday":
            return self.weekday_date(0)
        if kind == "unit":
            return self.unit_lead(stops)
        if kind == "kw":
            return self.keyword(key, stops)
        if kind == "op" and key == "@":
            raise ParseError("unexpected @")
        raise ParseError("unexpected {0}", it.tok.text)

    def keyword(self, key: str, stops: frozenset[str]) -> Value:
        cfg = self.ctx.config
        if key in ("today", "now", "tomorrow", "yesterday", "time"):
            self.pos += 1
            now = cfg.now().replace(microsecond=0)
            if key == "now":
                return self.postfix(DateVal(now, True, True))
            if key == "time":
                return self.postfix(DateVal(now, False, True))
            day = datetime(now.year, now.month, now.day)
            day += timedelta(days={"today": 0, "tomorrow": 1, "yesterday": -1}[key])
            return self.postfix(DateVal(day))
        if key in ("next", "last", "this") and self.peek(1) and self.peek(1).kind == "weekday":
            self.pos += 1
            return self.weekday_date({"next": 1, "last": -1, "this": 0}[key])
        if key in ("prev", "previous", "ans", "answer"):
            self.pos += 1
            lines = self.ctx.line_values
            prev = next((i for i in reversed(range(len(lines))) if lines[i] is not None), None)
            if prev is None:
                raise ParseError("no previous answer")
            return self.postfix(self.read_line(prev))
        if key == "line" and self.peek(1) and self.peek(1).kind == "num":
            self.pos += 1
            n = self.peek()
            assert n
            self.pos += 1
            return self.postfix(self.line_ref(n.tok.value))
        if key in AGGREGATES or (key == "standard" and self.at("deviation", offset=1)):
            return self.aggregate()
        if key == "remainder":
            self.pos += 1
            self.expect("of")
            a = self.expr(0, stops | {"divided", "by"})
            self.take("divided")
            self.expect("by")
            return modulo(a, self.expr(21, stops), self.rates)
        if key in ("square", "cube") and self.at("root", offset=1):
            self.pos += 2
            self.take("of")
            arg = self.expr(25, stops)
            return _apply_fn("sqrt" if key == "square" else "cbrt", arg)
        if key in ("midpoint", "halfway"):
            self.pos += 1
            self.expect("between")
            a = self.expr(0, stops | {"and"})
            self.expect("and")
            b = self.expr(0, stops)
            if isinstance(a, DateVal) and isinstance(b, DateVal):
                return DateVal(a.dt + (b.dt - a.dt) / 2, a.has_date, a.has_time or b.has_time)
            return div(add(a, b, self.rates), Q(Decimal(2)), self.rates)
        if key in ("a", "an"):
            self.pos += 1
            unit = self.unit_expr()
            if unit is None:
                return self.expr(25, stops)
            return self.postfix(Q(ONE, unit))
        if key in SOFT:
            self.skip_plain()
            return self.prefix(stops)
        raise ParseError("unexpected {0}", key)

    def number(self) -> Q:
        it = self.peek()
        assert it and it.kind == "num"
        self.pos += 1
        tok = it.tok
        value: Decimal = tok.value
        q = Q(value, fmt=tok.fmt, byte_width=tok.byte_width)
        if tok.scale:
            prev = self.items[self.pos - 2] if self.pos >= 2 else None
            nxt = self.peek()
            money = (prev is not None and prev.kind == "cur") or (
                nxt is not None and nxt.kind == "cur"
            )
            if money or tok.scale in GENERAL_SCALES:
                q = Q(value * SCALES[tok.scale])
            else:
                unit = U.lookup(tok.scale)
                if unit is None:
                    raise ParseError("unknown suffix")
                q = Q(value, ((unit, 1),))
        return q

    def _make_date(self, year: int | None, month: int, day: int) -> DateVal:
        if year is None:
            year = self.ctx.config.now().year
        try:
            return DateVal(datetime(year, month, day))
        except ValueError as exc:
            raise CalcError("no such date") from exc

    def month_date(self) -> DateVal:
        it = self.peek()
        assert it
        self.pos += 1
        month = MONTHS[it.key]
        nxt = self.peek()
        if nxt is not None and nxt.kind == "num" and not nxt.tok.scale:
            v = nxt.tok.value
            if isinstance(v, Decimal) and 1000 <= v <= 2999 and v == int(v):
                self.pos += 1
                return self._make_date(int(v), month, 1)
        return self._make_date(None, month, 1)

    def weekday_date(self, direction: int) -> DateVal:
        it = self.peek()
        assert it
        self.pos += 1
        target = WEEKDAYS[it.key]
        now = self.ctx.config.now()
        today = datetime(now.year, now.month, now.day)
        diff = (target - today.weekday()) % 7
        if direction < 0:
            diff = diff - 7 if diff else -7
        elif direction > 0 and diff == 0:
            diff = 7
        return DateVal(today + timedelta(days=diff))

    def numeric_date(self, tok: Tok) -> DateVal:
        return self._make_date(*tok.value)

    def money(self) -> Q:
        it = self.peek()
        assert it
        self.pos += 1
        code = it.key
        nxt = self.peek()
        if nxt is not None and nxt.kind == "op" and nxt.key == "-":
            self.pos += 1
            inner = negate(self.number_only())
        else:
            inner = self.number_only()
        q = Q(inner.mag, ((U.CUR + code, 1),))
        return self.postfix(q)

    def number_only(self) -> Q:
        it = self.peek()
        if it is None:
            raise ParseError("expected a number")
        if it.kind == "num":
            q = self.number()
            if not isinstance(q, Q) or q.units:
                raise ParseError("expected a number")
            nxt = self.peek()
            if nxt is not None and nxt.kind == "kw" and nxt.key in WORD_SCALES:
                self.pos += 1
                q = replace(q, mag=q.mag * WORD_SCALES[nxt.key])
            return q
        if it.kind == "var":
            self.pos += 1
            v = self.read_var(it.key)
            if isinstance(v, Q) and v.unitless and not v.pct:
                return v
        if it.kind == "op" and it.key == "(":
            self.pos += 1
            v = self.expr(0, frozenset())
            self.expect(")")
            if isinstance(v, Q) and v.unitless:
                return v
        raise ParseError("expected a number")

    def postfix(self, value: Value) -> Value:
        if isinstance(value, DateVal):
            return self._date_time(value)
        while isinstance(value, Q):
            it = self.peek()
            if it is None:
                break
            if it.kind == "op" and it.key == "%" and not value.pct and not self._percent_is_mod():
                self.pos += 1
                value = Q(value.mag / 100, pct=True)
                continue
            if it.kind == "kw" and it.key == "percent" and not value.pct:
                self.pos += 1
                value = Q(value.mag / 100, pct=True)
                continue
            if it.kind == "kw" and it.key in WORD_SCALES and value.unitless:
                self.pos += 1
                value = replace(value, mag=value.mag * WORD_SCALES[it.key])
                continue
            if value.unitless and not value.pct and it.kind in ("unit", "cur", "kw"):
                unit = self.unit_expr(allow_currency_code=True, attach=True)
                if unit is not None:
                    value = Q(value.mag, unit, fmt=None)
                    continue
            break
        return value

    def _money_rate(self, value: Value) -> Value:
        if not (isinstance(value, Q) and value.units and U.currency_code(value.units)):
            return value
        save = self.pos
        it = self.peek()
        if it is not None and ((it.kind == "op" and it.key in DIV_OPS) or self.at("per")):
            self.pos += 1
            unit = self.unit_expr()
            if unit is not None and not self._starts_value():
                return div(value, Q(ONE, unit), self.rates)
        self.rewind(save)
        return value

    def _date_time(self, value: DateVal) -> DateVal:
        if not value.has_date or value.has_time:
            return value
        offset = 1 if self.at("at", "@", ",") else 0
        it = self.peek(offset)
        if it is None or it.kind != "time":
            return value
        self.pos += offset + 1
        h, m, s = it.tok.value
        return DateVal(value.dt.replace(hour=h, minute=m, second=s), True, True)

    def unit_expr(self, allow_currency_code: bool = False, attach: bool = False) -> U.Units | None:
        save = self.pos
        units: list[tuple[str, int]] = []
        first = self._unit_atom(allow_currency_code or attach)
        if first is None:
            self.rewind(save)
            return None
        units.extend(first)
        while True:
            it = self.peek()
            if it is None:
                break
            if (it.kind, it.key) in (("op", "/"), ("kw", "per")):
                save2 = self.pos
                self.pos += 1
                atom = self._unit_atom(True)
                if atom is None:
                    self.rewind(save2)
                    break
                units.extend((a, -p) for a, p in atom)
                continue
            if it.kind == "op" and it.key in ("^", "**"):
                nxt = self.peek(1)
                v = nxt.tok.value if nxt is not None and nxt.kind == "num" else None
                if isinstance(v, Decimal) and v == v.to_integral_value() and abs(v) <= 12:
                    self.pos += 2
                    a, p = units[-1]
                    units[-1] = (a, p * int(nxt.tok.value))
                    continue
            break
        return U.normalize(tuple(units))

    def _unit_atom(self, allow_currency: bool) -> list[tuple[str, int]] | None:
        it = self.peek()
        if it is None:
            return None
        power_ = 1
        if it.kind == "kw" and it.key in ("sq", "square", "cubic", "cube"):
            nxt = self.peek(1)
            if nxt is None or nxt.kind != "unit":
                return None
            power_ = 2 if it.key in ("sq", "square") else 3
            self.pos += 1
            it = nxt
        if it.kind == "unit":
            self.pos += 1
            name, p = U.split_power(it.key)
            return U.expand(name, p * power_)
        if it.kind == "cur" and allow_currency and it.tok.kind == "WORD":
            self.pos += 1
            return [(U.CUR + it.key, 1)]
        if it.kind == "cur" and allow_currency and it.tok.kind == "CUR":
            nxt = self.peek(1)
            if nxt is None or nxt.kind != "num":
                self.pos += 1
                return [(U.CUR + it.key, 1)]
        if it.kind == "noise" and allow_currency:
            code = it.tok.text.upper()
            if len(code) == 3 and (code in KNOWN_CODES or self.rates.has(code)):
                self.pos += 1
                return [(U.CUR + code, 1)]
        return None

    def unit_lead(self, stops: frozenset[str]) -> Value:
        unit = self.unit_expr()
        if unit is None:
            raise ParseError("unit")
        if self.take("since"):
            when = self.expr(6, stops)
            return self._diff_in(when, self.now_or_today(when), unit)
        if self.take("until", "till"):
            when = self.expr(6, stops)
            return self._diff_in(self.now_or_today(when), when, unit)
        if self.take("between"):
            a = self.expr(0, stops | {"and"})
            self.expect("and")
            b = self.expr(0, stops)
            return self._diff_in(a, b, unit)
        if self.take("in"):
            value = self.expr(6, stops)
            return self._convert_to(value, unit)
        if self.peek() is not None and self.peek().kind == "unit":
            other = self.unit_expr()
            assert other is not None
            return convert(Q(ONE, unit), other, self.rates)
        raise ParseError("a unit on its own")

    def now_or_today(self, other: Value) -> DateVal:
        now = self.ctx.config.now().replace(microsecond=0)
        if isinstance(other, DateVal) and not other.has_time:
            return DateVal(datetime(now.year, now.month, now.day))
        return DateVal(now, True, True)

    def now_val(self) -> DateVal:
        return DateVal(self.ctx.config.now().replace(microsecond=0), True, False)

    def _diff_in(self, a: Value, b: Value, unit: U.Units) -> Q:
        if not isinstance(a, DateVal) or not isinstance(b, DateVal):
            raise ParseError("expected dates")
        return self._convert_to(date_diff(a, b), unit)

    def _convert_to(self, value: Value, unit: U.Units) -> Value:
        if isinstance(value, DateVal):
            raise CalcError("can't convert a date to a unit")
        return convert(replace(value, parts=None, fmt=None), unit, self.rates)

    def line_ref(self, n: Decimal) -> Value:
        lines = self.ctx.line_values
        if n != n.to_integral_value() or not 1 <= n <= len(lines) or lines[int(n) - 1] is None:
            raise CalcError("no such line")
        return self.read_line(int(n) - 1)

    def function(self) -> Value:
        it = self.peek()
        assert it
        self.pos += 1
        name = it.key
        args: list[Value]
        if self.take("("):
            stops = frozenset({";"})
            args = [self.expr(0, stops)]
            while self.take(";"):
                args.append(self.expr(0, stops))
            self.expect(")")
        else:
            self.take("of")
            args = [self.expr(25, frozenset())]
        if name in ROUNDERS:
            return _round(name, args)
        if len(args) != 1:
            raise ParseError("one argument expected")
        return _apply_fn(name, args[0])

    def aggregate(self) -> Value:
        it = self.peek()
        assert it
        self.pos += 1
        key = it.key
        if key == "standard":
            self.expect("deviation")
            key = "stdev"
        kind = AGGREGATES[key]
        values: list[Value]
        if self.take("of"):
            nxt = self.peek()
            if nxt is not None and nxt.kind == "tag":
                self.pos += 1
                values = self.read_lines(self.ctx.tags.get(nxt.key, []))
            else:
                values = [self.expr(0, frozenset(LIST_SEPARATORS))]
                while self.take(*LIST_SEPARATORS):
                    values.append(self.expr(0, frozenset(LIST_SEPARATORS)))
                return aggregate(kind, values, self.rates, lines=False)
        else:
            values = self.read_lines(self.ctx.block)
        return aggregate(kind, values, self.rates)

    def rate_apply(self, left: Value, right: Value, key: str) -> Value:
        if not isinstance(left, Q) or not isinstance(right, Q):
            raise ParseError("rates need quantities")
        if not any(p < 0 for _, p in left.units + right.units):
            raise ParseError("not a rate")
        product = mul(left, right, self.rates)
        if key != "for" and any(p < 0 for _, p in right.units):
            numerator = tuple((a, p) for a, p in right.units if p > 0)
            if numerator and U.dims_of(numerator) == U.dims_of(left.units):
                return div(left, right, self.rates)
        if any(p < 0 for _, p in product.units) and key == "for":
            raise ParseError("rate doesn't cancel")
        return product

    def conversion(self, left: Value, word: str, stops: frozenset[str]) -> Value:
        r = self.rates
        if word == "cast":
            unit = self.unit_expr(allow_currency_code=True)
            if unit is None or not isinstance(left, Q):
                raise ParseError("cast to what")
            return Q(left.mag, unit)
        if self.take("char"):
            if not isinstance(left, Q) or left.unicode_code_point() is None:
                raise CalcError(
                    "character format needs one Unicode code point. Use 'as text' for UTF-8 bytes."
                )
            return replace(left, fmt="char")
        if self.take("text"):
            if not isinstance(left, Q) or left.utf8_text() is None:
                raise CalcError("text format needs valid UTF-8 bytes")
            return replace(left, fmt="text")
        if isinstance(left, Q):
            fmt_target = self._format_target()
            if fmt_target is not None:
                return _apply_format(left, fmt_target)
        it = self.peek()
        if it is None:
            raise ParseError("convert to what")
        if it.kind == "city":
            if not isinstance(left, DateVal):
                raise ParseError("only times move between time zones")
            self.pos += 1
            zone = _city_zone(it)
            dt = left.dt if left.dt.tzinfo else left.dt.astimezone()
            moved = dt.astimezone(zone) if zone else dt.astimezone().replace(tzinfo=None)
            return DateVal(moved, left.has_date, True)
        if (it.kind, it.key) in (("op", "/"), ("kw", "per")):
            self.pos += 1
            unit = self.unit_expr(allow_currency_code=True)
            if unit is None or not isinstance(left, Q):
                raise ParseError("per what")
            return _rebase_rate(left, unit, r)
        unit = self.unit_expr(allow_currency_code=True)
        if unit is not None:
            if isinstance(left, DateVal):
                raise CalcError("can't convert a date to a unit")
            if self.at("at", "@"):
                self.pos += 1
                rate = self.expr(9, stops)
                return _custom_rate(left, unit, rate)
            if not left.units and not left.pct:
                return Q(left.mag, unit)
            return self._convert_to(left, unit)
        if word == "to" and isinstance(left, DateVal):
            end = self.expr(6, stops)
            if isinstance(end, DateVal):
                return date_diff(left, end)
        raise ParseError("convert to what")

    def _format_target(self) -> str | None:
        it = self.peek()
        if it is None:
            return None
        key = it.key
        if it.kind == "op" and key == "%":
            self.pos += 1
            return "pct"
        if it.kind != "kw":
            return None
        if key in ("a", "an") and self.at("%", offset=1):
            self.pos += 2
            return "pct"
        mapping = {
            "percent": "pct",
            "percentage": "pct",
            "fraction": "fraction",
            "multiplier": "x",
            "x": "x",
            "sci": "sci",
            "scientific": "sci",
            "hex": "hex",
            "hexadecimal": "hex",
            "binary": "bin",
            "bin": "bin",
            "octal": "oct",
            "oct": "oct",
            "decimal": "dec",
            "dec": "dec",
        }
        if key in mapping:
            self.pos += 1
            return mapping[key]
        return None


type _QuestionOperand = Value | CalcError


def _hole(p: Parser, *stop: str) -> _QuestionOperand:
    try:
        return p.expr(0, frozenset(stop))
    except CalcError as exc:
        if p.done() or p.at(*stop):
            return exc
        raise QuestionOperandError(exc.diagnostic.template, *exc.diagnostic.args) from exc


def _q(v: _QuestionOperand) -> Q:
    if isinstance(v, CalcError):
        raise v
    if not isinstance(v, Q):
        raise ParseError("number expected")
    return v


def _pct_of(v: _QuestionOperand) -> Decimal:
    q = _q(v)
    if q.pct or q.unitless:
        return q.mag
    raise ParseError("percent expected")


def _ratio(a: _QuestionOperand, b: _QuestionOperand, rates: RateTable) -> Decimal:
    qa, qb = _q(a), _q(b)
    if qa.units and qb.units and qa.units != qb.units:
        qa = convert(qa, qb.units, rates)
    if qb.mag == 0:
        raise CalcError("division by zero")
    return qa.mag / qb.mag


def _pat_change(p: Parser) -> Value | None:
    a = _hole(p, "to")
    p.expect("to")
    b = _hole(p, "is", "as")
    if p.take("is"):
        p.expect("what")
    else:
        p.expect("as")
    percent = p.take("%", "percent")
    if not (percent or p.take("x", "multiplier")) or not p.done():
        return None
    r = _ratio(b, a, p.rates)
    return Q(r - 1, pct=True) if percent else Q(r, fmt="x")


def _take_relation(p: Parser) -> str | None:
    word = p.peek()
    if word is None or word.key not in ("of", "on", "off"):
        return None
    p.pos += 1
    return word.key


def _relative_amount(p: Parser, value: _QuestionOperand) -> Decimal | None:
    relation = _take_relation(p)
    if relation is None:
        return None
    ratio = _ratio(value, _hole(p), p.rates)
    return {"of": ratio, "on": ratio - 1, "off": 1 - ratio}[relation]


def _pat_what_pct(p: Parser) -> Value | None:
    value = _hole(p, "is")
    p.expect("is")
    p.expect("what")
    p.expect("%", "percent")
    if p.done():
        return Q(_q(value).mag, pct=True)
    amount = _relative_amount(p, value)
    return Q(amount, pct=True) if amount is not None else None


def _pat_as_pct_of(p: Parser) -> Value | None:
    value = _hole(p, "as")
    p.expect("as")
    p.take("a")
    percent = p.take("%", "percent")
    if not percent and not p.take("x", "multiplier"):
        return None
    amount = _relative_amount(p, value)
    if amount is None:
        return None
    return Q(amount, pct=True) if percent else Q(amount, fmt="x")


def _pat_of_what(p: Parser) -> Value | None:
    a = _hole(p, "is")
    p.expect("is")
    pct = _hole(p, "of", "on", "off")
    relation = _take_relation(p)
    if relation is None:
        return None
    p.expect("what")
    f = _pct_of(pct)
    qa = _q(a)
    base = {"of": f, "on": 1 + f, "off": 1 - f}[relation]
    if base == 0:
        raise CalcError("division by zero")
    return Q(qa.mag / base, qa.units)


def _pat_one_in(p: Parser) -> Value | None:
    a = _hole(p, "is")
    p.expect("is")
    one = p.peek()
    if one is None or one.kind != "num" or one.tok.value != 1:
        return None
    p.pos += 1
    p.expect("in")
    p.expect("what")
    f = _pct_of(a)
    if f == 0:
        raise CalcError("division by zero")
    return Q(f, fmt="one_in")


def _pat_in_what_pct(p: Parser) -> Value | None:
    a = _hole(p, "in")
    p.expect("in")
    b = _hole(p, "is")
    p.expect("is")
    p.expect("what")
    p.expect("%", "percent")
    return Q(_ratio(a, b, p.rates), pct=True)


def _pat_proportion(p: Parser) -> Value | None:
    p.take("if")
    x1 = _hole(p, "is")
    p.expect("is")
    y1 = _hole(p, ",", "what")
    p.take(",")
    p.expect("what")
    p.expect("is")
    y2 = _hole(p)
    if not p.done():
        return None
    qx, qy1, qy2 = _q(x1), _q(y1), _q(y2)
    if qy1.pct or qy2.pct:
        if qy1.mag == 0:
            raise CalcError("division by zero")
        r = qy2.mag / qy1.mag
    else:
        r = _ratio(qy2, qy1, p.rates)
    return Q(qx.mag * r, qx.units, pct=qx.pct)


def _pat_what_per(p: Parser) -> Value | None:
    a = _hole(p, "is")
    p.expect("is")
    p.expect("what")
    p.expect("per", "a")
    unit = p.unit_expr()
    if unit is None:
        return None
    return _rebase_rate(_q(a), unit, p.rates)


PATTERNS: list[Callable[[Parser], Value | None]] = [
    _pat_change,
    _pat_what_pct,
    _pat_as_pct_of,
    _pat_of_what,
    _pat_one_in,
    _pat_in_what_pct,
    _pat_proportion,
    _pat_what_per,
]


def _expression_ranges(items: list[Item], keys: list[str]) -> Iterator[tuple[int, int]]:
    length = len(items)
    yield 0, length
    incomplete_group = (
        keys.count("(") != keys.count(")")
        or ("(" in keys and keys[-1] in SYMBOL_OPERATORS)
        or any(left in SYMBOL_OPERATORS and right == ")" for left, right in pairwise(keys))
    )
    has_separator = any(it.kind == "op" and it.key in {",", ";"} for it in items)
    if incomplete_group or has_separator:
        return
    operators = [
        i for i, it in enumerate(items) if it.kind in ("kw", "op") and it.key in MATH_OPERATORS
    ]
    last_start = max(0, operators[0] - 1) if operators else length - 1
    first_end = min(length, operators[-1] + 2) if operators else 1
    for start in range(1, last_start + 1):
        yield start, length
    for end in range(length - 1, first_end - 1, -1):
        yield 0, end


def _has_date_range_separator(keys: list[str], left: int, right: int) -> bool:
    connectors = keys[left + 1 : right]
    return not DATE_RANGE_SEPARATORS.isdisjoint(connectors) or (
        "and" in connectors and "between" in keys[:left]
    )


def unsupported_date_in_range(tokens: list[Tok]) -> bool:
    dates = [i for i, token in enumerate(tokens) if token.kind in ("DATE", "INVALID_DATE")]
    keys = []
    for token in tokens:
        word = token.text.lower()
        keys.append("to" if word == "до" else UK.WORDS.get(word, word))
    return any(
        (tokens[left].kind == "INVALID_DATE" or tokens[right].kind == "INVALID_DATE")
        and _has_date_range_separator(keys, left, right)
        for left, right in pairwise(dates)
    )


def evaluate_tokens(
    items: list[Item],
    ctx: Context,
    plain: set[int] | None = None,
    skipped: set[int] | None = None,
) -> Value:
    if unknown := next((it for it in items if it.kind == "unknown"), None):
        raise CalcError("{0} is not defined", unknown.key)
    soft = [it for it in items if it.kind == "kw" and it.key in SOFT]
    items = [
        it
        for i, it in enumerate(items)
        if it.kind != "noise" and (it.kind != "tag" or (i and items[i - 1].key == "of"))
    ]
    if not items:
        raise ParseError("empty")
    keys = [it.key for it in items]
    dates = [i for i, it in enumerate(items) if it.kind == "date"]
    first_error = None
    for n, (start, end) in enumerate(_expression_ranges(items, keys)):
        if len(dates) > 1 and (start > dates[0] or end <= dates[-1]):
            continue
        cand = items if n == 0 else items[start:end]
        try:
            parser = Parser(cand, ctx)
            value = parser.statement()
        except CalcError:
            if n == 0:
                raise
        except ParseError as exc:
            if n == 0:
                first_error = exc
        except ArithmeticError, ValueError, KeyError:
            pass
        else:
            if plain is not None:
                used = {id(it) for i, it in enumerate(cand) if i not in parser.plain}
                plain.update(id(it) for it in soft if id(it) not in used)
            if skipped is not None:
                kept = {id(it) for it in cand}
                skipped.update(id(it) for it in items if id(it) not in kept)
            return value
    if len(dates) == 2:
        start, end = dates
        if not _has_date_range_separator(keys, start, end):
            raise ParseError("Use ‘to’ between the dates to calculate a date range.")
    raise first_error or ParseError("could not calculate this line")


def simplify_value(v: Value, rates: RateTable) -> Value:
    if isinstance(v, Q) and v.units:
        return simplify(v, rates)
    return v


def today(ctx: Context) -> date:
    return ctx.config.now().date()


def tokenize_line(text: str, ctx: Context) -> list[Tok]:
    return tokenize(text, ctx.config.number_style)
