from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtTest import QTest

from calculon.code_languages import default_registry
from calculon.syntax import CALCULON, PLAIN, Syntax, SyntaxChoice, SyntaxRegistry
from calculon.ui import theme
from calculon.ui.code_highlighting import HighlightQueue
from tests.test_ui import FakeSpell, underlined, wait_for


@pytest.mark.parametrize(
    ("suffix", "key", "text"),
    [
        (".bash", "bash", "echo 1"),
        (".c", "c", "int main() {}"),
        (".h", "c", "int x;"),
        (".C", "cpp", "class X {};"),
        (".hpp", "cpp", "template<class T>"),
        (".go", "go", "package main"),
        (".js", "javascript", "const value = 42;"),
        (".json", "json", '{"value": true}'),
        (".PY", "python", "def f(): pass"),
        (".rs", "rust", "fn main() {}"),
        (".toml", "toml", "count = 3"),
        (".ts", "typescript", "const x: number = 1;"),
        (".yml", "yaml", "name: example"),
    ],
)
def test_language(suffix, key, text):
    syntax = default_registry().detect(Path("sample" + suffix))
    assert syntax.key == key
    first, empty = syntax.highlight(text + "\n")
    assert first and not empty
    assert all(0 <= start < end <= len(text) for start, end, _ in first)


def test_multiline_and_unicode():
    registry = default_registry()
    python = registry.detect(Path("a.py"))
    lines = python.highlight('x = """abc\n😀\n""" + 42')
    assert lines[1] == [(0, 1, "string")]
    assert lines[2][-1] == (6, 8, "number")
    cpp = registry.detect(Path("a.cpp"))
    lines = cpp.highlight("/* text\nmore */ int n;")
    assert lines[1][0] == (0, 7, "comment")
    assert any(style == "keyword" for _, _, style in lines[1])


def test_registry_fallback_and_conflicts():
    registry = default_registry()
    unknown = SyntaxChoice("removed")
    assert registry.resolve(unknown, None, plain_default=False) == CALCULON
    assert registry.resolve(unknown, Path("x.txt"), plain_default=True) == PLAIN
    assert registry.resolve(unknown, Path("x.go"), plain_default=True).key == "go"
    python = registry.detect(Path("a.py"))
    with pytest.raises(ValueError, match="syntax"):
        SyntaxRegistry([python, python])
    with pytest.raises(ValueError, match="extension"):
        SyntaxRegistry([python, Syntax("other", "Other", "", (".py",), python.highlight)])


def test_external_code_is_display_only_until_edited(window, tmp_path, app):
    path = tmp_path / "example.py"
    source = 'value = "😀" + 42\r\n'
    path.write_bytes(source.encode())
    window.open_path(path)
    ed = window.editor
    doc = ed.document()
    assert window.syntax_button.text() == "Python"
    assert ed.result is None and ed.results.isHidden()
    assert not window._actions["insert_total"].isVisible()
    assert not window._actions["toggle_spelling"].isEnabled()
    wait_for(app, lambda: bool(ed.highlighter.spans))
    assert (14, 16, "number") in ed.highlighter.spans[0]
    ed.apply_theme(theme.DARK)
    formats = doc.firstBlock().layout().formats()
    number = next(r for r in formats if r.start == 15)
    assert number.length == 2 and number.format.foreground().color() == QColor(theme.DARK.number)
    assert not window._dirty and not window._save_timer.isActive()
    assert not doc.isUndoAvailable()
    assert path.read_bytes() == source.encode()
    other = tmp_path / "other.py"
    other.write_text("pass")
    changes = []
    ed.textChanged.connect(lambda: changes.append(ed.toPlainText()))
    window.open_path(other)
    wait_for(app, lambda: ed.highlighter.spans == [[(0, 4, "keyword")]])
    assert not changes and not window._dirty and not window._save_timer.isActive()
    window.open_path(path)
    wait_for(app, lambda: bool(ed.highlighter.spans))
    ed.toggle_comment()
    assert ed.toPlainText().startswith("# value")
    ed.toggle_comment()
    assert ed.toPlainText().startswith("value")
    ed.moveCursor(QTextCursor.MoveOperation.Start)
    ed.insertPlainText("import sys\n")
    wait_for(app, lambda: len(ed.highlighter.spans) == 3)
    assert (0, 6, "keyword") in ed.highlighter.spans[0]
    assert window.save_current()
    assert path.read_bytes() == ("import sys\r\n" + source).encode()


def test_code_colors_after_moving_a_line_break(open_window, tmp_path, app):
    window = open_window(show=False)
    path = tmp_path / "move.py"
    path.write_text("a\nb\nc\n42\npass\n")
    window.open_path(path)
    ed = window.editor
    doc = ed.document()
    wait_for(app, lambda: bool(ed.highlighter.spans))
    cursor = QTextCursor(doc)
    cursor.setPosition(doc.findBlockByNumber(3).position())
    cursor.insertText("\n")
    cursor.setPosition(1)
    cursor.deleteChar()
    wait_for(app, lambda: ed.highlighter.spans[:1] == [[(0, 2, "variable")]])
    block = doc.findBlockByNumber(3)
    assert block.text() == "42"
    assert block.layout().formats()[0].format.foreground().color() == QColor(ed.theme.number)


