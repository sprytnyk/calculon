import re
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent, QTextCursor
from PySide6.QtWidgets import QAbstractItemView, QToolTip

if TYPE_CHECKING:
    from side_vim import Mode, VimMode

    from .editor import SheetEdit

LABELS = {
    "insert": "-- INSERT --",
    "visual": "-- VISUAL --",
    "visual line": "-- VISUAL LINE --",
}


def label(mode: Mode) -> str:
    return LABELS.get(mode.value, "")


def mapped_key(event: QKeyEvent, vim: VimMode) -> str | None:
    from side_vim.keys import key_token, map_layout

    key = key_token(event)
    return map_layout(key, vim.layout_map) if key else key


def ctrl(key: str) -> str:
    return f"⌃{key}" if sys.platform == "darwin" else f"Ctrl+{key}"


def previous_word_width(text: str) -> int:
    from side_vim import char_class, split_clusters, utf16_len

    start = len(text)
    word_class = 0
    for cluster in reversed(split_clusters(text)):
        kind = char_class(cluster)
        if word_class and kind != word_class:
            break
        start -= len(cluster)
        word_class = kind
    return utf16_len(text[start:])


def visible_tooltip() -> str:
    return QToolTip.text() if QToolTip.isVisible() else ""


class EditorKeys(QObject):
    def __init__(self, editor: SheetEdit, popup: QAbstractItemView):
        from side_vim import VimMode

        super().__init__(editor)
        self.editor = editor
        self.popup = popup
        self._pending = ""
        self._insert_start: QTextCursor | None = None
        self._last_cursor: QTextCursor | None = None
        self._cursor_hint: tuple[int, str] | None = None
        self._tooltip_before_k: str | None = None
        self._k_down: tuple[int, str] | None = None
        self.vim = VimMode(editor)
        self.vim.clipboard = True
        self.vim.escape_hook = self._escape
        self.vim.search_hook = editor.vim_search.emit
        self.vim.command_hook = editor.vim_command.emit
        self.vim.window_hook = editor.vim_window.emit
        self.vim.spell_hook = editor.vim_spell
        self.vim.mode_changed.connect(self._mode_changed)
        self.vim.pending_changed.connect(editor.vim_pending_changed)
        self.vim.pending_changed.connect(self._remember_pending)
        editor.installEventFilter(self)
        popup.installEventFilter(self)
        editor.results.installEventFilter(self)
        editor.viewport().installEventFilter(self)

    def set_enabled(self, on: bool) -> None:
        if self.vim.enabled != on:
            self.vim.set_enabled(on)
            if not on:
                self._clear_pending_hint_key()
                self._clear_insert_start()
                if self.editor.results.hasFocus():
                    self.editor.setFocus()
        self.editor.vim_mode_changed.emit(label(self.vim.mode) if on else "")

    def reset(self) -> None:
        self._clear_pending_hint_key()
        self.vim.set_enabled(True)

    def cursor_moved(self) -> None:
        if self.vim.enabled and self.editor.vim_insert():
            self._track_insert_start()
        if self._cursor_hint and self.editor.textCursor().position() != self._cursor_hint[0]:
            self.dismiss_cursor_hint()

    def _escape(self) -> bool:
        if not self.popup.isVisible():
            return False
        self.popup.hide()
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.ToolTip and (
            watched is self.editor.viewport()
            or (watched is self.editor.results and self.editor.results.toolTip())
        ):
            self._cursor_hint = None
        if watched is self.editor and kind == QEvent.Type.FocusOut:
            self._clear_pending_hint_key()
        if not isinstance(event, QKeyEvent) or not self.vim.enabled:
            return False
        if watched is self.editor and kind == QEvent.Type.KeyRelease and self._k_down is not None:
            key, tooltip = self._k_down
            if event.key() == key and not event.isAutoRepeat():
                self._clear_pending_hint_key()
                self._toggle_cursor_hint(tooltip)
                self.editor.update_typing()
                return True
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if watched is self.editor:
            if event.text() != "K" and not Qt.Key.Key_Shift <= event.key() <= Qt.Key.Key_ScrollLock:
                self._clear_pending_hint_key()
        elif watched is not self.popup:
            return False
        return self._handle_key(watched, event)

    def _handle_key(self, watched: QObject, event: QKeyEvent) -> bool:
        from side_vim import Mode

        key = mapped_key(event, self.vim)
        mode = self.vim.mode
        pressed = event.type() == QEvent.Type.KeyPress
        if mode is Mode.NORMAL and key == "<C-w>" and event.isAutoRepeat():
            event.accept()
            return True
        if event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            if event.key() in (Qt.Key.Key_Comma, Qt.Key.Key_Less):
                key = "<"
            elif event.key() in (Qt.Key.Key_Period, Qt.Key.Key_Greater):
                key = ">"
        visual = mode in (Mode.VISUAL, Mode.VISUAL_LINE)
        if visual and not self._pending and key in ("<", ">"):
            event.accept()
            if pressed:
                self.editor.vim_indent.emit(key == ">")
            return True
        if mode is Mode.INSERT and key in ("<C-u>", "<C-w>"):
            event.accept()
            if pressed:
                self._delete_insert(word=key == "<C-w>")
            return True
        if watched is not self.editor or mode is not Mode.NORMAL:
            return False
        if key in ("t", "T") and re.fullmatch(r"[0-9]*g", self._pending):
            event.accept()
            if pressed:
                digits = self._pending[:-1]
                self.vim.normal()
                self.editor.vim_tab.emit(key == "t", int(digits) if digits else None)
            return True
        if self._pending:
            return False
        if key in ("<C-o>", "<C-i>"):
            event.accept()
            if pressed:
                self.editor.vim_sheet_history.emit(key == "<C-i>")
            return True
        if event.text() != "K":
            return False
        if event.isAutoRepeat():
            return pressed
        if not pressed:
            self._tooltip_before_k = visible_tooltip()
            return False
        before = self._tooltip_before_k
        self._tooltip_before_k = None
        self._k_down = event.key(), visible_tooltip() if before is None else before
        return True

    def _mode_changed(self, mode: Mode) -> None:
        from side_vim import Mode

        self._clear_pending_hint_key()
        self._clear_insert_start()
        if mode is Mode.INSERT:
            self._track_insert_start()
        self.editor.vim_mode_changed.emit(label(mode))
        self.editor.update_typing()

    def _clear_insert_start(self) -> None:
        self._insert_start = None
        self._last_cursor = None

    def _track_insert_start(self) -> None:
        cursor = self.editor.textCursor()
        last = self._last_cursor
        if (
            last is None
            or cursor.document() != last.document()
            or cursor.position() != last.position()
        ):
            start = QTextCursor(cursor)
            start.clearSelection()
            start.setKeepPositionOnInsert(True)
            self._insert_start = start
        self._last_cursor = cursor

    def _remember_pending(self, text: str) -> None:
        self._pending = text

    def dismiss_cursor_hint(self) -> None:
        if self._cursor_hint is not None and QToolTip.text() == self._cursor_hint[1]:
            QToolTip.hideText()
        self._cursor_hint = None

    def _clear_pending_hint_key(self) -> None:
        self._k_down = None
        self._tooltip_before_k = None

    def _toggle_cursor_hint(self, visible_text: str) -> None:
        cursor = self.editor.textCursor()
        pos = self.editor.cursorRect().center()
        if self._cursor_hint is not None and visible_text == self._cursor_hint[1]:
            text = visible_text
        else:
            text = self.editor.hint_at(pos) or self.editor.result_warning(cursor.blockNumber())
        if not text:
            return
        if visible_text == text:
            QToolTip.hideText()
            self._cursor_hint = None
            return
        viewport = self.editor.viewport()
        QToolTip.showText(viewport.mapToGlobal(pos), text, viewport)
        self._cursor_hint = cursor.position(), text

    def _delete_insert(self, *, word: bool) -> None:
        self.popup.hide()
        if self.editor.isReadOnly():
            return
        cursor = self.editor.textCursor()
        if cursor.hasSelection() or cursor.atBlockStart():
            self.editor.delete_to_line_edge(forward=False)
            return

        position = cursor.position()
        start = cursor.block().position()
        if word:
            cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
            start = position - previous_word_width(cursor.selectedText())
            cursor.setPosition(position)
        if self._insert_start is not None:
            insert_start = self._insert_start.position()
            if start < insert_start < position:
                start = insert_start
        cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.editor.setTextCursor(cursor)


