"""Vim mode through side-vim: how Calculon hooks it up. side-vim's own keys are tested there."""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QHelpEvent, QKeyEvent, qt_set_sequence_auto_mnemonic
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip
from side_vim import Mode
from side_vim.keys import control_modifier

from calculon.ui.editor import visible_tooltip
from calculon.ui.settings_dialog import SettingsDialog
from calculon.ui.shortcuts_dialog import ShortcutsDialog
from calculon.ui.vim import ctrl
from tests.test_ui import off_centre, pump, spell_window, underlined, wait_for

# Qt's Ctrl, for the app's shortcuts, is Cmd on macOS. Vim's Ctrl is the Control key there.
APP_CTRL = Qt.KeyboardModifier.ControlModifier
VIM_CTRL = control_modifier()
TEXT = "rent = $900\nfood = $300\nrent + food"


@pytest.fixture
def vim(open_window, window_settings, tmp_path, monkeypatch, app):
    """Open the test sheet with Vim already enabled and the cursor at the start."""
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    (sheets / "Sheet.txt").touch()
    (sheets / "Untitled.txt").write_text(TEXT, encoding="utf-8")
    window_settings.setValue("vim_mode", True)
    window_settings.setValue("last_sheet", "Untitled.txt")
    window = open_window()
    monkeypatch.setattr(window, "_ask_text", lambda title, default: (default, True))
    ed = window.editor
    ed.moveCursor(ed.textCursor().MoveOperation.Start)
    ed.setFocus()
    pump(app)
    return window


def esc(widget) -> None:
    QTest.keyClick(widget, Qt.Key.Key_Escape)


def type_ukrainian(widget, text: str) -> None:
    """Key presses with Cyrillic text, as the Ukrainian layout sends them. QTest's
    keyClicks aborts the test run on anything past Latin-1."""
    for ch in text:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            event = QKeyEvent(kind, ord(ch.upper()), Qt.KeyboardModifier.NoModifier, ch)
            QApplication.sendEvent(widget, event)


def test_off_by_default(window) -> None:
    assert window.settings.vim_mode is False
    assert not window.editor.vim_on()
    assert window.editor.vim is None  # side-vim isn't even attached
    assert window.vim_mode_label.isHidden()
    assert window.vim_command_bar is None


def test_mode_and_pending_keys_in_the_status_bar(vim, app) -> None:
    ed, mode, pending = vim.editor, vim.vim_mode_label, vim.vim_pending_label
    bar = vim.statusBar()
    assert mode.isHidden()  # Normal mode shows nothing, as in vim
    QTest.keyClicks(ed, "i")
    assert mode.text() == "-- INSERT --" and mode.isVisible()
    pump(app)
    assert mode.mapTo(bar, QPoint()).x() < vim.total_label.mapTo(bar, QPoint()).x()
    esc(ed)
    assert mode.isHidden()
    QTest.keyClicks(ed, "V")
    assert mode.text() == "-- VISUAL LINE --"
    esc(ed)
    QTest.keyClicks(ed, "2d")
    assert pending.text() == "2d" and pending.isVisible()
    pump(app)
    pending_x = pending.mapTo(bar, QPoint()).x()
    rates_x = vim.rates_label.mapTo(bar, QPoint()).x()
    assert bar.width() // 2 < pending_x < rates_x
    esc(ed)
    assert pending.isHidden()


def test_normal_mode_types_nothing_and_edits_like_vim(vim) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "xyz")
    assert ed.toPlainText() == TEXT[1:]
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == TEXT


def command(window, source, text: str) -> None:
    source.setFocus()
    QTest.keyClicks(source, ":")
    field = window.vim_command_bar.field
    assert field.hasFocus()
    QTest.keyClicks(field, text)
    QTest.keyClick(field, Qt.Key.Key_Return)


def test_write_command_saves_and_autosave_still_works(vim, app) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed, path = vim.editor, vim.current[1]
    ed.setPlainText("first edit")
    assert vim._save_timer.isActive()
    command(vim, ed, "w")
    assert vim.store.read(path) == "first edit"
    assert not vim._save_timer.isActive()
    assert vim.message_label.isVisible()
    assert vim.message_label.text() == "Saved"
    vim._hide_message()
    ed.setPlainText("second edit")
    assert vim._save_timer.isActive()
    vim._save_timer.timeout.emit()
    assert vim.store.read(path) == "second edit"
    assert not vim.message_label.isVisible()


def test_command_line_appears_in_status_bar_without_moving_total(vim, app) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed, bar = vim.editor, vim.statusBar()
    ed.setFocus()
    QTest.keyClicks(ed, "i")
    pump(app)
    mode_x = vim.vim_mode_label.mapTo(bar, QPoint()).x()
    esc(ed)
    total_x = off_centre(vim.total_label, app)
    height = bar.height()
    assert vim.vim_command_bar is None
    QTest.keyClicks(ed, ":")
    pump(app)
    command_bar = vim.vim_command_bar
    assert command_bar.isVisible()
    assert bar.isAncestorOf(command_bar)
    assert command_bar.mapTo(bar, QPoint()).x() == mode_x
    assert off_centre(vim.total_label, app) == total_x
    assert bar.height() == height
    esc(command_bar.field)
    assert ed.hasFocus()
    QTest.keyClicks(ed, "i")
    vim.sidebar.tree.setFocus()
    QTest.keyClicks(vim.sidebar.tree, ":")
    pump(app)
    assert vim.vim_mode_label.isHidden()
    assert command_bar.mapTo(bar, QPoint()).x() == mode_x
    esc(command_bar.field)
    assert vim.sidebar.tree.hasFocus()
    assert vim.vim_mode_label.isVisible()


@pytest.mark.parametrize("name", ["q", "wq"])
def test_quit_commands_save_and_close(vim, name) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    path = vim.current[1]
    vim.editor.setPlainText("last edit")
    command(vim, vim.editor, name)
    assert vim.store.read(path) == "last edit"
    assert not vim.isVisible()


@pytest.mark.parametrize("name", ["q", "wq"])
def test_quit_commands_keep_conflicting_edits_open(vim, name) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    path = vim.current[1]
    vim.editor.setPlainText("my edit")
    vim.store.write(path, "external edit")
    command(vim, vim.editor, name)
    assert vim.isVisible()
    assert vim.store.read(path) == "external edit"
    assert vim.editor.toPlainText() == "my edit"
    assert vim._sheet_conflict is not None


def test_command_line_works_from_sidebar_and_returns_focus(vim) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    vim.editor.setPlainText("from sidebar")
    command(vim, vim.sidebar.tree, "w")
    assert vim.store.read(vim.current[1]) == "from sidebar"
    assert vim.sidebar.tree.hasFocus()


def test_unknown_command_and_arguments_do_not_close(vim) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    command(vim, vim.editor, "q extra")
    assert vim.isVisible()
    assert vim.message_label.text() == vim.t("vim_no_arguments")
    command(vim, vim.editor, "unknown")
    assert vim.message_label.text() == vim.t("vim_unknown_command", command="unknown")


def test_k_shows_invalid_number_hint_in_normal_mode(vim, monkeypatch) -> None:
    ed = vim.editor
    ed.setPlainText("100 100 1")
    ed.recalculate()
    ed.moveCursor(ed.textCursor().MoveOperation.Start)
    hint = "Use 1,234.56. Group digits in threes or leave them ungrouped."
    assert ed.hint_at(ed.cursorRect().center()) == hint
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda _pos, text, *_args: shown.append(text))
    QTest.keyClicks(ed, "K")
    assert shown == [hint]


def test_k_still_types_in_insert_mode_and_after_replace(vim) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "rK")
    assert ed.toPlainText().startswith("Kent")
    QTest.keyClicks(ed, "iK")
    assert ed.toPlainText().startswith("KKent")


