from collections.abc import Iterator

from ..engine import Config, FormatOptions, LineResult, RateTable, SheetResult, evaluate_sheet
from ..engine.diagnostics import Diagnostic
from ..engine.numbers import number_sample
from ..engine.sheet import INPUT_WARNINGS
from ..translations import tr


class CalculationService:
    def __init__(self):
        self.rates = RateTable()
        self.config = Config()
        self.opts = FormatOptions()
        self.clear()

    def clear(self) -> None:
        self._text: str | None = None
        self.result: SheetResult | None = None

    def configure(self, rates: RateTable, config: Config, opts: FormatOptions) -> None:
        self.rates, self.config, self.opts = rates, config, opts
        self.clear()

    def evaluate(self, text: str) -> SheetResult | None:
        if text == self._text:
            return None
        self.result = evaluate_sheet(text, self.rates, self.config, self.opts)
        self._text = text
        return self.result

    def _line(self, index: int) -> LineResult | None:
        if self.result is None or not 0 <= index < len(self.result.lines):
            return None
        return self.result.lines[index]

    def answer(self, index: int) -> str:
        line = self._line(index)
        return line.text if line is not None else ""

    def warning(self, index: int) -> str:
        line = self._line(index)
        if line is None or line.diagnostic is None:
            return ""
        return self._diagnostic_text(line.diagnostic)

    def hints(self, index: int) -> Iterator[tuple[int, int, str]]:
        line = self._line(index)
        if line is None:
            return
        for start, end, kind in line.spans:
            if kind in INPUT_WARNINGS:
                yield start, end, self._diagnostic_text(INPUT_WARNINGS[kind])
        yield from line.hints

    def _diagnostic_text(self, diagnostic: Diagnostic) -> str:
        template = tr(self.opts.lang, diagnostic.template)
        if diagnostic == INPUT_WARNINGS["invalid_number"]:
            return diagnostic.render(template, sample=number_sample(self.opts.number_style))
        return diagnostic.render(template)

    def text_with_results(self, text: str) -> str:
        lines = text.split("\n")
        width = max(map(len, lines))
        for index, line in enumerate(lines):
            if answer := self.answer(index):
                lines[index] = f"{line.ljust(width)}  = {answer}"
        return "\n".join(lines)
