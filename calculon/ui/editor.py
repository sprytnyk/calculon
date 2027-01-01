import re
from bisect import bisect_left, bisect_right
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QStandardItem,
    QStandardItemModel,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCompleter,
    QMenu,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QToolTip,
    QWidget,
)

from ..engine import Config, FormatOptions, RateTable, SheetResult
from ..services.calculation import CalculationService
from ..services.completion import CompletionService
from ..services.spelling import SpellChecker, words
from . import icons
from .editor_widgets import (
    KIND_ROLE,
    NO_WORD,
    CompletionDelegate,
    Highlighter,
    LineNumbers,
    ResultsArea,
    SheetScrollBar,
    text_offsets,
)
from .theme import Theme
from .vim import EditorKeys

if TYPE_CHECKING:
    from side_vim import VimMode

WORD_RE = re.compile(r"[^\W\d_][\w]*$")
LINE_NUMBER_RE = re.compile(r"(?<![\w.,])\d+$")
MIN_RESULTS_WIDTH = 120
COMMENT_PREFIX = "// "
DOCUMENT_MARGIN = 14
MAX_MATCHES = 2000
EDIT_MENU = (
    ("undo", "redo"),
    ("cut", "copy", "paste", "select_all"),
    ("toggle_comment", "copy_result", "insert_reference"),
)
READ_ONLY_MENU = frozenset({"copy", "select_all", "copy_result"})


def sheet_text(document: QTextDocument) -> str:
    return document.toRawText().replace("\u2029", "\n")


def block_text_and_index(cursor: QTextCursor) -> tuple[str, int]:
    block = cursor.block()
    text = block.text()
    index = cursor.positionInBlock()
    if block.length() != len(text) + 1:
        index = bisect_left(text_offsets(text), index)
    return text, index


def fit_menu(click: QPoint, size: QSize, screen: QRect) -> QPoint:
    bottom = screen.y() + screen.height()
    if click.y() + size.height() <= bottom:
        y = click.y()
    elif click.y() - size.height() >= screen.y():
        y = click.y() - size.height()
    else:
        y = max(screen.y(), bottom - size.height())
    return QPoint(click.x(), y)


class NumberedMenu(QMenu):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.numbered: list[QAction] = []

    def number(self, actions: list[QAction]) -> None:
        self.numbered = actions[:9]
        for n, act in enumerate(self.numbered, 1):
            act.setText(f"{n} {act.text()}")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        text = event.text()
        number = int(text) if len(text) == 1 and text in "123456789" else 0
        if 1 <= number <= len(self.numbered):
            self.close()
            self.numbered[number - 1].trigger()
            return
        super().keyPressEvent(event)