@pytest.mark.parametrize(
    ("language", "source", "message"),
    [("en", "2026-19-18", "no such date"), ("uk", "10 / 0", "Ділення на нуль.")],
)
def test_k_shows_calculation_error(vim, monkeypatch, language, source, message) -> None:
    vim.set_language(language)
    ed = vim.editor
    ed.setPlainText(source)
    ed.recalculate()
    ed.moveCursor(ed.textCursor().MoveOperation.Start)
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda _pos, text, *_args: shown.append(text))
    QTest.keyClicks(ed, "K")
    assert shown == [message]


def test_k_again_hides_the_message(vim, monkeypatch) -> None:
    ed = vim.editor
    ed.setPlainText("100 100 1")
    ed.recalculate()
    ed.moveCursor(ed.textCursor().MoveOperation.Start)
    shown = []
    hidden = []
    monkeypatch.setattr(QToolTip, "showText", lambda _pos, text, *_args: shown.append(text))
    monkeypatch.setattr(QToolTip, "isVisible", lambda: bool(shown) and not hidden)
    monkeypatch.setattr(QToolTip, "text", lambda: shown[-1] if shown else "")
    monkeypatch.setattr(QToolTip, "hideText", lambda: hidden.append(True))
    QTest.keyClicks(ed, "KK")
    assert shown == ["Use 1,234.56. Group digits in threes or leave them ungrouped."]
    assert hidden == [True]


def test_cursor_hint_stays_until_toggled_or_moving(vim, app, monkeypatch) -> None:
    ed = vim.editor
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed.setFocus()
    ed.setPlainText("// before\n100 100 1\n// after")
    ed.recalculate()
    ed.moveCursor(ed.textCursor().MoveOperation.Start)

    tooltip = ""

    def show(_pos, text, *_args):
        nonlocal tooltip
        tooltip = text

    def hide():
        nonlocal tooltip
        tooltip = ""

    monkeypatch.setattr(QToolTip, "showText", show)
    monkeypatch.setattr(QToolTip, "hideText", hide)
    monkeypatch.setattr(QToolTip, "text", lambda: tooltip)
    monkeypatch.setattr(QToolTip, "isVisible", lambda: bool(tooltip))
    QTest.keyClicks(ed, "lj")
    pump(app)
    assert tooltip == ""

    hint = "Use 1,234.56. Group digits in threes or leave them ungrouped."
    QTest.keyClicks(ed, "K")
    assert tooltip == hint
    QTest.keyClicks(ed, "K")
    assert tooltip == ""

    for motion, back in (("h", "l"), ("l", "h"), ("j", "k"), ("k", "j")):
        QTest.keyClicks(ed, "K")
        assert tooltip == hint
        QTest.keyClicks(ed, motion)
        assert tooltip == ""
        QTest.keyClicks(ed, back)


class MacTooltipKeys(QObject):
    """On macOS, Qt closes the tooltip at once when any key but a modifier goes down or
    up (QTipLabel::eventFilter in qtooltip.cpp). Like Qt's, this filter is on the app,
    so it runs before the editor's."""

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and not (
            Qt.Key.Key_Shift <= event.key() <= Qt.Key.Key_ScrollLock
        ):
            for widget in QApplication.topLevelWidgets():
                if widget.objectName() == "qtooltip_label":
                    widget.close()
                    widget.deleteLater()
        return False


def send_k(ed, kind: QEvent.Type, repeat: bool) -> None:
    shift = Qt.KeyboardModifier.ShiftModifier
    QApplication.sendEvent(ed, QKeyEvent(kind, Qt.Key.Key_K, shift, "K", repeat))


def k_down(ed, repeat: bool = False) -> None:
    """Shift+K going down, as Qt sends it: ShortcutOverride, then KeyPress."""
    send_k(ed, QEvent.Type.ShortcutOverride, repeat)
    send_k(ed, QEvent.Type.KeyPress, repeat)


def k_up(ed, repeat: bool = False) -> None:
    send_k(ed, QEvent.Type.KeyRelease, repeat)


@pytest.mark.parametrize("mac", [False, True], ids=["linux", "macos"])
def test_k_hint_stays_after_k_comes_up(vim, app, mac) -> None:
    ed = vim.editor
    ed.setPlainText("100 100 1\n200 200 2")
    ed.recalculate()
    ed.moveCursor(ed.textCursor().MoveOperation.Start)
    hint = "Use 1,234.56. Group digits in threes or leave them ungrouped."
    rule = MacTooltipKeys()
    if mac:
        app.installEventFilter(rule)

    def shown() -> str:
        pump(app)
        return visible_tooltip()

    def wait_hidden() -> None:
        # QToolTip.hideText closes the tooltip after 300 ms. The macOS rule closes it at once.
        wait_for(app, lambda: not QToolTip.isVisible())

    try:
        QTest.keyClicks(ed, "K")
        assert shown() == hint
        QTest.keyClicks(ed, "K")
        wait_hidden()
        assert shown() == ""

        # Holding K down toggles the hint once, when K comes up
        k_down(ed)
        assert shown() == ""
        for _ in range(3):
            if not mac:  # X11 repeats the release too
                k_up(ed, repeat=True)
            k_down(ed, repeat=True)
        k_up(ed)
        assert shown() == hint
        QTest.keyClicks(ed, "K")
        wait_hidden()

        # Another key pressed while K is down cancels K
        k_down(ed)
        QTest.keyClicks(ed, "j")
        k_up(ed)
        assert ed.textCursor().blockNumber() == 1
        assert shown() == ""
    finally:
        app.removeEventFilter(rule)
        QToolTip.hideText()
        wait_hidden()


@pytest.mark.parametrize("interruption", ["focus", "disable_vim", "shortcut"])
def test_interrupted_k_does_not_show_a_hint(vim, app, monkeypatch, interruption) -> None:
    ed = vim.editor
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed.setFocus()
    hints = []
    monkeypatch.setattr(QToolTip, "showText", lambda _pos, text, *_args: hints.append(text))

    k_down(ed)
    if interruption == "focus":
        vim.sidebar.tree.setFocus()
        assert vim.sidebar.tree.hasFocus()
        ed.setFocus()
        assert ed.hasFocus()
    elif interruption == "disable_vim":
        ed.set_vim(False)
        assert not ed.vim_on()
    else:
        refresh = vim._actions["refresh_rates"]
        fired = []
        refresh.triggered.connect(lambda: fired.append(True))
        QTest.keySequence(ed, refresh.shortcut())
        assert fired == [True]
    k_up(ed)
    assert hints == []


def test_cursor_motion_keeps_the_results_hover_tooltip(vim, app, monkeypatch) -> None:
    ed, results = vim.editor, vim.editor.results
    QTest.keyClicks(ed, "K")
    assert QToolTip.text() == "$900.00"
    try:
        pos = QPoint(results.width() // 2, ed.cursorRect().center().y())
        QTest.mouseMove(results, pos - QPoint(1, 0))
        QTest.mouseMove(results, pos)
        assert results.toolTip() == "$900.00"
        hover = QHelpEvent(QEvent.Type.ToolTip, pos, results.mapToGlobal(pos))
        QApplication.sendEvent(results, hover)
        hide_requests = []
        with monkeypatch.context() as observe:
            observe.setattr(QToolTip, "hideText", lambda: hide_requests.append(True))
            ed.moveCursor(ed.textCursor().MoveOperation.Down)
            pump(app)
            assert hide_requests == []
            assert QToolTip.isVisible() and QToolTip.text() == "$900.00"
    finally:
        QToolTip.hideText()
        pump(app)


def test_yank_uses_the_system_clipboard(vim) -> None:
    QTest.keyClicks(vim.editor, "yy")
    assert QGuiApplication.clipboard().text() == "rent = $900\n"


def test_esc_closes_autocomplete_before_leaving_insert(vim, app) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "Go")
    QTest.keyClicks(ed, "re")
    pump(app)
    popup = ed._completer.popup()
    assert popup.isVisible()
    esc(popup)  # keys go to the popup while it's open
    assert not popup.isVisible()
    assert ed.vim.mode is Mode.INSERT
    esc(ed)
    assert ed.vim.mode is Mode.NORMAL


