import re
from dataclasses import dataclass
from decimal import Decimal

from . import units as U
from .currency import RateTable
from .values import CalcError, DateVal, Q, Value, add, add_nights, date_diff

DIRECTIVE_RE = re.compile(r"^\s*@(?P<word>from|to|від|до)(?=\s|$)", re.IGNORECASE)
STARTS = {"from", "від"}

WORDS = {
    "en": {"left": "{} left", "over": "{} over", "lasts": "lasts {}"},
    "uk": {"left": "залишилось: {}", "over": "перевищено: {}", "lasts": "триває: {}"},
}


@dataclass
class Timeline:
    start: DateVal | None
    cursor: DateVal | None

    def advance(self, value: Value, rates: RateTable) -> Value:
        if self.cursor is None or not is_duration(value):
            return value
        moved = None
        if self.start is not None and not self.start.has_time:
            moved = add_nights(self.cursor, value, night_before=False)
        if moved is None:
            moved = add(self.cursor, value, rates)
        assert isinstance(moved, DateVal)
        self.cursor = moved
        return moved

    def elapsed(self) -> Q | None:
        if self.start is None or self.cursor is None:
            return None
        return date_diff(self.start, self.cursor)


def is_duration(value: Value) -> bool:
    if not isinstance(value, Q) or value.pct:
        return False
    try:
        value.time_parts()
    except CalcError:
        return False
    return True


def is_start(word: str) -> bool:
    return word.lower() in STARTS


def time_left(cursor: DateVal, boundary: DateVal) -> tuple[Q, Q, bool]:
    if not boundary.has_time:
        days = (boundary.dt.date() - cursor.dt.date()).days
        return Q(Decimal(days), (("day", 1),)), Q(Decimal(abs(days)), (("day", 1),)), days < 0
    left = date_diff(cursor, boundary)
    if left.mag < 0:
        return left, date_diff(boundary, cursor), True
    return left, left, False


def short_time(q: Q) -> Q:
    seconds = round(abs(q.mag) * U.factor(q.units[0][0], "second"))
    days, rest = divmod(seconds, 86400)
    hours, minutes = divmod(rest // 60, 60)
    if days:
        big, small = ("day", days), ("hour", hours)
    else:
        big, small = ("hour", hours), ("minute", minutes)
    if not small[1]:
        return Q(Decimal(big[1]), ((big[0], 1),))
    if not big[1]:
        return Q(Decimal(small[1]), ((small[0], 1),))
    parts = ((big[0], Decimal(big[1])), (small[0], Decimal(small[1])))
    per = 24 if days else 60
    return Q(Decimal(big[1]) + Decimal(small[1]) / per, ((big[0], 1),), parts=parts)


def left_text(amount: str, over: bool, lang: str) -> str:
    words = WORDS.get(lang, WORDS["en"])
    return words["over" if over else "left"].format(amount)


def lasts_text(amount: str, lang: str) -> str:
    return WORDS.get(lang, WORDS["en"])["lasts"].format(amount)
