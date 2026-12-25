import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import cache
from itertools import chain, groupby, pairwise

from . import ukrainian as UK
from . import units as U
from .currency import KNOWN_CODES, RateTable
from .currency import NAMES as CURRENCY_NAMES
from .diagnostics import DiagnosticError
from .lexer import Tok
from .months import MONTHS
from .values import (
    Value,
)

KEYWORDS = {
    "of",
    "on",
    "off",
    "in",
    "into",
    "to",
    "as",
    "cast",
    "per",
    "a",
    "an",
    "at",
    "for",
    "is",
    "what",
    "plus",
    "minus",
    "times",
    "multiplied",
    "divided",
    "by",
    "mod",
    "remainder",
    "x",
    "the",
    "and",
    "power",
    "percent",
    "percentage",
    "fraction",
    "multiplier",
    "sci",
    "scientific",
    "hex",
    "hexadecimal",
    "binary",
    "bin",
    "octal",
    "oct",
    "decimal",
    "dec",
    "today",
    "now",
    "time",
    "tomorrow",
    "yesterday",
    "ago",
    "from",
    "after",
    "before",
    "since",
    "until",
    "till",
    "between",
    "through",
    "next",
    "last",
    "this",
    "if",
    "total",
    "sum",
    "subtotal",
    "average",
    "avg",
    "mean",
    "median",
    "count",
    "stdev",
    "standard",
    "deviation",
    "prev",
    "previous",
    "ans",
    "answer",
    "line",
    "squared",
    "cubed",
    "square",
    "cube",
    "root",
    "sq",
    "cubic",
    "midpoint",
    "halfway",
    "with",
    "then",
    "hundred",
    "thousand",
    "thousands",
    "million",
    "millions",
    "billion",
    "billions",
    "trillion",
    "trillions",
}
WORD_SCALES = {
    "hundred": Decimal(100),
    "thousand": Decimal(10) ** 3,
    "thousands": Decimal(10) ** 3,
    "million": Decimal(10) ** 6,
    "millions": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9,
    "billions": Decimal(10) ** 9,
    "trillion": Decimal(10) ** 12,
    "trillions": Decimal(10) ** 12,
    "сто": Decimal(100),
    "тис": Decimal(10) ** 3,
    "тисяча": Decimal(10) ** 3,
    "тисячі": Decimal(10) ** 3,
    "тисяч": Decimal(10) ** 3,
    "млн": Decimal(10) ** 6,
    "мільйон": Decimal(10) ** 6,
    "мільйони": Decimal(10) ** 6,
    "мільйонів": Decimal(10) ** 6,
    "млрд": Decimal(10) ** 9,
    "мільярд": Decimal(10) ** 9,
    "мільярди": Decimal(10) ** 9,
    "мільярдів": Decimal(10) ** 9,
}
KEYWORDS |= set(WORD_SCALES)
SOFT = {
    "of",
    "on",
    "off",
    "in",
    "into",
    "to",
    "as",
    "per",
    "a",
    "an",
    "at",
    "for",
    "is",
    "the",
    "and",
    "by",
    "with",
    "what",
    "from",
    "then",
    "x",
    "this",
    "next",
    "last",
    "if",
    "time",
    "line",
    "since",
    "until",
    "till",
    "between",
    "through",
    "after",
    "before",
    "ago",
}
FLOAT_FUNCTIONS: dict[str, Callable[[float], float]] = {
    "cbrt": lambda v: math.copysign(abs(v) ** (1 / 3), v),
    "ln": math.log,
    "log": math.log10,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "arcsin": math.asin,
    "arccos": math.acos,
    "arctan": math.atan,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
}
FUNCTIONS = FLOAT_FUNCTIONS.keys() | {"abs", "fact", "factorial", "sqrt"}
ROUNDERS = {"round", "floor", "ceil", "ceiling"}
TRIG = {"sin", "cos", "tan"}
CONSTANTS = {"pi": Decimal("3.14159265358979323846264338327950288"), "π": None, "e": None}
CONSTANTS["π"] = CONSTANTS["pi"]
CONSTANTS["e"] = Decimal("2.71828182845904523536028747135266250")
WEEKDAYS = {
    d: i
    for i, names in enumerate(
        [
            ("monday", "mon"),
            ("tuesday", "tue", "tues"),
            ("wednesday", "wed"),
            ("thursday", "thu", "thur", "thurs"),
            ("friday", "fri"),
            ("saturday", "sat"),
            ("sunday", "sun"),
        ]
    )
    for d in names
}
WEEKDAYS |= {
    d: i
    for i, names in enumerate(
        [
            ("понеділок", "понеділка"),
            ("вівторок", "вівторка"),
            ("середа", "середи", "середу"),
            ("четвер", "четверга"),
            ("пʼятниця", "п'ятниця", "пʼятниці", "п'ятниці", "пʼятницю", "п'ятницю"),
            ("субота", "суботи", "суботу"),
            ("неділя", "неділі", "неділю"),
        ]
    )
    for d in names
}
AGGREGATES = {
    "total": "sum",
    "sum": "sum",
    "subtotal": "sum",
    "average": "avg",
    "avg": "avg",
    "mean": "avg",
    "median": "median",
    "count": "count",
    "stdev": "stdev",
}
LIST_SEPARATORS = {"and", ";"}
DATE_RANGE_SEPARATORS = {"to", "until", "till", "through", "-", "−", "–"}