def test_slash_searches_and_enter_goes_back_to_the_sheet(vim, app) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClicks(ed, "/")
    assert bar.isVisible() and bar.field.hasFocus()
    QTest.keyClicks(bar.field, "rent")
    QTest.keyClick(bar.field, Qt.Key.Key_Return)
    assert not bar.isVisible()
    assert ed.hasFocus()
    cur = ed.textCursor()
    assert not cur.hasSelection()
    assert cur.position() == TEXT.index("rent + food")  # the next one after the cursor
    QTest.keyClicks(ed, "n")  # goes round to the first
    assert ed.textCursor().position() == 0
    QTest.keyClicks(ed, "N")
    assert ed.textCursor().position() == TEXT.index("rent + food")


def test_question_mark_searches_backward(vim) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClicks(ed, "G")
    QTest.keyClicks(ed, "?")
    QTest.keyClicks(bar.field, "food")
    QTest.keyClick(bar.field, Qt.Key.Key_Return)
    assert ed.textCursor().position() == TEXT.index("food")
    QTest.keyClicks(ed, "n")  # n keeps going backward
    assert ed.textCursor().position() == TEXT.rindex("food")


def test_esc_in_the_find_bar_puts_the_cursor_back(vim, app) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClicks(ed, "j")
    start = ed.textCursor().position()
    QTest.keyClicks(ed, "/")
    QTest.keyClicks(bar.field, "rent")
    pump(app)
    assert ed.textCursor().position() != start  # the live search moved it
    esc(bar.field)
    assert not bar.isVisible()
    assert ed.textCursor().position() == start
    assert not ed.textCursor().hasSelection()
    assert ed.vim.mode is Mode.NORMAL


def test_ctrl_f_is_vims_in_normal_mode_and_find_in_insert(vim, app) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClick(ed, Qt.Key.Key_F, VIM_CTRL)
    assert not bar.isVisible()  # page down, as in vim
    QTest.keyClicks(ed, "ggi")
    QTest.keyClick(ed, Qt.Key.Key_F, APP_CTRL)
    assert bar.isVisible()
    QTest.keyClicks(bar.field, "food")
    QTest.keyClick(bar.field, Qt.Key.Key_Return)
    assert ed.vim.mode is Mode.NORMAL  # Enter goes back to Normal mode
    assert ed.textCursor().position() == TEXT.index("food")
    assert ed.toPlainText() == TEXT


def test_calculon_commands_still_work_in_normal_mode(vim, app) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "G$")
    vim.activateWindow()
    QTest.keyClick(ed, Qt.Key.Key_T, APP_CTRL)  # insert total
    assert "total" in ed.toPlainText()
    assert ed.vim.mode is Mode.NORMAL


def test_ctrl_slash_comments_visual_lines(vim) -> None:
    ed = vim.editor
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    QTest.keyClicks(ed, "Vj")
    QTest.keyClick(ed, Qt.Key.Key_Slash, APP_CTRL)
    assert ed.toPlainText() == "// rent = $900\n// food = $300\nrent + food"


def test_delete_to_line_edge_only_types_in_insert_mode(vim) -> None:
    ed = vim.editor
    edge = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    QTest.keyClicks(ed, "$")
    QTest.keyClick(ed, Qt.Key.Key_Backspace, edge)
    assert ed.toPlainText() == TEXT
    QTest.keyClicks(ed, "A")
    QTest.keyClick(ed, Qt.Key.Key_Backspace, edge)
    assert ed.toPlainText() == TEXT.replace("rent = $900", "", 1)


@pytest.mark.parametrize(
    ("key", "after_second_press"),
    [(Qt.Key.Key_W, "keep \nnext"), (Qt.Key.Key_U, "\nnext")],
)
def test_insert_deletion_stops_once_at_the_start_of_insert(vim, key, after_second_press) -> None:
    ed = vim.editor
    ed.setPlainText("keep prefix\nnext")
    QTest.keyClicks(ed, "A123")
    QTest.keyClick(ed, key, VIM_CTRL)
    assert ed.toPlainText() == "keep prefix\nnext"
    assert ed.vim.mode is Mode.INSERT
    QTest.keyClick(ed, key, VIM_CTRL)
    assert ed.toPlainText() == after_second_press
    esc(ed)
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == "keep prefix\nnext"


def test_ctrl_w_deletes_vim_words_in_insert_mode(vim) -> None:
    ed = vim.editor
    ed.setPlainText("keep👩‍🔧::  ")
    QTest.keyClicks(ed, "A")
    QTest.keyClick(ed, Qt.Key.Key_W, VIM_CTRL)
    assert ed.toPlainText() == "keep👩‍🔧"
    QTest.keyClick(ed, Qt.Key.Key_W, VIM_CTRL)
    assert ed.toPlainText() == "keep"


def test_ctrl_w_deletes_the_prefix_when_autocomplete_is_open(vim, app) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "Gore")
    pump(app)
    popup = ed._completer.popup()
    assert popup.isVisible()
    QTest.keyClick(popup, Qt.Key.Key_W, VIM_CTRL)
    assert not popup.isVisible()
    assert ed.toPlainText() == TEXT + "\n"


def test_ctrl_u_stops_where_typing_resumed_after_cursor_movement(vim) -> None:
    ed = vim.editor
    ed.setPlainText("left right")
    QTest.keyClicks(ed, "AX")
    QTest.keyClick(ed, Qt.Key.Key_Left)
    QTest.keyClick(ed, Qt.Key.Key_Left)
    QTest.keyClicks(ed, "123")
    assert ed.toPlainText() == "left righ123tX"
    QTest.keyClick(ed, Qt.Key.Key_U, VIM_CTRL)
    assert ed.toPlainText() == "left rightX"


@pytest.mark.parametrize("key", [Qt.Key.Key_W, Qt.Key.Key_U])
def test_insert_deletion_at_the_start_of_a_line_joins_lines(vim, key) -> None:
    ed = vim.editor
    ed.setPlainText("above\nbelow")
    QTest.keyClicks(ed, "j0i")
    QTest.keyClick(ed, key, VIM_CTRL)
    assert ed.toPlainText() == "abovebelow"


def test_every_sheet_opens_in_normal_mode(vim) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "i")
    vim.new_sheet("")
    assert ed.vim.mode is Mode.NORMAL
    assert vim.vim_mode_label.isHidden()
    QTest.keyClicks(ed, "i")
    vim.open_help()
    assert ed.vim.mode is Mode.NORMAL


def test_ctrl_o_and_ctrl_i_move_through_opened_sheets(vim) -> None:
    ed = vim.editor
    first = vim.current[1]
    second = vim.store.create_sheet(name="Second", text="next sheet")
    third = vim.store.create_sheet(name="Third", text="another sheet")
    QTest.keyClicks(ed, "lll")
    vim.open_sheet(second)
    QTest.keyClicks(ed, "ll")
    vim.open_sheet(third)

    QTest.keyClick(ed, Qt.Key.Key_O, VIM_CTRL)
    assert vim.current == ("sheet", second)
    assert ed.textCursor().position() == 2
    QTest.keyClick(ed, Qt.Key.Key_O, VIM_CTRL)
    assert vim.current == ("sheet", first)
    assert ed.textCursor().position() == 3
    QTest.keyClick(ed, Qt.Key.Key_I, VIM_CTRL)
    assert vim.current == ("sheet", second)
    QTest.keyClick(ed, Qt.Key.Key_I, VIM_CTRL)
    assert vim.current == ("sheet", third)
    QTest.keyClick(ed, Qt.Key.Key_O, VIM_CTRL)
    vim.open_sheet(first)
    QTest.keyClick(ed, Qt.Key.Key_I, VIM_CTRL)
    assert vim.current == ("sheet", first)


def test_gt_and_gT_navigate_tabs_in_normal_mode(vim) -> None:
    ed = vim.editor
    vim.new_note()
    vim.new_note()
    QTest.keyClicks(ed, "igt gT.")
    esc(ed)
    assert ed.vim.mode is Mode.NORMAL
    assert ed.toPlainText() == "gt gT."
    QTest.keyClicks(ed, "gt")
    assert vim.tabs.currentIndex() == 0
    QTest.keyClicks(ed, "Ggg")
    assert ed.textCursor().blockNumber() == 0
    QTest.keyClicks(ed, "gT")
    assert ed.toPlainText() == "gt gT."
    for keys, index in (("1gt", 0), ("3gt", 2), ("2gt", 1), ("2gT", 2), ("4gt", 2)):
        QTest.keyClicks(ed, keys)
        assert vim.tabs.currentIndex() == index, keys
    assert vim.vim_pending_label.isHidden()


