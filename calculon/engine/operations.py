import math
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal, DecimalException

from . import units as U
from .classification import FLOAT_FUNCTIONS, TRIG
from .currency import RateTable
from .values import (
    ZERO,
    CalcError,
    Q,
    Value,
    compatible,
    convert,
    div,
    mul,
)


def _apply_format(q: Q, target: str) -> Q:
    if target == "pct":
        return Q(q.mag, pct=True) if not q.pct else q
    if target == "dec":
        return Q(q.mag, q.units)
    if target == "x":
        return Q(q.mag, fmt="x")
    if target == "hex" and q.fmt in ("text", "hex_bytes"):
        return replace(q, fmt="hex_bytes")
    return Q(q.mag, q.units, fmt=target)


def _rebase_rate(q: Q, per: U.Units, rates: RateTable) -> Q:
    num = tuple((a, p) for a, p in q.units if p > 0)
    if not any(p < 0 for _, p in q.units):
        raise CalcError("not a rate")
    target = num + tuple((a, -p) for a, p in per)
    return convert(q, U.normalize(target), rates)


def _custom_rate(value: Q, target: U.Units, rate: Value) -> Q:
    if not isinstance(rate, Q):
        raise CalcError("rate must be a number")
    if rate.mag <= 0:
        raise CalcError("rate must be positive")
    if rate.unitless:
        return Q(value.mag * rate.mag, target)
    try:
        out: Q | None = mul(value, rate, RateTable())
    except CalcError:
        out = None
    if out is None or out.units != target:
        out = div(value, rate, RateTable())
    if U.normalize(out.units) != U.normalize(target):
        raise CalcError("rate doesn't match")
    return out


def _apply_fn(name: str, arg: Value) -> Q:
    if not isinstance(arg, Q):
        raise CalcError("functions need numbers")
    x = arg
    units: U.Units = ()
    if name in ("sqrt", "cbrt") and x.units:
        root = 2 if name == "sqrt" else 3
        if any(p % root for _, p in x.units):
            raise CalcError("can't take that root of these units")
        units = tuple((a, p // root) for a, p in x.units)
    if name == "sqrt":
        if not x.mag.is_finite() or x.mag < 0:
            raise CalcError("invalid function argument")
        try:
            return Q(x.mag.sqrt(), units)
        except DecimalException as exc:
            raise CalcError("invalid function argument") from exc
    if name in TRIG and x.units:
        if x.units == (("degree", 1),):
            v = math.radians(float(x.mag))
        elif x.units == (("radian", 1),):
            v = float(x.mag)
        else:
            raise CalcError("angle expected")
    else:
        if x.units and name not in ("abs", "cbrt"):
            raise CalcError("plain number expected")
        v = float(x.mag)
    if name == "abs":
        return Q(abs(x.mag), x.units, pct=x.pct)
    if name in ("fact", "factorial"):
        if v < 0 or v > 1000 or v != int(v):
            raise CalcError("factorial needs a whole number up to 1000")
        return Q(Decimal(math.factorial(int(v))))
    try:
        result = _dec(FLOAT_FUNCTIONS[name](v))
    except (ValueError, OverflowError) as exc:
        raise CalcError("invalid function argument") from exc
    return Q(result, units)


def _dec(f: float) -> Decimal:
    if math.isnan(f) or math.isinf(f):
        raise CalcError("result is not a number")
    return Decimal(f"{f:.15g}")


def _round(name: str, args: list[Value]) -> Q:
    x = args[0]
    if not isinstance(x, Q):
        raise CalcError("functions need numbers")
    places = 0
    if len(args) > 1:
        p = args[1]
        if not isinstance(p, Q) or not p.unitless:
            raise CalcError("places must be a number")
        if not -20 <= p.mag <= 20:
            raise CalcError("places must be between -20 and 20")
        places = int(p.mag)
    mag = x.mag * 100 if x.pct else x.mag
    quantum = Decimal(1).scaleb(-places)
    rounding = {"round": "ROUND_HALF_UP", "floor": "ROUND_FLOOR"}.get(name, "ROUND_CEILING")
    out = mag.quantize(quantum, rounding=rounding)
    if x.pct:
        out = out / 100
    return Q(out, x.units, pct=x.pct)


def _dominant_units(quantities: list[Q]) -> list[Q]:
    groups: dict[frozenset, list[tuple[int, Q]]] = {}
    for index, quantity in enumerate(quantities):
        if quantity.units:
            dimensions = frozenset(U.dims_of(quantity.units).items())
            groups.setdefault(dimensions, []).append((index, quantity))
    if not groups:
        return quantities
    best = max(groups.values(), key=lambda group: (len(group), group[-1][0]))
    return [quantity for _, quantity in best]


def aggregate(kind: str, values: Sequence[Value], rates: RateTable, lines: bool = True) -> Q:
    qs = [v for v in values if isinstance(v, Q) and not v.pct]
    if kind == "count":
        return Q(Decimal(len(values)))
    if not qs:
        if kind == "sum":
            return Q(ZERO)
        raise CalcError("nothing to average")
    if lines:
        qs = _dominant_units(qs)
    target = next((q.units for q in reversed(qs) if q.units), ())
    mags: list[Decimal] = []
    for q in qs:
        if not q.units or q.units == target:
            mags.append(q.mag)
        elif compatible(q.units, target):
            mags.append(convert(q, target, rates).mag)
    if not mags:
        return Q(ZERO, target)
    if kind == "sum":
        return Q(sum(mags, ZERO), target)
    if kind == "avg":
        return Q(sum(mags, ZERO) / len(mags), target)
    if kind == "median":
        from statistics import median

        return Q(Decimal(median(mags)), target)
    if kind == "stdev":
        from statistics import stdev

        if len(mags) < 2:
            raise CalcError("need at least two values")
        return Q(_dec(stdev(float(m) for m in mags)), target)
    raise CalcError(kind)