TZ_ALIASES = {
    "utc": "UTC",
    "gmt": "Etc/GMT",
    "kyiv": "Europe/Kyiv",
    "kiev": "Europe/Kyiv",
    "new york": "America/New_York",
    "nyc": "America/New_York",
    "washington": "America/New_York",
    "boston": "America/New_York",
    "los angeles": "America/Los_Angeles",
    "la": "America/Los_Angeles",
    "san francisco": "America/Los_Angeles",
    "sf": "America/Los_Angeles",
    "seattle": "America/Los_Angeles",
    "las vegas": "America/Los_Angeles",
    "dallas": "America/Chicago",
    "houston": "America/Chicago",
    "austin": "America/Chicago",
    "miami": "America/New_York",
    "atlanta": "America/New_York",
    "beijing": "Asia/Shanghai",
    "delhi": "Asia/Kolkata",
    "new delhi": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata",
    "bangalore": "Asia/Kolkata",
    "lviv": "Europe/Kyiv",
    "odesa": "Europe/Kyiv",
    "kharkiv": "Europe/Kyiv",
    "munich": "Europe/Berlin",
    "barcelona": "Europe/Madrid",
    "milan": "Europe/Rome",
    "krakow": "Europe/Warsaw",
    "est": "America/New_York",
    "edt": "America/New_York",
    "cst": "America/Chicago",
    "cdt": "America/Chicago",
    "mst": "America/Denver",
    "mdt": "America/Denver",
    "pst": "America/Los_Angeles",
    "pdt": "America/Los_Angeles",
    "cet": "Europe/Paris",
    "cest": "Europe/Paris",
    "eet": "Europe/Kyiv",
    "eest": "Europe/Kyiv",
    "bst": "Europe/London",
    "ist": "Asia/Kolkata",
    "jst": "Asia/Tokyo",
    "aest": "Australia/Sydney",
    "local": "",
}


@cache
def tz_table() -> dict[str, str]:
    from zoneinfo import available_timezones

    table: dict[str, str] = {}
    for key in available_timezones():
        if "/" not in key or key.startswith(("Etc/", "SystemV/", "US/")):
            continue
        city = key.rsplit("/", 1)[-1].replace("_", " ").lower()
        table.setdefault(city, key)
    table.update(TZ_ALIASES)
    table.update(UK.CITIES)
    return table


@dataclass
class Config:
    number_style: str = "comma_dot"
    dollar: str = "USD"
    now: Callable[[], datetime] = datetime.now


@dataclass
class Item:
    kind: str
    key: str
    tok: Tok
    end_tok: Tok
    extra: object = None

    @property
    def start(self) -> int:
        return self.tok.start

    @property
    def end(self) -> int:
        return self.end_tok.end


@dataclass
class Context:
    rates: RateTable
    config: Config = field(default_factory=Config)
    variables: dict[str, Value] = field(default_factory=dict)
    invalid_variables: set[str] = field(default_factory=set)
    var_names: dict[str, str] = field(default_factory=dict)
    line_values: list[Value | None] = field(default_factory=list)
    block: list[int] = field(default_factory=list)
    tags: dict[str, list[int]] = field(default_factory=dict)
    custom_units: set[str] = field(default_factory=set)

    def set_var(self, name: str, value: Value) -> None:
        key = var_key(name)
        self.variables[key] = value
        self.invalid_variables.discard(key)
        self.var_names[key] = name.strip()

    def invalidate_var(self, name: str) -> None:
        key = var_key(name)
        self.variables.pop(key, None)
        self.invalid_variables.add(key)