def test_help_sheet_allows_movement_but_no_edits(vim) -> None:
    vim.open_help()
    ed = vim.editor
    before = ed.toPlainText()
    QTest.keyClicks(ed, "jwxddrX~i")
    assert ed.toPlainText() == before
    assert ed.textCursor().position() > 0


@pytest.mark.parametrize("start", ["i", "2d"])  # in Insert mode, or with keys pending
def test_turning_it_off_gives_the_plain_editor_back(vim, start) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, start)
    vim.settings.vim_mode = False
    vim.apply_settings()
    assert not ed.vim_on()
    assert vim.vim_mode_label.isHidden()
    assert vim.vim_pending_label.isHidden()
    QTest.keyClicks(ed, "x")
    assert ed.toPlainText() == "x" + TEXT


def test_refresh_rates_key_in_vim_panes(vim, app) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    fired = []
    refresh = vim._actions["refresh_rates"]
    refresh.triggered.connect(lambda: fired.append(QApplication.focusWidget()))
    panes = [vim.editor, vim.editor.results, vim.sidebar.tree]
    for pane in panes:
        pane.setFocus()
        pump(app)
        assert pane.hasFocus()
        QTest.keySequence(pane, refresh.shortcut())
        pump(app)
    assert fired == panes
    fired.clear()

    ed = vim.editor
    ed.setFocus()
    QTest.keyClicks(ed, "x")
    assert ed.toPlainText() == TEXT[1:]
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == TEXT
    QTest.keyClick(ed, Qt.Key.Key_R, VIM_CTRL)
    assert ed.toPlainText() == TEXT[1:]
    assert fired == []


@pytest.mark.parametrize(
    "action_key", ["refresh_rates", "copy_result", "toggle_line_numbers", "toggle_spelling"]
)
def test_app_shortcuts_dismiss_cursor_hint(vim, app, action_key) -> None:
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed = vim.editor
    ed.setFocus()
    if action_key == "toggle_spelling":
        vim.settings.spell_check = True  # Turn spelling off to skip dictionary discovery.
    action = vim._actions[action_key]
    fired = []
    action.triggered.connect(lambda: fired.append(True))

    try:
        QTest.keyClicks(ed, "K")
        assert visible_tooltip() == "$900.00"
        QTest.keySequence(ed, action.shortcut())
        assert fired == [True]
        wait_for(app, lambda: not QToolTip.isVisible())
    finally:
        QToolTip.hideText()
        wait_for(app, lambda: not QToolTip.isVisible())


def test_shortcuts_window_lists_vim_keys_only_when_on(vim) -> None:
    rows = ShortcutsDialog(vim.menuBar(), vim.t, vim, vim=True).rows()
    headings = [text for text, keys in rows if not keys]
    assert headings[0] == "General keys"
    assert headings[headings.index("Vim keys") :] == [
        "Vim keys",
        "Moving",
        "Editing",
        "Insert and Visual modes",
        "Hints and spelling",
        "Sheets and panes",
        "Sheet list and answers",
    ]
    rows = dict(rows)
    assert rows["Move"].startswith("h j k l")
    assert rows["Next or previous tab"] == "gt, gT"
    assert rows["Back to Normal mode"] == f"Esc, {ctrl('[')}"
    assert rows["Delete the previous word in Insert mode"] == ctrl("W")
    assert rows["Delete back to where typing started in Insert mode"] == ctrl("U")
    rows = dict(ShortcutsDialog(vim.menuBar(), vim.t, vim).rows())
    assert "Vim keys" not in rows
    assert "General keys" not in rows  # no part titles with only one part


@pytest.mark.parametrize("language", ["en", "uk"])
def test_shortcuts_window_fits_every_row(vim, app, language) -> None:
    vim.settings.language = language
    vim.apply_settings()
    dlg = ShortcutsDialog(vim.menuBar(), vim.t, vim, vim=True)
    dlg.show()
    pump(app)
    tree = dlg.tree
    assert tree.columnWidth(0) >= tree.sizeHintForColumn(0)  # no text cut short
    dlg.close()


def test_settings_switch(window) -> None:
    dlg = SettingsDialog(window.settings, window.t, window)
    assert not dlg.vim_mode.isChecked()
    dlg.vim_mode.setChecked(True)
    assert dlg.result_settings().vim_mode is True


def test_every_vim_text_is_translated(window) -> None:
    from calculon.translations import en, uk

    names = [k for k in en.T if k.startswith(("vim_", "shortcuts_vim", "hint_vim"))]
    assert len(names) > 10
    assert [k for k in names if k not in uk.T] == []


def test_switching_sheets_closes_the_search(vim, app) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClicks(ed, "/")
    QTest.keyClicks(bar.field, "food")
    pump(app)
    vim.new_sheet("")
    pump(app)
    assert not bar.isVisible()
    assert ed.find_matches() == []
    assert ed.toPlainText() == ""  # the new sheet, untouched


def test_esc_never_brings_back_a_cursor_from_another_sheet(vim, app) -> None:
    ed, bar = vim.editor, vim.find_bar
    QTest.keyClicks(ed, "/")
    QTest.keyClicks(bar.field, "food")
    vim.settings.vim_mode = False  # without vim mode the bar stays open on a new sheet
    vim.apply_settings()
    vim.new_sheet("")
    vim.settings.vim_mode = True
    vim.apply_settings()
    assert bar.isVisible()
    esc(bar.field)
    assert ed.textCursor().document() is ed.document()
    assert ed.toPlainText() == ""


@pytest.mark.parametrize("repeats", [1, 3])
def test_the_total_stays_put_as_vim_labels_come_and_go(vim, app, repeats: int) -> None:
    ed = vim.editor
    vim.rates_label.setText("Rates from a very long time ago, click to refresh " * repeats)
    ed.recalculate()
    assert vim.total_label.text()
    where = off_centre(vim.total_label, app)
    assert abs(where) <= 2
    QTest.keyClicks(ed, "i")  # -- INSERT -- at the left
    assert off_centre(vim.total_label, app) == where
    esc(ed)
    QTest.keyClicks(ed, "2d")  # pending keys at the right
    assert off_centre(vim.total_label, app) == where
    esc(ed)
    assert off_centre(vim.total_label, app) == where


def test_a_message_leaves_the_vim_mode_alone(vim, app) -> None:
    QTest.keyClicks(vim.editor, "i")
    vim._copy_total()
    pump(app)
    assert vim.message_label.isVisible()
    assert vim.vim_mode_label.isVisible() and vim.vim_mode_label.text() == "-- INSERT --"


def test_every_shortcut_row_has_an_icon(vim) -> None:
    tree = ShortcutsDialog(vim.menuBar(), vim.t, vim, vim=True).tree
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    rows = [it for it in items if it.text(1)]  # section headings have no keys
    assert [it.text(0) for it in rows if it.icon(0).isNull()] == []


def ctrl_w(widget, key: str) -> None:
    """Press Ctrl+W, then key. A keyboard sends a control character with Ctrl+W, but QTest
    would send a "w", and an editor types it when Ctrl is the Control key, as on macOS."""
    QTest.sendKeyEvent(QTest.KeyAction.Click, widget, Qt.Key.Key_W, "\x17", VIM_CTRL)
    QTest.keyClicks(widget, key)


