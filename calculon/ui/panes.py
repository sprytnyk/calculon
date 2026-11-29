"""Vim mode outside the sheet's text. Ctrl+W h and Ctrl+W l move between the sheet
list, the sheet and its answers, as between vim's windows. In the list and the answers,
j and k move and Enter opens or copies. In the answers, i inserts a reference at
the sheet cursor. In the sheet, side-vim reads Ctrl+W and calls jump through its
window hook."""

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget
from side_vim.keys import key_token, map_layout

from .editor import SheetEdit
from .sidebar import DIRECTORY, PINNED, SHEET, TRASHED, TRASHED_DIR, Sidebar

WINDOW = "<C-w>"
# the key after Ctrl+W, read the way side-vim reads it in the sheet
WINDOW_KEYS = {"<C-h>": "h", "<Left>": "h", "<C-l>": "l", "<Right>": "l"}
STEPS = {"h": -1, "l": 1}
DOWN = "j"
UP = "k"
ENTER = "<CR>"


class PaneKeys(QObject):
    """Vim keys on the sheet list and on the answers."""

    pending_changed = Signal(str)  # "^W" while it waits for the key after Ctrl+W
    command_requested = Signal(object)

    def __init__(self, sidebar: Sidebar, editor: SheetEdit, parent: QObject | None = None):
        super().__init__(parent)
        self.sidebar = sidebar
        self.editor = editor
        self._waiting = False
        self._renaming = False
        sidebar.tree.installEventFilter(self)
        editor.results.installEventFilter(self)
        editor.vim_window.connect(lambda key: self.jump(editor, key))

    def jump(self, pane: QObject, key: str) -> None:
        """Ctrl+W and key, pressed in pane: h goes to the pane on the left, l to the
        one on the right. Other keys, and a step past the last pane, do nothing."""
        panes: list[QWidget] = [self.sidebar.tree] if self.sidebar.isVisible() else []
        panes += [self.editor, self.editor.results]
        step = STEPS.get(key)
        here = next((i for i, widget in enumerate(panes) if widget is pane), None)
        if step is None or here is None:
            return
        if 0 <= here + step < len(panes):
            target = panes[here + step]
            if pane is self.editor.results and target is self.editor:
                self.editor.focus_at_cursor()
            else:
                target.setFocus(Qt.FocusReason.OtherFocusReason)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.FocusOut:
            if self._waiting:
                self._wait(False)
            if self._renaming:
                self._wait_rename(False)
            assert isinstance(event, QFocusEvent)
            if event.reason() not in (
                Qt.FocusReason.ActiveWindowFocusReason,
                Qt.FocusReason.PopupFocusReason,
                Qt.FocusReason.MenuBarFocusReason,
            ):
                self.sidebar.cancel_move()
            return False
        key_events = (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)
        if kind not in key_events or not self.editor.vim_on():
            return False
        assert isinstance(event, QKeyEvent)
        token = self._token(event)
        if token is None:
            return False  # Shift on its own, say
        if kind == QEvent.Type.ShortcutOverride:
            # after Ctrl+W every key is ours, even Ctrl+L, Calculon's own shortcut
            if (
                self._waiting
                or self._renaming
                or token == WINDOW
                or (watched is self.sidebar.tree and self.sidebar.moving)
            ):
                event.accept()
                return True
            return False
        if watched is self.sidebar.tree and self.sidebar.moving:
            if token in ("<Down>", "<Up>"):
                return False
            if token == "<Esc>":
                self.sidebar.cancel_move()
            elif token == ENTER:
                self.sidebar.finish_move()
            elif token in (DOWN, UP):
                self._list_step(token)
            elif token in ("h", "l"):
                item = self.sidebar.tree.currentItem()
                if item is not None:
                    item.setExpanded(token == "l")
            return True
        if self._renaming:
            self._wait_rename(False)
            if watched is self.sidebar.tree and token == "n":
                self.sidebar.rename_current()
            return True
        if self._waiting:
            self._wait(False)
            self.jump(watched, WINDOW_KEYS.get(token, token))
            return True  # a key that isn't h or l ends the wait and does nothing, as in vim
        if token == WINDOW:
            self._wait(True)
            return True
        if token == ":":
            self.command_requested.emit(watched)
            return True
        if watched is self.sidebar.tree:
            return self._list_key(token)
        return self._results_key(token)

    def _token(self, event: QKeyEvent) -> str | None:
        """The key as side-vim reads it, Ukrainian letters included."""
        token = key_token(event)
        vim = self.editor.vim
        return map_layout(token, vim.layout_map) if token and vim else token

    def _wait(self, on: bool) -> None:
        self._waiting = on
        self.pending_changed.emit("^W" if on else "")

    def _wait_rename(self, on: bool) -> None:
        self._renaming = on
        self.pending_changed.emit("r" if on else "")

    def reset(self) -> None:
        if self._waiting:
            self._wait(False)
        if self._renaming:
            self._wait_rename(False)
        self.sidebar.cancel_move()

    def _list_step(self, token: str) -> None:
        key = Qt.Key.Key_Down if token == DOWN else Qt.Key.Key_Up
        arrow = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(self.sidebar.tree, arrow)

    def _list_key(self, token: str) -> bool:
        if token == "d":
            self.sidebar.delete_current()
            return True
        if token == "r":
            data = self.sidebar._selected()
            if data and data[0] in (TRASHED, TRASHED_DIR):
                self.sidebar.restore_current()
            elif data and data[0] in (SHEET, PINNED, DIRECTORY):
                self._wait_rename(True)
            return True
        if token == "p":
            self.sidebar.pin_current()
            return True
        if token == "o":
            self.sidebar.show_current_in_directory()
            return True
        if token == "m":
            self.sidebar.start_move()
            return True
        if token in (DOWN, UP):
            # the list's own arrow keys, so j and k skip the section titles as arrows do
            self._list_step(token)
            return True
        if token == ENTER:
            if self.sidebar.open_current():
                self.editor.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        return False

    def _results_key(self, token: str) -> bool:
        results = self.editor.results
        if token in (DOWN, UP):
            results.step(forward=token == DOWN)
            return True
        if token in (ENTER, "y"):
            results.copy_selected(return_to_editor=True)
            return True
        if token == "i":
            results.insert_selected_reference()
            return True
        return False
