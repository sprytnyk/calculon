from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

type Span = tuple[int, int, str]
type Highlights = list[list[Span]]
type Highlight = Callable[[str], Highlights]


@dataclass(frozen=True)
class Syntax:
    key: str
    name: str
    comment: str = ""
    extensions: tuple[str, ...] = ()
    highlight: Highlight | None = None


CALCULON = Syntax("calculon", "Calculon", "//")
PLAIN = Syntax("plain", "Plain Text")


@dataclass(frozen=True)
class SyntaxChoice:
    key: str = ""
    paused: bool = False

    @property
    def selected(self) -> str:
        return PLAIN.key if self.paused else self.key

    def select(self, key: str) -> SyntaxChoice:
        if key == PLAIN.key:
            return SyntaxChoice(self.key, paused=True)
        return SyntaxChoice(key)


class SyntaxRegistry:
    def __init__(self, languages: Iterable[Syntax]):
        self.languages = tuple(languages)
        self._by_key = {mode.key: mode for mode in (CALCULON, PLAIN)}
        self._by_extension: dict[str, Syntax] = {}
        for mode in self.languages:
            if not mode.key or mode.key in self._by_key or mode.highlight is None:
                raise ValueError(f"Invalid or duplicate syntax: {mode.key}")
            self._by_key[mode.key] = mode
            for suffix in mode.extensions:
                if not suffix.startswith(".") or suffix in self._by_extension:
                    raise ValueError(f"Invalid or duplicate extension: {suffix}")
                self._by_extension[suffix] = mode

    def detect(self, path: Path | None) -> Syntax | None:
        if path is None:
            return None
        suffix = path.suffix
        return self._by_extension.get(suffix) or self._by_extension.get(suffix.lower())

    def resolve(self, choice: SyntaxChoice, path: Path | None, *, plain_default: bool) -> Syntax:
        default = PLAIN if plain_default else CALCULON
        return self._by_key.get(choice.selected) or self.detect(path) or default

    def toggle_plain(
        self, choice: SyntaxChoice, path: Path | None, *, on: bool, plain_default: bool
    ) -> SyntaxChoice | None:
        if not choice.selected and not self.detect(path):
            return None
        updated = SyntaxChoice(choice.key, paused=on)
        if not on and self.resolve(updated, path, plain_default=plain_default) == PLAIN:
            return SyntaxChoice(CALCULON.key)
        return updated