@pytest.mark.parametrize("directory", [False, True])
def test_sidebar_highlight_follows_keyboard_focus(vim, app, directory) -> None:
    store, tree, ed = vim.store, vim.sidebar.tree, vim.editor
    store.create_directory("", "Work")
    store.create_sheet("", "Plans", "1")
    vim.sidebar.rebuild()
    item = tree.findItems("Work" if directory else "Plans", Qt.MatchFlag.MatchRecursive)[0]
    tree.setCurrentItem(item)
    tree.scrollToItem(item)
    vim.activateWindow()
    tree.setFocus()
    pump(app)
    y = tree.visualItemRect(item).center().y()
    highlight = tree.palette().highlight().color()
    assert tree.viewport().grab().toImage().pixelColor(6, y) == highlight
    ctrl_w(tree, "l")
    pump(app)
    assert app.focusWidget() is ed
    assert tree.currentItem() is item
    assert tree.viewport().grab().toImage().pixelColor(6, y) != highlight
    ctrl_w(ed, "h")
    pump(app)
    assert tree.currentItem() is item
    assert tree.viewport().grab().toImage().pixelColor(6, y) == highlight


def test_ctrl_w_moves_between_the_list_the_sheet_and_the_answers(vim, app) -> None:
    ed, tree, results = vim.editor, vim.sidebar.tree, vim.editor.results
    pending = vim.vim_pending_label
    vim.activateWindow()
    QTest.keyClick(ed, Qt.Key.Key_W, VIM_CTRL)
    assert pending.text() == "^W"  # waits for the next key, as in vim
    QTest.keyClicks(ed, "h")
    assert pending.isHidden()
    assert app.focusWidget() is tree
    ctrl_w(tree, "h")  # nothing further left
    assert app.focusWidget() is tree
    ctrl_w(tree, "l")
    assert app.focusWidget() is ed
    ctrl_w(ed, "l")
    assert app.focusWidget() is results
    ctrl_w(results, "l")  # nothing further right
    assert app.focusWidget() is results
    ctrl_w(results, "h")
    assert app.focusWidget() is ed
    assert ed.toPlainText() == TEXT
    assert ed.textCursor().position() == 0  # h and l went to Ctrl+W, not the cursor


def test_ctrl_w_from_an_unsaved_note(vim, app) -> None:
    ed, tree = vim.editor, vim.sidebar.tree
    vim.store.pin("Sheet.txt")
    vim.sidebar.rebuild()
    original = vim.current
    row = vim.sidebar._find("pinned", "Sheet.txt")
    tree.setCurrentItem(row)
    vim.new_note()
    note = vim.current
    QTest.keyClicks(ed, "idraft")
    esc(ed)
    assert not tree.selectedItems()
    ctrl_w(ed, "h")
    assert app.focusWidget() is tree
    assert tree.selectedItems() == [row]
    assert vim.current == note
    QTest.keyClicks(tree, "j")
    assert tree.currentItem() is vim.sidebar._find("section", "")
    ctrl_w(tree, "j")
    assert vim.current == note
    QTest.keyClick(tree, Qt.Key.Key_Tab, VIM_CTRL)
    assert app.focusWidget() is ed
    assert vim.current == original
    ctrl_w(ed, "k")
    assert vim.current == original
    QTest.keyClick(ed, Qt.Key.Key_Tab, VIM_CTRL | Qt.KeyboardModifier.ShiftModifier)
    assert vim.current == note
    assert ed.toPlainText() == "draft"


def test_ctrl_w_from_a_restored_note_starts_on_the_first_pin(vim, open_window, app) -> None:
    vim.store.pin("Sheet.txt")
    vim.new_note()
    vim.editor.insertPlainText("draft")
    assert vim.close()
    restored = open_window()
    pump(app)
    tree = restored.sidebar.tree
    ctrl_w(restored.editor, "h")
    assert tree.selectedItems() == [restored.sidebar._find("pinned", "Sheet.txt")]
    assert restored.editor.toPlainText() == "draft"


def test_leaving_the_list_drops_a_ctrl_w(vim, app) -> None:
    ed, tree, pending = vim.editor, vim.sidebar.tree, vim.vim_pending_label
    vim.activateWindow()
    ctrl_w(ed, "h")
    QTest.keyClick(tree, Qt.Key.Key_W, VIM_CTRL)
    assert pending.text() == "^W"
    ed.setFocus()
    pump(app)
    assert pending.isHidden()
    tree.setFocus()
    pump(app)
    QTest.keyClicks(tree, "l")  # no Ctrl+W waiting: l doesn't jump
    assert app.focusWidget() is tree


def test_turning_vim_off_in_the_answers_goes_back_to_the_sheet(vim, app) -> None:
    ed = vim.editor
    vim.activateWindow()
    ctrl_w(ed, "l")
    assert app.focusWidget() is ed.results
    vim.settings.vim_mode = False
    vim.apply_settings()
    assert app.focusWidget() is ed
    QTest.mouseClick(ed.results, Qt.MouseButton.LeftButton, pos=ed.results.rect().center())
    assert app.focusWidget() is ed.results
    vim.set_language("uk")
    assert app.focusWidget() is ed.results


def test_ctrl_w_ctrl_l_isnt_the_insert_reference_shortcut(vim, app) -> None:
    ed, tree = vim.editor, vim.sidebar.tree
    vim.activateWindow()
    QTest.keyClick(ed, Qt.Key.Key_W, VIM_CTRL)
    QTest.keyClick(ed, Qt.Key.Key_H, VIM_CTRL)
    assert app.focusWidget() is tree
    QTest.keyClick(tree, Qt.Key.Key_W, VIM_CTRL)
    QTest.keyClick(tree, Qt.Key.Key_L, VIM_CTRL)
    assert app.focusWidget() is ed
    assert ed.toPlainText() == TEXT


def test_ctrl_w_h_stays_put_while_the_sidebar_is_hidden(vim, app) -> None:
    ed = vim.editor
    vim.set_sidebar_visible(False)
    ctrl_w(ed, "h")
    assert app.focusWidget() is ed
    assert ed.textCursor().position() == 0


def test_tab_selects_the_first_sheet_search_result_for_vim_navigation(vim) -> None:
    first = vim.store.create_sheet("", "Flight plan", "17")
    second = vim.store.create_sheet("", "Return flight", "25")
    vim.sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    search, tree = vim.sidebar.search, vim.sidebar.tree
    for opened in (vim.current[1], second):
        vim.open_sheet(opened, focus=True)
        QTest.keyClick(vim.editor, Qt.Key.Key_P, APP_CTRL)
        assert search.hasFocus()
        QTest.keyClicks(search, "flight")
        selected_before_tab = tree.topLevelItem(1) if opened == second else None
        assert tree.currentItem() is selected_before_tab
        QTest.keyClick(search, Qt.Key.Key_Tab)
        assert tree.hasFocus()
        assert tree.currentItem() is tree.topLevelItem(0)
        assert tree.currentItem().isSelected()
        QTest.keyClick(tree, Qt.Key.Key_Return)
        assert vim.current == ("sheet", first)
        assert vim.editor.hasFocus()
        search.clear()


def test_ctrl_w_is_typing_in_insert_mode(vim, app) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "i")
    ctrl_w(ed, "h")
    assert app.focusWidget() is ed
    assert ed.vim.mode is Mode.INSERT
    assert ed.toPlainText().startswith("h")


def test_j_k_and_enter_in_the_sheet_list(vim, app) -> None:
    store, sidebar, ed = vim.store, vim.sidebar, vim.editor
    store.create_directory("", "Work")
    other = store.create_sheet("Work", "Plans", "1 + 1")
    sidebar.rebuild()
    pump(app)
    ctrl_w(ed, "h")
    tree = sidebar.tree
    directory = tree.findItems("Work", Qt.MatchFlag.MatchRecursive)[0]
    directory.setExpanded(False)
    tree.setCurrentItem(directory)
    QTest.keyClick(tree, Qt.Key.Key_Return)  # Enter opens a directory
    assert directory.isExpanded()
    QTest.keyClicks(tree, "j")
    assert tree.currentItem().text(0) == "Plans"
    QTest.keyClicks(tree, "k")
    assert tree.currentItem() is directory
    QTest.keyClicks(tree, "j")
    QTest.keyClick(tree, Qt.Key.Key_Return)  # Enter opens a sheet and goes to it
    assert vim.current == ("sheet", other)
    assert app.focusWidget() is ed


