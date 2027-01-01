from calculon.engine import Config, FormatOptions, RateTable
from calculon.services.calculation import CalculationService


def test_same_text_recalculates_after_switching_documents_or_formats():
    calculation = CalculationService()
    text = "1,234 + 1\n10 / 0"
    first = calculation.evaluate(text)
    assert calculation.answer(0) == "1,235"
    assert calculation.evaluate(text) is None
    assert calculation.result is first

    calculation.clear()
    assert calculation.result is None and calculation.answer(0) == ""
    assert calculation.evaluate(text) == first

    options = FormatOptions(lang="uk", number_style="dot_comma")
    calculation.configure(RateTable(), Config(), options)
    assert calculation.evaluate(text) is not None
    assert calculation.answer(0) == "2,234"
    assert calculation.warning(1) == "Ділення на нуль."


def test_copy_aligns_answers_and_preserves_lines_without_answers():
    calculation = CalculationService()
    text = "2 + 2\n10 / 0\n"
    calculation.evaluate(text)
    assert calculation.text_with_results(text) == "2 + 2   = 4\n10 / 0\n"
    calculation.clear()
    assert calculation.text_with_results(text) == text
