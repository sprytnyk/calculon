import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtGui import QColor, QPalette, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QLabel

from calculon.services.spelling import SpellChecker


def pump(app) -> None:
    for _ in range(5):
        app.processEvents()


def wait_for(app: QApplication, ready: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not ready() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert ready()


def off_centre(label, app) -> int:
    pump(app)
    window = label.window()
    return label.mapTo(window, label.rect().center()).x() - window.rect().center().x()


class FakeSpell(SpellChecker):
    TYPOS = {"teh": ["the", "tech"], "rnet": ["rent"], "оредна": ["оренда"]}

    def _check(self, word: str) -> bool:
        if word in self.own or word in self.ignored:
            return True
        return word.lower() not in self.TYPOS

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        return self.TYPOS.get(word.lower(), [])[:limit]


def underlined(editor, line: int) -> list[str]:
    block = editor.document().findBlockByNumber(line)
    cursor = QTextCursor(block)
    words = []
    for span in block.layout().formats():
        if span.format.underlineStyle() == QTextCharFormat.UnderlineStyle.SpellCheckUnderline:
            start = block.position() + span.start
            cursor.setPosition(start)
            cursor.setPosition(start + span.length, QTextCursor.MoveMode.KeepAnchor)
            words.append(cursor.selectedText())
    return words


def spell_window(window, app, text: str, tmp_path: Path) -> FakeSpell:
    window.new_sheet("")
    spell = FakeSpell(tmp_path / "words.txt")
    window.editor.set_spell_checker(spell)
    window.editor.setPlainText(text)
    window.editor.moveCursor(QTextCursor.MoveOperation.Start)
    pump(app)
    return spell


def assert_error_colour(label: QLabel, colour: str) -> None:
    image = label.grab().toImage()
    inset = round(2 * image.devicePixelRatio())
    expected = QColor(colour)
    assert any(
        image.pixelColor(x, y) == expected
        for y in range(inset, image.height() - inset)
        for x in range(inset, image.width() - inset)
    ), (
        f"error text was not painted with {colour}; "
        f"palette={label.palette().color(QPalette.ColorRole.WindowText).name()}"
    )


def luminance(name: str) -> float:
    c = QColor(name)
    channels = [v / 255 for v in (c.red(), c.green(), c.blue())]
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