def test_spelling_resumes_when_leaving_code_in_visual_mode(window):
    ed = window.editor
    ed.set_vim(True)
    ed.set_spell_checker(FakeSpell())
    ed.setPlainText("// teh")
    window.new_note()
    window.select_syntax("python")
    ed.setPlainText("teh")
    QTest.keyClicks(ed, "V")
    assert ed.isReadOnly()
    window._actions["plain_mode"].trigger()
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    assert ed.syntax == PLAIN and underlined(ed, 0) == ["teh"]
    window._actions["plain_mode"].trigger()
    QTest.keyClicks(ed, "V")
    assert ed.isReadOnly()
    window.tabs.setCurrentIndex(0)
    assert ed.calculating and underlined(ed, 0) == ["teh"]


@pytest.mark.parametrize("command", ["comment", "indent"])
def test_shortcuts_respect_read_only_code(window, tmp_path, app, command):
    path = tmp_path / "protected.py"
    path.write_text("answer = 42")
    path.chmod(0o444)
    try:
        window.open_path(path)
        wait_for(app, lambda: bool(window.editor.highlighter.spans))
        assert window.editor.isReadOnly()
        if command == "comment":
            window._actions["toggle_comment"].trigger()
        else:
            window.editor.set_vim(True)
            window.editor.vim_indent.emit(True)
        assert window.editor.toPlainText() == "answer = 42"
        assert not window._dirty
    finally:
        path.chmod(0o644)


def test_selection_preserves_tabs_undo_spelling_and_plain_default(window, app, open_window):
    ed = window.editor
    ed.insertPlainText("2 + 3")
    ed.recalculate()
    assert ed.result_text(0) == "5"
    original = ed.document()
    window.new_note()
    ed.set_spell_checker(SimpleNamespace(check=lambda word: False))
    ed.insertPlainText("abc")
    note = ed.document()
    menu = window.syntax_button.menu()
    menu.aboutToShow.emit()
    next(a for a in menu.actions() if a.data() == "json").trigger()
    assert ed.syntax.key == "json"
    assert ed.highlighter.check is None
    assert not window._actions["toggle_comment"].isVisible()
    ed.toggle_comment()
    assert ed.toPlainText() == "abc"
    window.select_syntax("python")
    window._actions["plain_mode"].trigger()
    assert ed.syntax == PLAIN and ed.highlighter.check is not None
    window._actions["plain_mode"].trigger()
    assert ed.syntax.key == "python" and not window.settings.plain_mode
    window.tabs.setCurrentIndex(0)
    assert ed.document() is original and ed.result_text(0) == "5"
    assert ed.highlighter.check is not None
    window.set_plain_mode(True)
    window.tabs.setCurrentIndex(1)
    assert ed.document() is note and ed.syntax.key == "python"
    ed.undo()
    assert not ed.toPlainText()
    ed.redo()
    wait_for(app, lambda: bool(ed.highlighter.spans))
    ed.set_spell_checker(None)
    window.close()
    reopened = open_window(show=False)
    assert reopened.editor.syntax.key == "python"
    assert reopened.editor.toPlainText() == "abc"
    reopened.select_syntax("")
    assert reopened.editor.syntax == PLAIN
    reopened.select_syntax("calculon")
    assert reopened.editor.calculating
    reopened.tabs.setCurrentIndex(0)
    assert reopened.editor.syntax == PLAIN


def test_injected_language_uses_same_ui_and_handles_failure(open_window, tmp_path, app):
    def highlight(text):
        if text == "broken":
            raise ValueError
        return [[(0, len(text), "keyword")]]

    syntax = Syntax("demo", "Demo", ";", (".demo",), highlight)
    window = open_window(show=False, syntaxes=SyntaxRegistry([syntax]))
    path = tmp_path / "draft.demo"
    window.open_path(path)
    ed = window.editor
    assert ed.syntax == syntax
    ed.insertPlainText("hello")
    wait_for(app, lambda: ed.highlighter.spans == [[(0, 5, "keyword")]])
    ed.toggle_comment()
    assert ed.toPlainText() == "; hello"
    ed.setPlainText("broken")
    wait_for(app, lambda: window.message_label.text() == window.t("syntax_failed"))
    assert not ed.highlighter.spans and ed.result is None
    assert ed.toPlainText() == "broken" and not path.exists()
    ed.insertPlainText("x")
    wait_for(app, lambda: ed.highlighter.spans == [[(0, 7, "keyword")]])


def test_queue_keeps_only_latest_request(app):
    queue = HighlightQueue(app)
    release = Event()
    requests = []
    results = []

    def highlight(text):
        requests.append(text)
        assert release.wait(5)
        return [[(0, len(text), "number")]]

    queue.ready.connect(results.append)
    queue.submit(highlight, "first")
    queue.submit(highlight, "second")
    queue.invalidate()
    queue.submit(highlight, "third")
    queue.submit(highlight, "last")
    release.set()
    wait_for(app, lambda: bool(results))
    assert requests == ["first", "last"]
    assert results == [[[(0, 4, "number")]]]
    queue.deleteLater()