def key_sections(*, plain_mode: bool = False) -> list[tuple[str, list[tuple[str, str, str]]]]:
    hints = [] if plain_mode else [("search", "vim_hint", "K")]
    answer_keys = (
        []
        if plain_mode
        else [("copy", "vim_copy_answer", "y"), ("insert_reference", "reference_answer", "i")]
    )
    return [
        (
            "shortcuts_vim_move",
            [
                ("move", "vim_move", "h j k l, w b e, W B E, 0 ^ $, gg G"),
                ("count", "vim_count", "3w, 5G, 2dd, y3j"),
                ("search", "vim_search", "/ ?, n N"),
                ("scroll", "vim_scroll_line", f"{ctrl('E')}, {ctrl('Y')}"),
                ("scroll", "vim_scroll_half", f"{ctrl('D')}, {ctrl('U')}"),
                ("scroll", "vim_scroll_page", f"{ctrl('F')}, {ctrl('B')}"),
            ],
        ),
        (
            "shortcuts_vim_edit",
            [
                ("operator", "vim_operators", "d c y"),
                ("line", "vim_whole", "dd cc yy, x, D C"),
                ("paste", "vim_paste", "p P, J"),
                ("operator", "vim_replace", "r, 3rx"),
                ("operator", "vim_switch_case", "~, 3~"),
                ("undo", "vim_undo", f"u, {ctrl('R')}"),
            ],
        ),
        (
            "shortcuts_vim_modes",
            [
                ("type", "vim_insert", "i a I A o O"),
                ("delete_back", "vim_insert_delete_word", ctrl("W")),
                ("delete_back", "vim_insert_delete_text", ctrl("U")),
                ("select_all", "vim_select", "v, V"),
                ("edit_selection", "vim_selection", "d c y x p r ~, o"),
                ("edit_selection", "vim_indent", "> <"),
                ("vim", "vim_normal", f"Esc, {ctrl('[')}"),
            ],
        ),
        (
            "tab_spelling" if plain_mode else "shortcuts_vim_spelling",
            [
                *hints,
                ("spell_add", "vim_spell_next", "]s [s"),
                ("spell_add", "vim_spell_suggest", "z="),
                ("spell_add", "vim_spell_add", "zg, zG"),
            ],
        ),
        (
            "shortcuts_vim_sheets",
            [
                ("sheet", "vim_save", ":w, :wq, :q"),
                ("sheet", "vim_sheet_history", f"{ctrl('O')}, {ctrl('I')}"),
                ("sheet", "vim_tabs", "gt, gT"),
                (
                    "sidebar",
                    "vim_panes_plain" if plain_mode else "vim_panes",
                    f"{ctrl('W')} h, {ctrl('W')} l",
                ),
            ],
        ),
        (
            "shortcuts_sidebar" if plain_mode else "shortcuts_vim_lists",
            [
                ("move", "vim_list_move_plain" if plain_mode else "vim_list_move", "j k"),
                ("accept", "vim_list_enter_plain" if plain_mode else "vim_list_enter", "Enter"),
                *answer_keys,
                ("trash", "vim_list_delete", "d"),
                ("restore", "vim_list_restore", "r"),
                ("pin", "vim_list_pin", "p"),
                ("open_directory", "vim_list_show", "o"),
                ("rename", "vim_list_rename", "rn"),
                ("move", "vim_list_relocate", "m"),
            ],
        ),
    ]