def test_vim_enter_folds_each_sidebar_section(vim, app) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.pin("Sheet.txt")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ctrl_w(vim.editor, "h")
    pin = sidebar._find("pinned", "Sheet.txt")
    tree.setCurrentItem(pin)
    pinned = pin.parent()
    sheets = sidebar._find("section", "")
    QTest.keyClicks(tree, "k")
    assert tree.currentItem() is pinned and pinned.isSelected()
    viewport = tree.viewport()
    y = tree.visualItemRect(pinned).center().y()
    x = viewport.width() - 10
    assert viewport.grab().toImage().pixelColor(x, y) == tree.palette().highlight().color()
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert not pinned.isExpanded() and sheets.isExpanded()
    assert tree.currentItem() is pinned and app.focusWidget() is tree

    QTest.keyClicks(tree, "j")
    assert tree.currentItem() is sheets and sheets.isSelected()
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert not sheets.isExpanded()
    sidebar.rebuild()
    sheets = sidebar._find("section", "")
    pinned = sidebar._find("section", "pinned")
    assert tree.currentItem() is sheets and not sheets.isExpanded()
    assert not pinned.isExpanded()

    sidebar.search.setText("Untitled")
    assert tree.currentItem().text(0) == "Untitled"
    sidebar.search.clear()
    sheets = sidebar._find("section", "")
    pinned = sidebar._find("section", "pinned")
    assert tree.currentItem() is sheets and not sheets.isExpanded()
    assert not pinned.isExpanded()

    QTest.keyClicks(tree, "k")
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert pinned.isExpanded() and not sheets.isExpanded()
    QTest.keyClicks(tree, "j")
    assert tree.currentItem() is pinned.child(0)
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert vim.current == ("sheet", "Sheet.txt") and app.focusWidget() is vim.editor
    assert not sheets.isExpanded()

    ctrl_w(vim.editor, "h")
    QTest.keyClicks(tree, "j")
    assert tree.currentItem() is sheets
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert sheets.isExpanded() and pinned.isExpanded()
    assert app.focusWidget() is tree


def test_sidebar_pin_show_and_rename_keys(vim, app, monkeypatch) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    shown = []
    sidebar.show_in_directory.disconnect(vim.show_in_directory)
    sidebar.show_in_directory.connect(shown.append)
    monkeypatch.setattr(vim, "_ask_text", lambda _title, _old: ("Renamed", True))
    tree.setCurrentItem(sidebar._find("sheet", "Untitled.txt"))
    QTest.keyClicks(tree, "p")
    assert vim.store.is_pinned("Untitled.txt")
    QTest.keyClicks(tree, "o")
    assert shown == ["Untitled.txt"]
    QTest.keyClicks(tree, "rn")
    assert vim.current == ("sheet", "Renamed.txt")
    assert vim.store.is_pinned("Renamed.txt")
    QTest.keyClicks(tree, "p")
    assert not vim.store.is_pinned("Renamed.txt")


def test_move_open_sheet_keeps_edits_and_undo(vim, app) -> None:
    sidebar, tree, ed = vim.sidebar, vim.sidebar.tree, vim.editor
    vim.store.create_directory("", "Work")
    vim.store.pin("Untitled.txt")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed.setPlainText("original")
    vim.save_current()
    QTest.keyClicks(ed, "iX")
    esc(ed)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("sheet", "Untitled.txt"))
    QTest.keyClicks(tree, "m")
    assert sidebar.moving and sidebar.move_notice.isVisible()
    tree.setCurrentItem(sidebar._find("directory", "Work"))
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert vim.current == ("sheet", "Work/Untitled.txt")
    assert vim.store.read("Work/Untitled.txt") == "Xoriginal"
    assert vim.store.is_pinned("Work/Untitled.txt")
    assert not sidebar.moving
    assert tree.hasFocus()
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == "original"


def test_move_can_select_root_and_escape_cancels(vim, app) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.create_directory("", "Work")
    rel = vim.store.create_sheet("Work", "Plans", "1")
    sidebar.expanded.add("Work")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("sheet", rel))
    QTest.keyClicks(tree, "m")
    root = sidebar._find("section", "")
    assert root.flags() & Qt.ItemFlag.ItemIsSelectable
    tree.setCurrentItem(root)
    esc(tree)
    assert not sidebar.moving and vim.store.path(rel).exists()
    assert root.flags() & Qt.ItemFlag.ItemIsSelectable
    assert tree.currentItem() is sidebar._find("sheet", rel)
    QTest.keyClicks(tree, "m")
    QTest.keyClicks(tree, "kk")
    assert tree.currentItem() is root
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert vim.store.read("Plans.txt") == "1"
    assert not vim.store.path(rel).exists()


def test_delete_shortcut_is_disabled_while_moving(vim) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.create_directory("", "Work")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("sheet", "Untitled.txt"))
    QTest.keyClicks(tree, "m")
    tree.setCurrentItem(sidebar._find("directory", "Work"))
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    QTest.keyClick(tree, Qt.Key.Key_F2)
    assert sidebar.moving
    assert vim.store.path("Work").is_dir()
    assert not vim.store.trashed()
    assert not sidebar.search.isEnabled()
    assert not sidebar.btn_sheet.isEnabled()
    assert not sidebar.btn_directory.isEnabled()
    sidebar._clicked(sidebar._find("sheet", "Sheet.txt"))
    assert vim.current == ("sheet", "Untitled.txt")
    esc(tree)
    assert sidebar.search.isEnabled()
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert not vim.store.path("Work").exists()
    assert vim.store.trashed() == [("Work", "Work")]


def test_move_from_pin_stays_in_sheet_tree(vim) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.pin("Untitled.txt")
    vim.store.trash(vim.store.create_sheet("", "Discard", "1"))
    sidebar.expanded.add(".trash")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    root = sidebar._find("section", "")
    tree.setCurrentItem(root)
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert not root.isExpanded()
    tree.setCurrentItem(sidebar._find("pinned", "Untitled.txt"))
    QTest.keyClicks(tree, "m")
    pinned = sidebar._find("section", "pinned")
    assert pinned.isHidden()
    assert root.isExpanded()
    assert tree.currentItem() is sidebar._find("sheet", "Untitled.txt")
    QTest.keyClicks(tree, "kk")
    assert tree.currentItem() is root
    QTest.keyClicks(tree, "jjjj")
    last_sheet = tree.currentItem()
    assert last_sheet.parent() is root
    QTest.keyClicks(tree, "j")
    assert tree.currentItem() is last_sheet
    esc(tree)
    assert not root.isExpanded()
    assert not pinned.isHidden()
    assert tree.currentItem() is pinned.child(0)
    assert not sidebar._find("help", "").isHidden()
    assert not sidebar._find("trash", "").isHidden()


def test_move_does_not_overwrite_external_changes(vim) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.create_directory("", "Work")
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    vim.editor.setPlainText("local edit")
    vim.store.write("Untitled.txt", "external edit")
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("sheet", "Untitled.txt"))
    QTest.keyClicks(tree, "m")
    tree.setCurrentItem(sidebar._find("directory", "Work"))
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert vim.store.read("Untitled.txt") == "external edit"
    assert not vim.store.path("Work/Untitled.txt").exists()
    assert vim.editor.toPlainText() == "local edit"
    assert vim._sheet_conflict is not None


def test_move_directory_keeps_open_sheet_and_history(vim) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.create_directory("", "Work")
    vim.store.create_directory("", "Archive")
    rel = vim.store.create_sheet("Work", "Plans", "1")
    vim.open_sheet(rel)
    sidebar.rebuild()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("directory", "Work"))
    QTest.keyClicks(tree, "m")
    tree.setCurrentItem(sidebar._find("directory", "Archive"))
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert vim.current == ("sheet", "Archive/Work/Plans.txt")
    assert vim.workspace.history[-1] == "Archive/Work/Plans.txt"
    assert vim.store.read("Archive/Work/Plans.txt") == "1"