def var_key(name: str) -> str:
    return " ".join(name.lower().split())


class ParseError(DiagnosticError):
    pass


class QuestionOperandError(ParseError):
    pass


def classify(toks: list[Tok], ctx: Context, *, remember_units: bool = True) -> list[Item]:
    items: list[Item] = []
    max_var_words = 0
    if ctx.variables or ctx.invalid_variables:
        max_var_words = 1
        if any(left.kind == right.kind == "WORD" for left, right in pairwise(toks)):
            max_var_words = 1 + max(
                key.count(" ") for key in chain(ctx.variables, ctx.invalid_variables)
            )
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.kind != "WORD":
            items.append(_classify_symbol(t, ctx))
            i += 1
            continue
        matched = False
        words = []
        j = i
        while j < len(toks) and toks[j].kind == "WORD" and len(words) < max_var_words:
            words.append(toks[j].text.lower())
            j += 1
        for size in range(len(words), 0, -1):
            key = " ".join(words[:size])
            if key in ctx.variables or key in ctx.invalid_variables:
                items.append(Item("var", key, t, toks[i + size - 1]))
                i += size
                matched = True
                break
        if matched:
            continue
        prev = items[-1] if items else None
        if prev and (prev.kind == "time" or prev.key in ("in", "to", "time", "now", "into")):
            tz = tz_table()
            found = False
            for size in (3, 2, 1):
                ws = toks[i : i + size]
                if len(ws) < size or any(w.kind != "WORD" for w in ws):
                    continue
                name = " ".join(w.text.lower() for w in ws)
                if name in tz and len(name) > 1:
                    items.append(Item("city", name, t, ws[-1], tz[name]))
                    i += size
                    found = True
                    break
            if found:
                continue
        if i + 1 < len(toks) and toks[i + 1].kind == "WORD":
            pair = (t.text.lower(), toks[i + 1].text.lower())
            if pair in U.PHRASES:
                items.append(Item("unit", U.PHRASES[pair], t, toks[i + 1]))
                i += 2
                continue
        items.append(_classify_word(t, toks, i, items))
        i += 1
    items = UK.apply(items)
    units = ctx.custom_units if remember_units else ctx.custom_units.copy()
    _mark_custom_units(items, units)
    _mark_unknown_operands(items)
    _mark_comment_parens(items)
    return items


def _mark_custom_units(items: list[Item], units: set[str]) -> None:
    for i, it in enumerate(items):
        if it.kind != "noise" or not it.tok.text.isalpha() or len(it.tok.text) < 2 or not i:
            continue
        prev = items[i - 1]
        if (prev.kind == "op" and prev.key == "/") or (prev.kind == "kw" and prev.key == "per"):
            units.add(U.singular(it.tok.text))
    if not units:
        return
    for it in items:
        if it.kind == "noise" and it.tok.text.isalpha():
            name = U.singular(it.tok.text)
            if name in units:
                it.kind = "unit"
                it.key = U.CUSTOM + name


def _classify_symbol(t: Tok, ctx: Context) -> Item:
    if t.kind == "NUM":
        return Item("num", t.text, t, t)
    if t.kind == "CUR":
        code = ctx.config.dollar if t.value == "$" else str(t.value)
        return Item("cur", code, t, t)
    if t.kind == "DATE":
        return Item("date", t.text, t, t)
    if t.kind == "TIME":
        return Item("time", t.text, t, t)
    if t.kind == "TAG":
        return Item("tag", t.text[1:].lower(), t, t)
    return Item("op", t.text, t, t)


