from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from .currency import RateTable
from .diagnostics import DiagnosticError
from .lexer import Tok
from .values import CalcError, Value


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

    def reset_section(self) -> None:
        self.block.clear()
        self.tags.clear()
        self.variables.clear()
        self.invalid_variables.clear()
        self.var_names.clear()
        self.custom_units.clear()

    def read_var(self, key: str, name: str | None = None) -> Value:
        if key in self.invalid_variables:
            raise CalcError("{0} has no value", self.var_names.get(key, name or key))
        if key not in self.variables:
            raise ParseError("{0} is not defined", name or key)
        return self.variables[key]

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