def test_move_directory_into_itself_is_rejected(vim, monkeypatch) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.store.create_directory("", "Work")
    vim.store.create_directory("Work", "Child")
    sidebar.rebuild()
    warnings = []
    monkeypatch.setattr(
        "calculon.ui.main_window.QMessageBox.warning", lambda *args: warnings.append(args[-1])
    )
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("directory", "Work"))
    QTest.keyClicks(tree, "m")
    tree.setCurrentItem(sidebar._find("directory", "Work/Child"))
    QTest.keyClick(tree, Qt.Key.Key_Return)
    assert warnings
    assert vim.store.path("Work/Child").is_dir()
    assert not sidebar.moving


def test_rename_prefix_and_move_cancel_when_vim_is_disabled(vim) -> None:
    sidebar, tree = vim.sidebar, vim.sidebar.tree
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    tree.setFocus()
    tree.setCurrentItem(sidebar._find("sheet", "Untitled.txt"))
    QTest.keyClicks(tree, "r")
    assert vim.vim_pending_label.text() == "r"
    vim.settings.vim_mode = False
    vim.apply_settings()
    assert vim.vim_pending_label.isHidden()
    vim.settings.vim_mode = True
    vim.apply_settings()
    QTest.keyClicks(tree, "m")
    assert sidebar.moving
    vim.settings.vim_mode = False
    vim.apply_settings()
    assert not sidebar.moving


def test_d_in_sheet_list_uses_the_existing_delete_actions(vim, app) -> None:
    store, sidebar = vim.store, vim.sidebar
    store.create_directory("", "Work")
    store.create_sheet("", "Plans", "1")
    store.trash(store.create_sheet("", "Old", "1"))
    sidebar.rebuild()
    tree = sidebar.tree
    calls = []
    sidebar.trash.disconnect(vim.trash)
    sidebar.empty_trash.disconnect(vim.empty_trash)
    sidebar.trash.connect(lambda path: calls.append(path))
    sidebar.empty_trash.connect(lambda: calls.append("empty"))
    tree.setFocus()
    pump(app)
    items = [tree.findItems(name, Qt.MatchFlag.MatchRecursive)[0] for name in ("Plans", "Work")]
    items.append(tree.topLevelItem(tree.topLevelItemCount() - 1))
    for item in items:
        tree.setCurrentItem(item)
        QTest.keyClicks(tree, "d")
    assert calls == ["Plans.txt", "Work", "empty"]


@pytest.mark.parametrize("directory", [False, True])
def test_r_restores_selected_trash_item(vim, app, directory) -> None:
    store = vim.store
    if directory:
        store.create_directory("", "Work")
        path = store.create_sheet("Work", "Plans", "saved content")
        store.trash("Work")
        name = "Work"
    else:
        path = store.create_sheet("", "Plans", "saved content")
        store.trash(path)
        name = "Plans"
    vim.sidebar.rebuild()
    tree = vim.sidebar.tree
    tree.setCurrentItem(tree.findItems(name, Qt.MatchFlag.MatchRecursive)[0])
    tree.setFocus()
    pump(app)
    QTest.keyClicks(tree, "r")
    assert store.read(path) == "saved content"
    assert not store.trashed()


def test_j_k_and_enter_in_the_answers(vim, app) -> None:
    ed, results = vim.editor, vim.editor.results
    ed.setPlainText("rent = $900\n\n// food\nfood = $300")
    ed.recalculate()
    ctrl_w(ed, "l")
    QTest.keyClicks(results, "j")  # past the empty line and the comment
    assert ed.textCursor().position() == 0
    QTest.keyClicks(results, "j")  # no answer below: stays
    QTest.keyClicks(results, "i")  # the editor is above the selected answer
    assert results.hasFocus()
    assert vim.message_label.text() == vim.t("reference_earlier_answer")
    QGuiApplication.clipboard().setText("sentinel")
    QTest.keyClick(results, Qt.Key.Key_C, APP_CTRL | Qt.KeyboardModifier.ShiftModifier)
    assert QGuiApplication.clipboard().text() == ed.result_text(3)
    assert results.hasFocus()
    QTest.keyClick(results, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == ed.result_text(3)
    assert ed.hasFocus() and ed.textCursor().position() == 0

    ctrl_w(ed, "l")
    QTest.keyClicks(results, "j")
    QTest.keyClicks(results, "kx")  # x does nothing here, it's not the sheet
    QTest.keyClicks(results, "y")
    assert QGuiApplication.clipboard().text() == ed.result_text(0)
    assert ed.hasFocus() and ed.textCursor().position() == 0
    assert ed.toPlainText() == "rent = $900\n\n// food\nfood = $300"


def test_vim_inserts_a_reference_at_the_editor_cursor_across_the_sheet(vim, app) -> None:
    ed, results = vim.editor, vim.editor.results
    text = "5\n" + "// detail\n" * 100 + "x = + 2"
    ed.setPlainText(text)
    position = text.rindex("+")
    cursor = ed.textCursor()
    cursor.setPosition(position)
    ed.setTextCursor(cursor)
    ed.recalculate()
    pump(app)
    assert ed.firstVisibleBlock().blockNumber() > 0

    ctrl_w(ed, "l")
    QTest.keyClicks(results, "k")
    assert ed.firstVisibleBlock().blockNumber() == 0
    assert ed.textCursor().position() == position
    QTest.keyClicks(results, "i")
    assert ed.hasFocus()
    assert ed.toPlainText() == text[:position] + "line1" + text[position:]
    assert ed.viewport().rect().contains(ed.cursorRect())


def test_clicking_an_answer_returns_to_the_vim_editor(vim, app) -> None:
    ed, results = vim.editor, vim.editor.results
    ed.setPlainText("1\n2\n3\n4\n5\n6\n7")
    ed.recalculate()
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    ed.setFocus()
    assert ed.textCursor().position() == 0
    pump(app)

    block = ed.document().findBlockByNumber(6)
    geo = ed.blockBoundingGeometry(block).translated(ed.contentOffset())
    QTest.mouseClick(results, Qt.MouseButton.LeftButton, pos=QPoint(20, int(geo.center().y())))
    assert QGuiApplication.clipboard().text() == ed.result_text(6)
    assert ed.hasFocus() and ed.textCursor().position() == 0


def test_r_replaces_characters_in_the_sheet(vim, app) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "3rX")
    assert ed.toPlainText() == "XXXt = $900" + TEXT[11:]
    assert ed.textCursor().position() == 2  # on the last one, as in vim
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == TEXT
    type_ukrainian(ed, "кц")  # the Ukrainian r, and the character stays as typed
    assert ed.toPlainText() == "цent" + TEXT[4:]
    QTest.keyClicks(ed, "r")
    assert vim.vim_pending_label.text() == "r"
    esc(ed)  # Esc cancels r
    assert vim.vim_pending_label.isHidden()
    assert ed.toPlainText() == "цent" + TEXT[4:]


def test_tilde_switches_case_in_the_sheet(vim) -> None:
    ed = vim.editor
    QTest.keyClicks(ed, "3~")
    assert ed.toPlainText() == "RENt = $900" + TEXT[11:]
    assert ed.textCursor().position() == 3  # past them, as in vim
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == TEXT
    QTest.keyClicks(ed, "jv$~")
    assert ed.toPlainText() == "rent = $900\nFOOD = $300\nrent + food"
    assert ed.textCursor().position() == 12  # back at the start of the selection
    assert ed.vim.mode is Mode.NORMAL


def test_r_does_nothing_in_the_sheet_list_or_the_answers(vim, app) -> None:
    ed, tree, results = vim.editor, vim.sidebar.tree, vim.editor.results
    all_items = Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive
    names = [it.text(0) for it in tree.findItems("", all_items)]
    vim.activateWindow()
    ctrl_w(ed, "h")
    assert app.focusWidget() is tree
    QTest.keyClicks(tree, "rX~")
    type_ukrainian(tree, "кц")
    ctrl_w(tree, "l")
    ctrl_w(ed, "l")
    assert app.focusWidget() is results
    QTest.keyClicks(results, "rX~")
    type_ukrainian(results, "кц")
    assert ed.toPlainText() == TEXT
    assert vim.vim_pending_label.isHidden()
    assert [it.text(0) for it in tree.findItems("", all_items)] == names  # nothing renamed