def _classify_word(t: Tok, toks: list[Tok], i: int, items: list[Item]) -> Item:
    w = t.text
    low = w.lower()
    prev_tok = toks[i - 1] if i else None
    prev_item = items[-1] if items else None
    ordinal = low in ("st", "nd", "rd", "th")
    if ordinal and prev_tok and prev_tok.kind == "NUM" and prev_tok.end == t.start:
        return Item("noise", low, t, t)
    m = re.fullmatch(r"(?:line|рядок)(\d+)", low)
    if m:
        return Item("lineref", m.group(1), t, t)
    nxt = toks[i + 1] if i + 1 < len(toks) else None
    if low in ("dec", "oct") and items and items[-1].kind == "num":
        return Item("month", low, t, t)
    if (
        low == "in"
        and items
        and items[-1].kind == "num"
        and (nxt is None or (nxt.kind == "WORD" and nxt.text.lower() in CONVERT_WORDS))
    ):
        return Item("unit", U.lookup("inch") or "inch", t, t)
    if low in AGGREGATES or low in KEYWORDS:
        return Item("kw", low, t, t)
    if prev_item is not None and prev_item.kind == "kw" and prev_item.key == "as":
        if low in ("char", "символ"):
            return Item("kw", "char", t, t)
        if low in ("text", "текст"):
            return Item("kw", "text", t, t)
    if low in UK.WORDS:
        return Item("kw", UK.WORDS[low], t, t)
    if low in UK.FUNCTIONS:
        return Item("fn", UK.FUNCTIONS[low], t, t)
    if low in UK.CONSTANTS:
        return Item("const", UK.CONSTANTS[low], t, t)
    if low in FUNCTIONS or low in ROUNDERS:
        return Item("fn", low, t, t)
    if low in CONSTANTS and (low != "e" or w == "e"):
        return Item("const", low, t, t)
    unit = U.lookup(w)
    if unit:
        return Item("unit", unit, t, t)
    if w.isupper() and len(w) == 3 and w in KNOWN_CODES:
        return Item("cur", w, t, t)
    if (
        len(w) == 3
        and w.upper() in KNOWN_CODES
        and prev_item is not None
        and (prev_item.kind == "num" or prev_item.key in ("in", "to", "as", "into"))
    ):
        return Item("cur", w.upper(), t, t)
    if low in CURRENCY_NAMES:
        return Item("cur", CURRENCY_NAMES[low], t, t)
    if low in MONTHS:
        return Item("month", low, t, t)
    if low in WEEKDAYS:
        return Item("weekday", low, t, t)
    return Item("noise", low, t, t)


def _mark_comment_parens(items: list[Item]) -> None:
    stack: list[int] = []
    for idx, it in enumerate(items):
        if it.kind == "op" and it.key == "(":
            stack.append(idx)
        elif it.kind == "op" and it.key == ")" and stack:
            start = stack.pop()
            inner = items[start + 1 : idx]
            kinds = {x.kind for x in inner}
            if "noise" in kinds and "unknown" not in kinds:
                for x in items[start : idx + 1]:
                    x.kind = "noise"


ADD_OPS = {"+": 1, "plus": 1, "-": -1, "−": -1, "–": -1, "minus": -1}
MUL_OPS = {"*", "×", "·", "times", "x"}
DIV_OPS = {"/", "÷"}
CONVERT_WORDS = {"in", "to", "into", "as"}
SYMBOL_OPERATORS = (ADD_OPS.keys() | MUL_OPS | DIV_OPS | {"^", "**"}) - {
    "plus",
    "minus",
    "times",
    "x",
}
MATH_OPERATORS = SYMBOL_OPERATORS | {"plus", "minus", "times", "mod", "divided", "multiplied"}
VALUE_KINDS = frozenset({"num", "cur", "var", "const", "lineref", "date", "time"})
VALUE_KEYWORDS = AGGREGATES.keys() | {
    "prev",
    "previous",
    "ans",
    "answer",
    "today",
    "tomorrow",
    "yesterday",
    "now",
}


def _mark_unknown_operands(items: list[Item]) -> None:
    if not any(it.kind in VALUE_KINDS or it.key in VALUE_KEYWORDS for it in items):
        return
    groups = groupby(
        enumerate(items), key=lambda pair: pair[1].kind == "noise" and pair[1].tok.kind == "WORD"
    )
    for is_words, group in groups:
        if not is_words:
            continue
        words = list(group)
        start, first = words[0]
        end, last = words[-1]
        left = items[start - 1] if start else None
        right = items[end + 1] if end + 1 < len(items) else None
        name = " ".join(it.tok.text for _, it in words)
        right_operand = (
            start > 1
            and left is not None
            and left.kind == "op"
            and left.key in SYMBOL_OPERATORS
            and (right is None or right.key in SYMBOL_OPERATORS | {")", ",", ";"})
        )
        left_operand = (
            right is not None
            and right.kind == "op"
            and right.key in SYMBOL_OPERATORS
            and (left is None or left.key == "(")
            and (right.key not in {"-", "–", "−"} or "_" in name)
        )
        if right_operand or left_operand:
            first.kind = "unknown"
            first.key = name
            first.end_tok = last.end_tok