class SheetEdit(QPlainTextEdit):
    evaluated = Signal(object)
    copied = Signal(str)
    results_resized = Signal(int)
    vim_mode_changed = Signal(str)
    vim_pending_changed = Signal(str)
    vim_search = Signal(bool)
    vim_command = Signal()
    vim_sheet_history = Signal(bool)
    vim_tab = Signal(bool, object)
    vim_window = Signal(str)
    vim_indent = Signal(bool)

    def __init__(
        self,
        theme: Theme,
        parent: QWidget | None = None,
        *,
        plain_mode: bool = False,
        completion: CompletionService | None = None,
    ):
        super().__init__(parent)
        self.theme = theme
        self.plain_mode = plain_mode
        self.calculation = CalculationService()
        self.results_width = 260
        self.show_line_numbers = True
        self._vim_keys: EditorKeys | None = None
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setVerticalScrollBar(SheetScrollBar(self))
        self.setTabChangesFocus(False)
        self.setCenterOnScroll(False)
        self.highlighter = Highlighter(self, theme)
        self.highlighter.setDocument(self.document())
        self.kind_labels: dict[str, str] = {}
        self.words = {"total": "total", "prev": "prev", "line": "line"}
        self._needle = ""
        self._matches: list[QTextCursor] = []
        self.results = ResultsArea(self)
        self.results.setHidden(plain_mode)
        self.results.copied.connect(self.copied)
        self.results.resized.connect(self.results_resized)
        self.gutter = LineNumbers(self)
        self.blockCountChanged.connect(lambda _n: self._update_margins())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.recalculate)
        self.textChanged.connect(self._schedule)
        self.textChanged.connect(self._refresh_matches)
        self.updateRequest.connect(self._update_results)
        self.cursorPositionChanged.connect(self._cursor_moved)
        self._completer = QCompleter(self)
        self._completer.setWidget(self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setMaxVisibleItems(9)
        self._completer.activated.connect(self._insert_completion)
        self._words = QStandardItemModel(self)
        self._completer.setModel(self._words)
        popup = self._completer.popup()
        popup.setObjectName("completer")
        popup.setItemDelegate(CompletionDelegate(self))
        popup.setUniformItemSizes(True)
        popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        popup.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.completion = completion if completion is not None else CompletionService()
        self.spell: SpellChecker | None = None
        self.menu_actions: dict[str, QAction] = {}
        self.spell_texts = {
            "add": "Add to Dictionary",
            "ignore": "Ignore",
            "none": "No suggestions",
        }
        self.set_results_width(self.results_width)
        self.apply_theme(theme)

    def new_document(self, text: str, parent: QObject) -> QTextDocument:
        doc = QTextDocument(parent)
        doc.setDocumentLayout(QPlainTextDocumentLayout(doc))
        doc.setDefaultFont(self.font())
        doc.setDocumentMargin(DOCUMENT_MARGIN)
        doc.setPlainText(text)
        return doc

    def replace_document_text(self, doc: QTextDocument, text: str) -> None:
        if doc is self.document():
            self._completer.popup().hide()
            self.results.clear_selection()
            self.vim_reset()
        doc.setPlainText(text)

    def show_document(self, doc: QTextDocument) -> None:
        if doc is self.document():
            return
        self.dismiss_cursor_hint()
        doc.setDefaultFont(self.font())
        self.highlighter.spans = []
        self.highlighter.typing = NO_WORD
        self.calculation.clear()
        self.results.clear_selection()
        self.setDocument(doc)
        self._set_tab_width()
        self.highlighter.setDocument(doc)
        self._update_margins()
        self._refresh_matches()

    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.highlighter.set_theme(theme)
        self.highlighter.rehighlight()
        self.setStyleSheet(f"QPlainTextEdit {{ background: {theme.bg}; color: {theme.text}; }}")
        self._cursor_moved()
        self.results.update()
        self.gutter.update()

    @property
    def vocabulary(self) -> list[str]:
        return list(self.completion.vocabulary)

    def set_spell_checker(self, checker: SpellChecker | None) -> None:
        self.spell = checker
        self._refresh_spelling()

    def _refresh_spelling(self) -> None:
        check = self.spell.check if self.spell is not None and not self.isReadOnly() else None
        if check is None and self.highlighter.check is None:
            return
        self.highlighter.check = check
        self.highlighter.typing = self._typing_word() if check is not None else NO_WORD
        with QSignalBlocker(self):
            self.highlighter.rehighlight()

    @property
    def vim(self) -> VimMode | None:
        return self._vim_keys.vim if self._vim_keys else None

    def set_vim(self, on: bool) -> None:
        if self._vim_keys is None:
            if not on:
                return
            self._vim_keys = EditorKeys(self, self._completer.popup())
        self._vim_keys.set_enabled(on)

    def dismiss_cursor_hint(self) -> None:
        if self._vim_keys:
            self._vim_keys.dismiss_cursor_hint()

    def vim_on(self) -> bool:
        return self.vim is not None and self.vim.enabled

    def vim_insert(self) -> bool:
        if not self.vim_on():
            return True
        from side_vim import Mode

        return self.vim.mode is Mode.INSERT

    def vim_reset(self) -> None:
        if self.vim_on():
            self._vim_keys.reset()

    def vim_accept_search(self, text: str, forward: bool) -> None:
        if self.vim_on():
            self.vim.normal()
            self.vim.set_search(text, forward)

    def setReadOnly(self, read_only: bool) -> None:
        changed = read_only != self.isReadOnly()
        super().setReadOnly(read_only)
        if changed:
            self._refresh_spelling()

    def _typing_word(self) -> tuple[int, int]:
        if not self.vim_insert():
            return NO_WORD
        cur = self.textCursor()
        text, at = block_text_and_index(cur)
        for start, end, _word in words(text):
            if start <= at <= end:
                return cur.blockNumber(), start
        return NO_WORD

    @property
    def result(self) -> SheetResult | None:
        return self.calculation.result

    def set_engine(self, rates: RateTable, config: Config, opts: FormatOptions) -> None:
        self.calculation.configure(rates, config, opts)
        self.recalculate()

    def set_plain_mode(self, on: bool) -> None:
        if on == self.plain_mode:
            return
        self.plain_mode = on
        if on:
            if self.results.hasFocus():
                self.setFocus()
            self._timer.stop()
            self._completer.popup().hide()
            QToolTip.hideText()
            self.dismiss_cursor_hint()
            self.results.clear_selection()
            self.calculation.clear()
            self.results.refresh_tooltip()
            self.highlighter.spans.clear()
            with QSignalBlocker(self):
                self.highlighter.rehighlight()
        self.results.setHidden(on)
        self._update_margins()
        if not on:
            self.recalculate()

    def set_results_width(self, width: int) -> None:
        width = max(MIN_RESULTS_WIDTH, min(width, max(MIN_RESULTS_WIDTH, self.width() // 2 or 600)))
        self.results_width = width
        self._update_margins()

    def set_line_numbers(self, show: bool) -> None:
        self.show_line_numbers = show
        self.gutter.setVisible(show)
        self._update_margins()

    def _update_margins(self) -> None:
        left = self.gutter.width_needed() if self.show_line_numbers else 0
        right = 0 if self.plain_mode else self.results_width
        self.setViewportMargins(left, 0, right, 0)
        self._place_results()

    def setFont(self, font: QFont) -> None:
        super().setFont(font)
        self.document().setDefaultFont(font)
        self._set_tab_width()
        self.document().setDocumentMargin(DOCUMENT_MARGIN)
        self._update_margins()
        self.results.update()

    def _set_tab_width(self) -> None:
        self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 4)

    def _schedule(self) -> None:
        if self.plain_mode:
            return
        blocks = self.document().blockCount()
        self._timer.setInterval(0 if blocks < 150 else min(250, blocks // 2))
        self._timer.start()

    def recalculate(self) -> None:
        if self.plain_mode:
            return
        result = self.calculation.evaluate(sheet_text(self.document()))
        if result is None:
            return
        self.highlighter.update_spans(result.lines)
        self.results.refresh_tooltip()
        self.results.update()
        self.evaluated.emit(result)

    def result_text(self, block_number: int) -> str:
        return self.calculation.answer(block_number)

    def result_warning(self, block_number: int) -> str:
        return self.calculation.warning(block_number)

    def current_result(self) -> str:
        return self.result_text(self.textCursor().blockNumber())

    def focus_at_cursor(self) -> None:
        self.setFocus()
        self.ensureCursorVisible()

    def text_with_results(self) -> str:
        return self.calculation.text_with_results(sheet_text(self.document()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_results()

    def _place_results(self) -> None:
        vr = self.viewport().geometry()
        if not self.plain_mode:
            self.results.setGeometry(
                QRect(vr.right() + 1, vr.top(), self.results_width, vr.height())
            )
        if hasattr(self, "gutter"):
            left = self.gutter.width_needed() if self.show_line_numbers else 0
            self.gutter.setGeometry(QRect(vr.left() - left, vr.top(), left, vr.height()))

    def _update_results(self, rect: QRect, dy: int) -> None:
        if dy:
            self.results.scroll(0, dy)
            self.gutter.scroll(0, dy)
        else:
            self.results.update(0, rect.y(), self.results.width(), rect.height())
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def update_typing(self) -> None:
        if self.highlighter.check is None:
            return
        old, new = self.highlighter.typing, self._typing_word()
        if new != old:
            self.highlighter.typing = new
            self.highlighter.rehighlight_blocks({old[0], new[0]})

    def _cursor_moved(self) -> None:
        if self._vim_keys:
            self._vim_keys.cursor_moved()
        self.update_typing()
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(self.theme.current_line))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        found = []
        color = QColor(self.theme.accent)
        color.setAlpha(70)
        for match in self._matches:
            f = QTextEdit.ExtraSelection()
            f.format.setBackground(color)
            f.cursor = match
            found.append(f)
        self.setExtraSelections(([sel] if not self.isReadOnly() else []) + found)
        self.results.update()
        if hasattr(self, "gutter"):
            self.gutter.update()

    def indent_selection(self, right: bool) -> None:
        from side_vim import Mode

        selection = self.textCursor()
        doc = self.document()
        first = doc.findBlock(selection.selectionStart())
        last = doc.findBlock(selection.selectionEnd())
        backward = selection.position() < selection.anchor()
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        block = first
        while block.isValid() and block.blockNumber() <= last.blockNumber():
            text = block.text()
            edit.setPosition(block.position())
            if right and text:
                edit.insertText("    ")
            elif not right:
                width = 1 if text.startswith("\t") else len(text) - len(text.lstrip(" "))
                edit.setPosition(block.position() + min(4, width), QTextCursor.MoveMode.KeepAnchor)
                edit.removeSelectedText()
            block = block.next()
        if self.vim.mode is Mode.VISUAL_LINE:
            start = first.position()
            end = last.position() + last.length() - 1
            selection.setPosition(end if backward else start)
            selection.setPosition(start if backward else end, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(selection)
        edit.endEditBlock()

    def toggle_comment(self) -> None:
        cur = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cur.selectionStart()).blockNumber()
        end_pos = cur.selectionEnd()
        end_block = doc.findBlock(end_pos)
        if (
            cur.hasSelection()
            and end_pos == end_block.position()
            and end_block.blockNumber() > start
        ):
            end = end_block.blockNumber() - 1
        else:
            end = end_block.blockNumber()
        blocks = [doc.findBlockByNumber(n) for n in range(start, end + 1)]
        texts = [b.text() for b in blocks]
        uncomment = all(t.lstrip().startswith("//") for t in texts if t.strip())
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        for b, t in zip(blocks, texts, strict=True):
            if not t.strip():
                continue
            indent = len(t) - len(t.lstrip())
            c = QTextCursor(b)
            c.setPosition(b.position() + indent)
            if uncomment:
                rest = t[indent:]
                n = 3 if rest.startswith(COMMENT_PREFIX) else 2
                c.setPosition(b.position() + indent + n, QTextCursor.MoveMode.KeepAnchor)
                c.removeSelectedText()
            else:
                c.insertText(COMMENT_PREFIX)
        edit.endEditBlock()

    def set_find(self, needle: str) -> None:
        self._needle = needle
        self._refresh_matches()

    def _refresh_matches(self) -> None:
        if not self._needle and not self._matches:
            return
        self._matches = []
        doc = self.document()
        cur = doc.find(self._needle, 0) if self._needle else QTextCursor()
        while not cur.isNull() and len(self._matches) < MAX_MATCHES:
            self._matches.append(cur)
            cur = doc.find(self._needle, cur)
        self._cursor_moved()
        self.verticalScrollBar().update()

    def find_matches(self) -> list[QTextCursor]:
        return self._matches

    def match_count(self) -> tuple[int, int]:
        cur = self.textCursor()
        for n, m in enumerate(self._matches, 1):
            if (m.selectionStart(), m.selectionEnd()) == (cur.selectionStart(), cur.selectionEnd()):
                return n, len(self._matches)
        return 0, len(self._matches)

    def find_next(self, backward: bool = False, start: int | None = None) -> None:
        if not self._matches:
            return
        cur = self.textCursor()
        if backward:
            pos = cur.selectionStart() if start is None else start
            before = [m for m in self._matches if m.selectionEnd() <= pos]
            match = before[-1] if before else self._matches[-1]
        else:
            pos = cur.selectionEnd() if start is None else start
            after = [m for m in self._matches if m.selectionStart() >= pos]
            match = after[0] if after else self._matches[0]
        self.setTextCursor(QTextCursor(match))
        self.centerCursor()

    def kind_label(self, kind: str | None) -> str:
        return self.kind_labels.get(kind or "", "")

    def completion_prefix(self) -> str:
        return self._completer.completionPrefix()

    def _word_before_cursor(self) -> str:
        text, at = block_text_and_index(self.textCursor())
        m = WORD_RE.search(text, 0, at)
        return m.group() if m else ""

    def _insert_completion(self, completion: str) -> None:
        prefix = self._word_before_cursor()
        cur = self.textCursor()
        cur.movePosition(
            QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix)
        )
        cur.insertText(completion)
        self.setTextCursor(cur)

    def insert_word(self, word: str) -> None:
        if self.isReadOnly():
            return
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.removeSelectedText()
        text, at = block_text_and_index(cur)
        before, after = text[:at], text[at:]
        if before and not before[-1].isspace() and before[-1] != "(":
            word = " " + word
        if after and (after[0].isalnum() or after[0] == "_"):
            word += " "
        cur.insertText(word)
        cur.endEditBlock()
        self.setTextCursor(cur)

    def insert_total(self) -> None:
        self.insert_word(self.words["total"])

    def insert_line_reference(self) -> None:
        if self.isReadOnly():
            return
        cur = self.textCursor()
        if not cur.hasSelection():
            text, at = block_text_and_index(cur)
            m = LINE_NUMBER_RE.search(text, 0, at)
            if m:
                cur.movePosition(
                    QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(m.group())
                )
                cur.insertText(f"{self.words['line']}{m.group()}")
                self.setTextCursor(cur)
                return
        self.insert_word(self.words["prev"])

    def insert_reference(self, block_number: int) -> bool:
        if self.isReadOnly() or not 0 <= block_number < self.textCursor().blockNumber():
            return False
        self.insert_word(f"{self.words['line']}{block_number + 1}")
        return True

    def hint_at(self, pos: QPoint) -> str:
        if self.result is None:
            return ""
        cur = self.cursorForPosition(pos)
        block = cur.block()
        at = cur.positionInBlock()
        offsets = text_offsets(block.text())
        for start, end, text in self.calculation.hints(block.blockNumber()):
            if end >= len(offsets):
                continue
            left, right = offsets[start], offsets[end]
            if not left <= at <= right:
                continue
            first = QTextCursor(block)
            first.setPosition(block.position() + left)
            last = QTextCursor(block)
            last.setPosition(block.position() + right)
            a, b = self.cursorRect(first), self.cursorRect(last)
            if a.top() != b.top():
                return text
            if a.left() <= pos.x() <= b.right() and a.top() <= pos.y() <= a.bottom():
                return text
        return ""

    def misspelled_at(self, pos: QPoint) -> QTextCursor | None:
        return self.misspelled_word(self.cursorForPosition(pos))

    def misspelled_word(self, cur: QTextCursor) -> QTextCursor | None:
        if self.highlighter.check is None:
            return None
        for start, end in self.highlighter.misspelled_ranges(cur.block()):
            if start <= cur.position() <= end:
                word = QTextCursor(cur)
                word.setPosition(start)
                word.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                return word
        return None

    def spelling_actions(self, word: QTextCursor, parent: QObject) -> list[QAction]:
        spell = self.spell
        if spell is None:
            return []
        text = word.selectedText()
        actions = []
        for suggestion in spell.suggest(text):
            act = QAction(suggestion, parent)
            font = act.font()
            font.setBold(True)
            act.setFont(font)
            act.triggered.connect(lambda _=False, s=suggestion: self._replace_word(word, s))
            actions.append(act)
        if not actions:
            act = QAction(self.spell_texts["none"], parent)
            act.setEnabled(False)
            actions.append(act)
        add = QAction(icons.icon("spell_add"), self.spell_texts["add"], parent)
        add.triggered.connect(lambda: self._accept_word(text, keep=True))
        ignore = QAction(icons.icon("spell_ignore"), self.spell_texts["ignore"], parent)
        ignore.triggered.connect(lambda: self._accept_word(text, keep=False))
        return [*actions, add, ignore]

    def add_spelling(self, menu: QMenu, word: QTextCursor) -> list[QAction]:
        actions = self.spelling_actions(word, menu)
        menu.addActions(actions[:-2])
        menu.addSeparator()
        menu.addActions(actions[-2:])
        return [act for act in actions[:-2] if act.isEnabled()]

    def misspelled_starts(self) -> list[int]:
        starts = []
        block = self.document().firstBlock()
        while block.isValid():
            starts.extend(start for start, _ in self.highlighter.misspelled_ranges(block))
            block = block.next()
        return starts

    def vim_spell(self, command: str, count: int | None) -> None:
        if command in ("]s", "[s"):
            self._jump_misspelled(command == "]s", count or 1)
            return
        word = self.misspelled_word(self.textCursor())
        if word is None:
            return
        if command == "z=":
            self._suggest(word, count)
        else:
            self._accept_word(word.selectedText(), keep=command == "zg")

    def _jump_misspelled(self, forward: bool, count: int) -> None:
        starts = self.misspelled_starts()
        if not starts:
            return
        at = self.textCursor().position()
        for _ in range(count):
            if forward:
                at = starts[bisect_right(starts, at) % len(starts)]
            else:
                at = starts[bisect_left(starts, at) - 1]
        cur = self.textCursor()
        cur.setPosition(at)
        self.setTextCursor(cur)

    def _suggest(self, word: QTextCursor, count: int | None) -> None:
        menu = NumberedMenu(self)
        suggestions = self.add_spelling(menu, word)
        if count is not None:
            if count <= len(suggestions):
                suggestions[count - 1].trigger()
            menu.deleteLater()
            return
        menu.number(suggestions)
        self.show_menu(menu, self.viewport().mapToGlobal(self.cursorRect().bottomLeft()))

    def _replace_word(self, word: QTextCursor, text: str) -> None:
        word.insertText(text)
        self.setTextCursor(word)

    def _accept_word(self, text: str, keep: bool) -> None:
        if self.spell is None:
            return
        if keep:
            self.spell.add(text)
        else:
            self.spell.ignore(text)
        self._refresh_spelling()

    def _menu_state(self) -> dict[str, bool]:
        doc, cur, writable = self.document(), self.textCursor(), not self.isReadOnly()
        return {
            "undo": writable and doc.isUndoAvailable(),
            "redo": writable and doc.isRedoAvailable(),
            "cut": writable and cur.hasSelection(),
            "copy": cur.hasSelection(),
            "paste": writable and self.canPaste(),
            "select_all": not doc.isEmpty(),
            "copy_result": bool(self.current_result()),
        }

    def context_menu(self, pos: QPoint) -> QMenu:
        menu = QMenu(self)
        word = self.misspelled_at(pos)
        if word is not None:
            self.add_spelling(menu, word)
        state = self._menu_state()
        read_only = self.isReadOnly()
        for group in EDIT_MENU:
            sources = [
                (key, source)
                for key in group
                if (source := self.menu_actions.get(key)) is not None
                and source.isVisible()
                and (not read_only or key in READ_ONLY_MENU)
            ]
            if sources and not menu.isEmpty():
                menu.addSeparator()
            for key, source in sources:
                shortcut = source.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                text = f"{source.text()}\t{shortcut}" if shortcut else source.text()
                act = menu.addAction(source.icon(), text)
                act.setEnabled(state.get(key, True))
                act.triggered.connect(lambda _=False, a=source: a.trigger())
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            pos = self.cursorRect().center()
            where = self.viewport().mapToGlobal(pos)
        else:
            pos, where = event.pos(), event.globalPos()
            cur, at = self.textCursor(), self.cursorForPosition(pos).position()
            if not (cur.hasSelection() and cur.selectionStart() <= at <= cur.selectionEnd()):
                self.setTextCursor(self.cursorForPosition(pos))
        self.show_menu(self.context_menu(pos), where)

    def show_menu(self, menu: QMenu, where: QPoint) -> None:
        screen = QGuiApplication.screenAt(where) or self.screen()
        icons.show_in_menu(menu)
        menu.exec(fit_menu(where, menu.sizeHint(), screen.availableGeometry()))
        menu.deleteLater()

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            text = self.hint_at(event.pos())
            if text:
                QToolTip.showText(event.globalPos(), text, self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def delete_to_line_edge(self, forward: bool) -> None:
        if self.isReadOnly():
            return
        cur = self.textCursor()
        if not cur.hasSelection():
            at_edge = cur.atBlockEnd() if forward else cur.atBlockStart()
            move = QTextCursor.MoveOperation
            if at_edge:
                cur.movePosition(
                    move.NextCharacter if forward else move.PreviousCharacter,
                    QTextCursor.MoveMode.KeepAnchor,
                )
            else:
                cur.movePosition(
                    move.EndOfBlock if forward else move.StartOfBlock,
                    QTextCursor.MoveMode.KeepAnchor,
                )
        cur.removeSelectedText()
        self.setTextCursor(cur)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        line_edge = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        if event.modifiers() == line_edge and event.key() in (
            Qt.Key.Key_Backspace,
            Qt.Key.Key_Delete,
        ):
            self._completer.popup().hide()
            if not self.vim_insert():
                return
            self.delete_to_line_edge(forward=event.key() == Qt.Key.Key_Delete)
            return
        popup = self._completer.popup()
        if popup.isVisible() and event.key() in (
            Qt.Key.Key_Enter,
            Qt.Key.Key_Return,
            Qt.Key.Key_Tab,
            Qt.Key.Key_Escape,
            Qt.Key.Key_Backtab,
        ):
            if event.key() == Qt.Key.Key_Escape:
                popup.hide()
                return
            index = popup.currentIndex()
            if index.isValid():
                self._insert_completion(index.data())
                popup.hide()
                return
            popup.hide()
        super().keyPressEvent(event)
        self._complete_after_input(event.text())

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        super().inputMethodEvent(event)
        if text := event.commitString():
            self._complete_after_input(text)

    def _complete_after_input(self, text: str) -> None:
        if self.plain_mode or self.isReadOnly():
            return
        popup = self._completer.popup()
        if not (text.isalnum() or text == "_"):
            popup.hide()
            return
        prefix = self._word_before_cursor()
        if len(prefix) < 2:
            popup.hide()
            return
        self._words.clear()
        variables = self.result.variables if self.result is not None else []
        for word, kind in self.completion.suggestions(prefix, variables):
            item = QStandardItem(word)
            item.setData(kind, KIND_ROLE)
            self._words.appendRow(item)
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            popup.hide()
            return
        popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.translate(self.viewportMargins().left(), 4)
        rect.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 8)
        self._completer.complete(rect)