def test_pending_r_in_the_sheet_ends_when_it_loses_the_focus(vim, app) -> None:
    ed, tree = vim.editor, vim.sidebar.tree
    vim.activateWindow()
    QTest.keyClicks(ed, "r")
    tree.setFocus()
    pump(app)
    QTest.keyClicks(tree, "X")
    ed.setFocus()
    pump(app)
    QTest.keyClicks(ed, "l")  # a motion again, not r's character
    assert ed.toPlainText() == TEXT
    assert ed.textCursor().position() == 1
    assert vim.vim_pending_label.isHidden()


def test_pane_keys_are_off_without_vim_mode(window, app) -> None:
    ed = window.editor
    window.activateWindow()
    ed.setFocus()
    pump(app)
    window.new_note()
    ctrl_w(ed, "h")
    assert window.tabs.count() == (2 if sys.platform == "darwin" else 1)
    assert app.focusWidget() is ed
    assert ed.toPlainText() == "h"  # a plain editor types the h


def test_spelling_keys(vim, app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spell = spell_window(vim, app, "pay teh rnet\n# оредна plan", tmp_path)
    ed = vim.editor
    ed.setFocus()
    menus: list[list[str]] = []

    def texts(menu) -> list[str]:
        return [act.text() for act in menu.actions()]

    monkeypatch.setattr(ed, "show_menu", lambda menu, _: menus.append(texts(menu)))

    def keys(typed: str) -> int:
        QTest.keyClicks(ed, typed)
        return ed.textCursor().position()

    assert [keys("]s"), keys("2]s"), keys("]s"), keys("[s")] == [4, 15, 4, 15]  # round past the end
    assert keys("2[s") == 4
    keys("z=")
    assert menus == [["1 the", "2 tech", "", "Add to Dictionary", "Ignore"]]
    keys("2z=")  # the second suggestion, without the menu
    assert (ed.toPlainText(), len(menus)) == ("pay tech rnet\n# оредна plan", 1)
    keys("u")
    assert ed.toPlainText() == "pay teh rnet\n# оредна plan"
    assert keys("2]szg") == 8
    assert (tmp_path / "words.txt").read_text(encoding="utf-8") == "rnet\n"
    assert keys("]szG") == 15
    assert "оредна" in spell.ignored
    assert keys("gg]s") == 4  # only teh is left
    pump(app)
    assert underlined(ed, 0) == ["teh"] and underlined(ed, 1) == []
    ed.set_spell_checker(None)
    assert keys("0]sz=") == 0  # spell check is off: nothing to find
    assert len(menus) == 1


@pytest.mark.parametrize("mnemonics", [True, False], ids=["menu shortcuts", "macOS"])
def test_z_equals_picks_a_suggestion_by_its_number(
    vim, app, tmp_path: Path, mnemonics: bool
) -> None:
    """1 to 9 pick from the z= list. macOS turns off Qt's &1 menu shortcuts."""
    spell_window(vim, app, "pay teh rent", tmp_path)
    ed = vim.editor
    ed.setFocus()
    QTest.keyClicks(ed, "]s")

    def press_two() -> None:
        menu = QApplication.activePopupWidget()
        if menu is not None:
            QTest.keyClicks(menu, "2")
            menu.close()  # when 2 didn't pick, the test then fails instead of waiting

    qt_set_sequence_auto_mnemonic(mnemonics)
    try:
        QTimer.singleShot(0, press_two)
        QTest.keyClicks(ed, "z=")
    finally:
        qt_set_sequence_auto_mnemonic(sys.platform != "darwin")  # Qt's own default
    assert ed.toPlainText() == "pay tech rent"


def test_only_insert_mode_hides_the_word_being_typed(vim, app, tmp_path: Path) -> None:
    spell_window(vim, app, "pay teh", tmp_path)
    ed = vim.editor
    ed.setFocus()
    QTest.keyClicks(ed, "$")
    pump(app)
    assert underlined(ed, 0) == ["teh"]  # Normal mode: the cursor is on it, not typing it
    QTest.keyClicks(ed, "a")
    pump(app)
    assert underlined(ed, 0) == []
    esc(ed)
    pump(app)
    assert underlined(ed, 0) == ["teh"]


def test_focus_mode_key_gets_past_vim(vim) -> None:
    """Vim keeps Ctrl+F for itself. Ctrl+Shift+F must still reach focus mode, or Normal
    mode would leave you in focus mode with the menu bar hidden."""
    keys = APP_CTRL | Qt.KeyboardModifier.ShiftModifier
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    assert vim.vim_mode_label.isHidden()  # Normal mode
    QTest.keyClick(vim.editor, Qt.Key.Key_F, keys)
    assert vim.menuBar().isHidden()
    QTest.keyClick(vim.editor, Qt.Key.Key_F, keys)
    assert not vim.menuBar().isHidden()


@pytest.mark.parametrize("selection", ["Vj", "vj", "jVk"])
def test_visual_shift_repeats_and_undoes_one_step(vim, selection):
    ed = vim.editor
    QTest.keyClicks(ed, selection)
    mode = ed.vim.mode
    QTest.keyClicks(ed, ">>")
    assert ed.toPlainText() == "        rent = $900\n        food = $300\nrent + food"
    assert ed.vim.mode == mode
    QTest.keyClicks(ed, "<")
    assert ed.toPlainText() == "    rent = $900\n    food = $300\nrent + food"
    esc(ed)
    QTest.keyClicks(ed, "u")
    assert ed.toPlainText() == "        rent = $900\n        food = $300\nrent + food"
    assert vim.save_current()
    assert vim.store.read(vim.current[1]) == ed.toPlainText()


def test_held_ctrl_w_waits_for_pane_direction(vim, app):
    ed, tree = vim.editor, vim.sidebar.tree
    for pane, key, expected in (
        (ed, Qt.Key.Key_H, tree),
        (tree, Qt.Key.Key_L, ed),
        (ed.results, Qt.Key.Key_H, ed),
    ):
        pane.setFocus()
        QTest.keyPress(pane, Qt.Key.Key_W, VIM_CTRL)
        repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_W, VIM_CTRL, "\x17", True)
        QApplication.sendEvent(pane, repeat)
        assert vim.vim_pending_label.text() == "^W"
        QTest.keyRelease(pane, Qt.Key.Key_W, VIM_CTRL)
        QTest.keyClick(pane, key)
        assert app.focusWidget() is expected
        assert vim.vim_pending_label.isHidden()


@pytest.mark.parametrize("write", ["w", "wq"])
def test_vim_tab_commands(vim, monkeypatch, write):
    ed = vim.editor
    vim.activateWindow()
    assert QTest.qWaitForWindowActive(vim)
    original = vim.current
    QTest.keyClick(ed, Qt.Key.Key_N, APP_CTRL)
    note = vim.current
    assert note[0] == "note"
    QTest.keyClicks(ed, "ihello")
    esc(ed)
    monkeypatch.setattr(vim, "_ask_text", lambda *_: ("Named", False))
    command(vim, ed, "wq")
    assert vim.current == note
    monkeypatch.setattr(vim, "_ask_text", lambda *_: ("Named", True))
    command(vim, ed, write)
    assert vim.store.read("Named.txt") == "hello"
    if write == "w":
        assert vim.current == ("sheet", "Named.txt")
        command(vim, ed, "q")
    assert vim.current == original
    assert vim.isVisible()


def test_shift_punctuation_indents_and_leaves_help_unchanged(vim):
    ed = vim.editor
    QTest.keyClicks(ed, "Vj")
    QTest.keyClick(ed, Qt.Key.Key_Period, Qt.KeyboardModifier.ShiftModifier)
    assert ed.toPlainText().startswith("    rent")
    QTest.keyClick(ed, Qt.Key.Key_Comma, Qt.KeyboardModifier.ShiftModifier)
    assert ed.toPlainText() == TEXT
    vim.open_help()
    before = ed.toPlainText()
    QTest.keyClicks(ed, "Vj>")
    assert ed.toPlainText() == before
