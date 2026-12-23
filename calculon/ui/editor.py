"""The sheet editor: text on the left, results in a column on the right."""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QHideEvent,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QStandardItem,
    QStandardItemModel,
    QSyntaxHighlighter,
    QTextBlock,
    QTextCharFormat,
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
    QScrollBar,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QStyleOptionViewItem,
    QTextEdit,
    QToolTip,
    QWidget,
)

from ..engine import Config, FormatOptions, RateTable, SheetResult, evaluate_sheet
from ..engine import ukrainian as UK
from ..engine import units as U
from ..engine.currency import KNOWN_CODES
from ..engine.diagnostics import Diagnostic
from ..engine.interpreter import AGGREGATES, FUNCTIONS, KEYWORDS, ROUNDERS
from ..engine.months import MONTHS
from ..engine.numbers import number_sample
from ..engine.sheet import INPUT_WARNINGS
from ..spelling import SpellChecker, misspelled, words
from ..syntax import CALCULON, PLAIN, Highlights, Syntax
from ..translations import tr
from . import icons, vim
from .code_highlighting import HighlightQueue
from .theme import Theme

if TYPE_CHECKING:
    from side_vim import Mode

WORD_RE = re.compile(r"[^\W\d_][\w]*$")
LINE_NUMBER_RE = re.compile(r"(?<![\w.,])\d+$")  # "12" just before the cursor, on its own
SYMBOL_RUN = re.compile(r"[-=<>!+*/|&:~.^%]{2,}")
MIN_RESULTS_WIDTH = 120
DOCUMENT_MARGIN = 14
MAX_MATCHES = 2000  # find highlights at most this many
KIND_ROLE = Qt.ItemDataRole.UserRole + 1
# autocomplete: the order kinds are listed in, and the colour each gets
KIND_ORDER = ("variable", "function", "currency", "unit", "keyword")
# Skip these spans when checking spelling.
NOT_PROSE = INPUT_WARNINGS.keys() | {"number", "unit", "variable", "keyword", "operator", "tag"}
NO_WORD = (-1, -1)
# the right-click menu: the Edit menu's items in groups, by their names in main_window
EDIT_MENU = (
    ("undo", "redo"),
    ("cut", "copy", "paste", "select_all"),
    ("toggle_comment", "copy_result", "insert_reference"),
)
READ_ONLY_MENU = frozenset({"copy", "select_all", "copy_result"})


def sheet_text(document: QTextDocument) -> str:
    # Qt's plain text also replaces non-breaking spaces with ordinary spaces.
    return document.toRawText().replace("\u2029", "\n")


def text_offsets(text: str) -> range | list[int]:
    """Map Python character offsets to Qt's UTF-16 positions."""
    if all(ord(ch) <= 0xFFFF for ch in text):
        return range(len(text) + 1)
    offsets = [0]
    for ch in text:
        offsets.append(offsets[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return offsets


def visible_tooltip() -> str:
    return QToolTip.text() if QToolTip.isVisible() else ""


def fit_menu(click: QPoint, size: QSize, screen: QRect) -> QPoint:
    """Where a menu opened at `click` goes so all of it stays on `screen`.

    Below the click if it fits, above it if that fits, else as low as fits. Left to
    itself, Qt puts a menu that fits neither below nor above at the top of the screen.
    """
    bottom = screen.y() + screen.height()
    if click.y() + size.height() <= bottom:
        y = click.y()
    elif click.y() - size.height() >= screen.y():
        y = click.y() - size.height()
    else:
        y = max(screen.y(), bottom - size.height())
    return QPoint(click.x(), y)


class NumberedMenu(QMenu):
    """A menu whose first nine items also go by the keys 1 to 9, as vim's z= list does.
    Qt's &1 menu shortcuts would do this, but macOS turns them off."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.numbered: list[QAction] = []

    def number(self, actions: list[QAction]) -> None:
        self.numbered = actions[:9]
        for n, act in enumerate(self.numbered, 1):
            act.setText(f"{n} {act.text()}")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        text = event.text()
        number = int(text) if len(text) == 1 and text in "123456789" else 0
        if 1 <= number <= len(self.numbered):
            self.close()
            self.numbered[number - 1].trigger()
            return
        super().keyPressEvent(event)


class Highlighter(QSyntaxHighlighter):
    def __init__(self, editor: SheetEdit, theme: Theme):
        # parented to the editor, not a document: documents come and go with sheets
        super().__init__(editor)
        self.editor = editor
        self.spans: Highlights = []
        self.check: Callable[[str], bool] | None = None  # set while spell check is on
        self.typing: tuple[int, int] = NO_WORD  # (block, start) of the word being typed
        self.set_theme(theme)

    def set_theme(self, theme: Theme) -> None:
        def fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            if italic:
                f.setFontItalic(True)
            return f

        self.formats = {
            "number": fmt(theme.number),
            "unit": fmt(theme.unit),
            "variable": fmt(theme.variable),
            "keyword": fmt(theme.keyword),
            "operator": fmt(theme.operator),
            "comment": fmt(theme.comment, italic=True),
            "heading": fmt(theme.heading, bold=True),
            "label": fmt(theme.label, bold=True),
            "tag": fmt(theme.tag),
            "string": fmt(theme.unit),
            "function": fmt(theme.label),
            "type": fmt(theme.heading),
        }
        self.misspelled_color = QColor(theme.misspelled)
        self._warning_format = fmt(theme.number)
        self._warning_format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        self._warning_format.setUnderlineColor(QColor(theme.invalid_number))

    def misspelled(self, n: int, text: str) -> list[tuple[int, int]]:
        """Misspelled words in block `n`, the word being typed included."""
        if self.check is None:
            return []
        spans = self.spans[n] if n < len(self.spans) else []
        skip = [(a, b) for a, b, cls in spans if cls in NOT_PROSE]
        return misspelled(text, self.check, skip)

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt name
        block_number = self.currentBlock().blockNumber()
        spans = self.spans[block_number] if block_number < len(self.spans) else None
        if self.editor.syntax.highlight:
            if spans:
                self._apply_spans(text, spans, text_offsets(text))
            return
        if spans is None and (self.check is None or self.editor.calculating):
            return
        offsets = text_offsets(text)
        if spans is not None:
            self._highlight_calculation(text, spans, offsets)
        # a wavy line under misspelled words, on top of their colour; not under the word
        # still being typed
        for start, end in self.misspelled(block_number, text):
            if (block_number, start) == self.typing:
                continue
            start, end = offsets[start], offsets[end]
            char_format = self.format(start)
            char_format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            char_format.setUnderlineColor(self.misspelled_color)
            self.setFormat(start, end - start, char_format)

    def _apply_spans(
        self, text: str, spans: list[tuple[int, int, str]], offsets: range | list[int]
    ) -> None:
        for start, end, kind in spans:
            char_format = self.formats.get(kind)
            if char_format is not None and start < len(text):
                left, right = offsets[start], offsets[min(end, len(text))]
                self.setFormat(left, right - left, char_format)

    def _highlight_calculation(
        self, text: str, spans: list[tuple[int, int, str]], offsets: range | list[int]
    ) -> None:
        self._apply_spans(text, spans, offsets)
        # Use one format for each run of operators outside comments so ligatures
        # like <= and -> work.
        comments = [(start, end) for start, end, kind in spans if kind == "comment"]
        for match in SYMBOL_RUN.finditer(text):
            start, end = match.span()
            if not any(left <= start and end <= right for left, right in comments):
                left, right = offsets[start], offsets[end]
                self.setFormat(left, right - left, self.formats["operator"])
        for start, end, kind in spans:
            if kind in INPUT_WARNINGS and start < len(text):
                left, right = offsets[start], offsets[min(end, len(text))]
                self.setFormat(left, right - left, self._warning_format)


class ResultsArea(QWidget):
    """Painted inside the editor's right margin so it scrolls with the text."""

    copied = Signal(str)
    resized = Signal(int)
    reference_rejected = Signal(str)

    def __init__(self, editor: SheetEdit):
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(True)
        self.hover_block = -1
        self._selection: QTextCursor | None = None
        self._answer_before_scroll: int | None = None
        self._drag_x: int | None = None
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.editor.results_width, 0)

    def _block_at(self, y: int) -> int:
        block = self.editor.firstVisibleBlock()
        offset = self.editor.contentOffset()
        while block.isValid():
            geo = self.editor.blockBoundingGeometry(block).translated(offset)
            if geo.top() <= y < geo.bottom():
                return block.blockNumber()
            if geo.top() > y:
                break
            block = block.next()
        return -1

    def _near_edge(self, x: int) -> bool:
        return x < 6

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        x = int(event.position().x())
        if self._drag_x is not None:
            width = self.editor.results_width - (x - self._drag_x)
            self.editor.set_results_width(width)
            return
        n = self._block_at(int(event.position().y()))
        if self._near_edge(x):
            self.setCursor(Qt.CursorShape.SplitHCursor)
        elif self.editor.result_text(n):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        if n != self.hover_block:
            self.hover_block = n
            self.refresh_tooltip()
            self.update()

    def refresh_tooltip(self) -> None:
        n = self.hover_block
        self.setToolTip(self.editor.result_text(n) or self.editor.result_warning(n))

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hover_block = -1
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._answer_before_scroll = None
        position = event.position()
        x = int(position.x())
        left_button = event.button() == Qt.MouseButton.LeftButton
        if left_button and self._near_edge(x):
            self._drag_x = x
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if not left_button:
            return
        line = self._block_at(int(position.y()))
        editor = self.editor
        if not editor.result_text(line):
            return
        scrollbar = editor.verticalScrollBar()
        previous_scroll = scrollbar.value()
        self._select(editor.document().findBlockByNumber(line))
        self.copy_selected(return_to_editor=True)
        if scrollbar.value() != previous_scroll:
            self._answer_before_scroll = line

    def _selected_block(self) -> QTextBlock:
        if self._selection is not None and self._selection.document() is self.editor.document():
            return self._selection.block()
        return self.editor.textCursor().block()

    def _select(self, block: QTextBlock) -> None:
        self._selection = QTextCursor(block)
        self._flash_timer.stop()
        self.update()

    def copy_selected(self, *, return_to_editor: bool = False) -> None:
        text = self.editor.result_text(self._selected_block().blockNumber())
        if not text:
            return
        self.copied.emit(text)
        if return_to_editor:
            self.editor.focus_at_cursor()
        else:
            self._flash_timer.start(700)
            self.update()

    def insert_selected_reference(self) -> None:
        ed = self.editor
        line = self._selected_block().blockNumber()
        if not ed.result_text(line):
            self.reference_rejected.emit("select_answer_to_reference")
        elif ed.isReadOnly():
            self.reference_rejected.emit("reference_read_only")
        elif ed.insert_reference(line):
            ed.focus_at_cursor()
        else:
            self.reference_rejected.emit("reference_earlier_answer")

    def step(self, forward: bool) -> None:
        """Move to the next or previous answer with Vim's j or k."""
        ed = self.editor
        block = self._selected_block()
        while True:
            block = block.next() if forward else block.previous()
            if not block.isValid():
                return
            if block.isVisible() and ed.result_text(block.blockNumber()):
                break
        self._select(block)
        if not ed.viewport().rect().contains(ed.cursorRect(self._selection)):
            ed.verticalScrollBar().setValue(block.firstLineNumber())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        # Keys stop here. Passed on to the sheet, they would run as vim commands.
        # panes.py reads vim mode's j, k and Enter before this.
        event.accept()

    def focusInEvent(self, event) -> None:  # noqa: N802
        self._select(self._selected_block())

    def focusOutEvent(self, event) -> None:  # noqa: N802
        if event.reason() not in (
            Qt.FocusReason.ActiveWindowFocusReason,
            Qt.FocusReason.PopupFocusReason,
            Qt.FocusReason.MenuBarFocusReason,
        ):
            self.clear_selection()
        self.update()

    def clear_selection(self) -> None:
        self._selection = None
        self._answer_before_scroll = None
        self._flash_timer.stop()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        x = int(event.position().x())
        if event.button() != Qt.MouseButton.LeftButton or self._near_edge(x):
            super().mouseDoubleClickEvent(event)
            return
        # The first click may have scrolled the editor cursor into view.
        n = self._answer_before_scroll
        self._answer_before_scroll = None
        if n is None:
            n = self._block_at(int(event.position().y()))
        if self.editor.result_text(n):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._select(self.editor.document().findBlockByNumber(n))
            self.insert_selected_reference()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._finish_resize()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._finish_resize()
        super().hideEvent(event)

    def _finish_resize(self) -> None:
        if self._drag_x is not None:
            self._drag_x = None
            self.resized.emit(self.editor.results_width)

    def paintEvent(self, event) -> None:  # noqa: N802
        ed = self.editor
        theme = ed.theme
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(theme.bg))
        # The line between the sheet and its answers. A 1px strip inside the widget, not a
        # line on its edge: with 1.25x-style scaling an edge line can fall between pixels
        # and vanish, depending on the window size.
        divider = QColor(theme.muted)
        divider.setAlphaF(0.45)
        painter.fillRect(QRect(0, 0, 1, self.height()), divider)
        result = ed.result
        if result is None:
            return
        font = QFont(ed.font())
        bold = QFont(font)
        bold.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetrics(font)
        block = ed.firstVisibleBlock()
        offset = ed.contentOffset()
        focused = self.hasFocus()
        current = self._selected_block().blockNumber() if focused else ed.textCursor().blockNumber()
        flashing = focused and self._flash_timer.isActive()
        pad = 12
        height = fm.height()
        while block.isValid():
            geo = ed.blockBoundingGeometry(block).translated(offset)
            if geo.top() > event.rect().bottom():
                break
            n = block.blockNumber()
            top = int(geo.top())
            if focused and n == current and block.isVisible():
                painter.fillRect(QRect(1, top, self.width(), height), QColor(theme.selection))
            if n < len(result.lines) and block.isVisible():
                line = result.lines[n]
                if line.text:
                    rect = QRect(pad, top, self.width() - 2 * pad, height)
                    color = theme.result_hover if n in (self.hover_block, current) else theme.result
                    if n == current and flashing:
                        color = theme.accent
                    painter.setPen(QColor(color))
                    painter.setFont(bold if line.is_total else font)
                    shown = line.short or line.text  # $386.8M; hover and copy give it in full
                    text = fm.elidedText(shown, Qt.TextElideMode.ElideLeft, rect.width())
                    painter.drawText(
                        rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text
                    )
                    if line.is_total:
                        # a strip, not a line, for the same reason as the divider
                        painter.fillRect(
                            QRect(pad, top, self.width() - 2 * pad, 1), QColor(theme.border)
                        )
                elif line.diagnostic is not None:
                    size = max(12, height - 5)
                    marker = QRect(
                        self.width() - pad - size, top + (height - size) // 2, size, size
                    )
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QColor(theme.invalid_number))
                    painter.setFont(bold)
                    painter.drawEllipse(marker)
                    painter.drawText(marker, Qt.AlignmentFlag.AlignCenter, "!")
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            block = block.next()


class LineNumbers(QWidget):
    """Line numbers on the left, so "line12" is easy to find."""

    def __init__(self, editor: SheetEdit):
        super().__init__(editor)
        self.editor = editor

    def width_needed(self) -> int:
        digits = max(2, len(str(self.editor.blockCount())))
        return self.editor.fontMetrics().horizontalAdvance("9") * digits + 18

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        # a click selects the whole line, like in code editors
        n = self.editor.results._block_at(int(event.position().y()))
        if n < 0:
            return
        block = self.editor.document().findBlockByNumber(n)
        cur = QTextCursor(block)
        cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def paintEvent(self, event) -> None:  # noqa: N802
        ed = self.editor
        theme = ed.theme
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(theme.bg))
        font = QFont(ed.font())
        font.setPointSizeF(font.pointSizeF() * 0.85)
        painter.setFont(font)
        fm = QFontMetrics(ed.font())
        current = ed.textCursor().blockNumber()
        block = ed.firstVisibleBlock()
        offset = ed.contentOffset()
        while block.isValid():
            geo = ed.blockBoundingGeometry(block).translated(offset)
            if geo.top() > event.rect().bottom():
                break
            if block.isVisible() and geo.bottom() >= event.rect().top():
                n = block.blockNumber()
                painter.setPen(QColor(theme.text if n == current else theme.comment))
                rect = QRect(0, int(geo.top()), self.width() - 8, fm.height())
                painter.drawText(
                    rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(n + 1)
                )
            block = block.next()


class SheetScrollBar(QScrollBar):
    """A thin bar that shows while scrolling or under the mouse, then fades out.

    Find matches show as marks on it, so you can see where they are in the sheet.
    """

    HIDE_AFTER_MS = 1000

    def __init__(self, editor: SheetEdit):
        super().__init__(Qt.Orientation.Vertical, editor)
        self.setObjectName("sheetScroll")
        self.editor = editor
        self._hover = False
        self._pressed = False
        self.opacity = 0.0
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._set_opacity)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(self.HIDE_AFTER_MS)
        self._hide_timer.timeout.connect(lambda: self._fade_to(0.0))
        self.valueChanged.connect(lambda _v: self.reveal())

    def _set_opacity(self, value: float) -> None:
        self.opacity = float(value)
        self.update()

    def _fade_to(self, target: float) -> None:
        if self._hover or self._pressed:
            return
        self._fade.stop()
        self._fade.setStartValue(self.opacity)
        self._fade.setEndValue(target)
        self._fade.start()

    def reveal(self) -> None:
        self._fade.stop()
        self._set_opacity(1.0)
        self._hide_timer.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.reveal()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._hide_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._pressed = False
        self._hide_timer.start()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        theme = self.editor.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # find matches, always shown while there are any
        doc = self.editor.document()
        lines = max(1, doc.lastBlock().firstLineNumber() + doc.lastBlock().lineCount())
        color = QColor(theme.accent)
        color.setAlpha(200)
        for match in self.editor.find_matches():
            y = round(match.block().firstLineNumber() / lines * self.height())
            painter.fillRect(QRect(2, min(y, self.height() - 3), self.width() - 4, 3), color)
        if self.maximum() <= self.minimum() or self.opacity <= 0:
            return
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar, opt, QStyle.SubControl.SC_ScrollBarSlider, self
        )
        width = 8 if self._hover or self._pressed else 5
        rect = QRectF(self.width() - width - 2, handle.top() + 2, width, handle.height() - 4)
        color = QColor(theme.muted)
        color.setAlphaF(self.opacity * (0.9 if self._hover or self._pressed else 0.5))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(rect, width / 2, width / 2)


class CompletionDelegate(QStyledItemDelegate):
    """A completion row: the word, with the typed part in bold accent, and its kind as a pill."""

    BADGE_PAD = 7  # space between a kind's name and the edge of its pill

    def __init__(self, editor: SheetEdit):
        super().__init__(editor)
        self.editor = editor

    def _fonts(self) -> tuple[QFont, QFont, QFont]:
        font = QFont(self.editor.font())
        typed = QFont(font)
        typed.setWeight(QFont.Weight.DemiBold)
        small = QFont(font)
        small.setPointSizeF(font.pointSizeF() * 0.78)
        return font, typed, small

    def kind_colour(self, kind: str | None) -> str:
        """The colour the word has in a sheet, so the list and the text agree."""
        theme = self.editor.theme
        colours = {
            "variable": theme.variable,
            "function": theme.keyword,
            "currency": theme.unit,
            "unit": theme.unit,
            "keyword": theme.keyword,
        }
        return colours.get(kind or "", theme.muted)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        font, typed, small = self._fonts()
        word = QFontMetrics(typed).horizontalAdvance(index.data() or "")
        label = QFontMetrics(small).horizontalAdvance(self.editor.kind_label(index.data(KIND_ROLE)))
        return QSize(word + label + 2 * self.BADGE_PAD + 48, QFontMetrics(font).height() + 10)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        theme = self.editor.theme
        font, bold, small = self._fonts()
        rect = option.rect.adjusted(4, 1, -4, -1)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state & QStyle.StateFlag.State_Selected:
            # as in the sidebar: the selection colour with a thin accent outline
            ring = QColor(theme.accent)
            ring.setAlpha(70)
            painter.setPen(QPen(ring, 1))
            painter.setBrush(QColor(theme.selection))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        text_rect = rect.adjusted(9, 0, -6, 0)
        kind = index.data(KIND_ROLE)
        label = self.editor.kind_label(kind)
        small_fm = QFontMetrics(small)
        badge_width = small_fm.horizontalAdvance(label) + 2 * self.BADGE_PAD if label else 0

        # the word gets what the pill leaves, and is cut short with … if that isn't enough
        word_rect = text_rect.adjusted(0, 0, -(badge_width + 10 if label else 0), 0)
        word = index.data() or ""
        typed = len(self.editor.completion_prefix())
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        head = QFontMetrics(bold).elidedText(
            word[:typed], Qt.TextElideMode.ElideRight, max(0, word_rect.width())
        )
        painter.setFont(bold)
        painter.setPen(QColor(theme.accent))
        painter.drawText(word_rect, align, head)
        rest = word_rect.adjusted(QFontMetrics(bold).horizontalAdvance(head), 0, 0, 0)
        if head == word[:typed] and rest.width() > 0:
            tail = QFontMetrics(font).elidedText(
                word[typed:], Qt.TextElideMode.ElideRight, rest.width()
            )
            painter.setFont(font)
            painter.setPen(QColor(theme.text))
            painter.drawText(rest, align, tail)

        if label:
            colour = QColor(self.kind_colour(kind))
            width = badge_width
            height = small_fm.height() + 2
            badge = QRectF(
                text_rect.right() - width, text_rect.center().y() - height / 2 + 0.5, width, height
            )
            fill = QColor(colour)
            fill.setAlpha(36)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(badge, height / 2, height / 2)
            painter.setFont(small)
            painter.setPen(colour)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()


class SheetEdit(QPlainTextEdit):
    syntax_failed = Signal()
    evaluated = Signal(object)  # SheetResult
    copied = Signal(str)
    results_resized = Signal(int)
    vim_mode_changed = Signal(str)  # what the status bar shows: "" or "-- INSERT --"
    vim_pending_changed = Signal(str)  # keys typed so far, like "2d"
    vim_search = Signal(bool)  # / (True, forward) or ? (False)
    vim_command = Signal()
    vim_sheet_history = Signal(bool)  # Ctrl+I (forward) or Ctrl+O (back)
    vim_tab = Signal(bool, object)
    vim_window = Signal(str)  # the key after Ctrl+W, like "h"
    vim_indent = Signal(bool)

    def __init__(self, theme: Theme, parent: QWidget | None = None, *, plain_mode: bool = False):
        super().__init__(parent)
        self.theme = theme
        self.syntax = PLAIN if plain_mode else CALCULON
        self._document_read_only = False
        self._highlight_queue = HighlightQueue(self)
        self._highlight_queue.ready.connect(self._set_spans)
        self._highlight_queue.failed.connect(self._highlight_failed)
        self.rates = RateTable()
        self.config = Config()
        self.opts = FormatOptions()
        self.result: SheetResult | None = None
        self.results_width = 260
        self.show_line_numbers = True
        self._last_text: str | None = None
        self.vim = None  # side-vim's VimMode, made the first time vim mode is turned on
        self._vim_pending = ""
        self._vim_insert_start: QTextCursor | None = None
        self._vim_last_cursor: QTextCursor | None = None
        self._cursor_hint: tuple[int, str] | None = None
        # Vim's K acts when the key comes up. Until then these keep the tooltip that was
        # showing when K went down, and K's key code with it while K is down.
        self._tooltip_before_k: str | None = None
        self._k_down: tuple[int, str] | None = None
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setVerticalScrollBar(SheetScrollBar(self))
        self.setTabChangesFocus(False)
        self.setCenterOnScroll(False)
        self.highlighter = Highlighter(self, theme)
        self.highlighter.setDocument(self.document())
        self.kind_labels: dict[str, str] = {}
        # what Ctrl+T and Ctrl+L type, in the interface language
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
        kinds = {w: "keyword" for w in {k for k in KEYWORDS if len(k) > 2} | set(AGGREGATES)}
        kinds |= {w: "keyword" for w in UK.WORDS}
        kinds |= dict.fromkeys(MONTHS, "keyword")
        kinds |= dict.fromkeys(U.all_words(), "unit")
        kinds |= dict.fromkeys(KNOWN_CODES, "currency")
        kinds |= dict.fromkeys(set(FUNCTIONS) | ROUNDERS | set(UK.FUNCTIONS), "function")
        self._static_words = kinds
        self._variables: list[str] = []
        self.spell: SpellChecker | None = None
        # the Edit menu's actions, so the right-click menu has the same text, icons and keys
        self.menu_actions: dict[str, QAction] = {}
        # the spell check items in the right-click menu, in the interface language
        self.spell_texts = {
            "add": "Add to Dictionary",
            "ignore": "Ignore",
            "none": "No suggestions",
        }
        self.set_results_width(self.results_width)
        self.apply_theme(theme)

    def new_document(self, text: str, parent: QObject) -> QTextDocument:
        """A document for one sheet; it keeps that sheet's undo history."""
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
        doc.setDefaultFont(self.font())  # the zoom may have changed while it was away
        self.highlighter.spans = []
        self.highlighter.typing = NO_WORD
        self._highlight_queue.invalidate()
        self._last_text = None
        self.results.clear_selection()
        self.setDocument(doc)
        self._set_tab_width()  # a new document starts with Qt's 80px tabs
        self.highlighter.setDocument(doc)
        if self.syntax.highlight:
            self.highlighter.rehighlight()
        self._update_margins()
        self._refresh_matches()

    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.highlighter.set_theme(theme)
        with QSignalBlocker(self):
            self.highlighter.rehighlight()
        self.setStyleSheet(f"QPlainTextEdit {{ background: {theme.bg}; color: {theme.text}; }}")
        self._cursor_moved()
        self.results.update()
        self.gutter.update()

    @property
    def vocabulary(self) -> list[str]:
        """Words Calculon itself understands: units, currencies, keywords, functions."""
        return list(self._static_words)

    def set_spell_checker(self, checker: SpellChecker | None) -> None:
        """Underline misspelled words with `checker`; None turns spell check off."""
        self.spell = checker
        self._refresh_spelling()

    def _refresh_spelling(self, *, force: bool = False) -> None:
        enabled = not self._document_read_only and self.syntax.highlight is None
        check = self.spell.check if enabled and self.spell is not None else None
        if not force and check is None and self.highlighter.check is None:
            return
        self.highlighter.check = check
        self.highlighter.typing = self._typing_word() if check is not None else NO_WORD
        with QSignalBlocker(self):
            self.highlighter.rehighlight()

    def set_vim(self, on: bool) -> None:
        """Turn vim mode on or off."""
        if self.vim is None and not on:
            return
        if self.vim is None:
            from side_vim import VimMode

            self.vim = VimMode(self)
            self.vim.clipboard = True
            self.vim.escape_hook = self._vim_escape
            self.vim.search_hook = self.vim_search.emit
            self.vim.command_hook = self.vim_command.emit
            self.vim.window_hook = self.vim_window.emit
            self.vim.spell_hook = self._vim_spell
            self.vim.mode_changed.connect(self._vim_mode_changed)
            self.vim.pending_changed.connect(self.vim_pending_changed)
            self.vim.pending_changed.connect(self._remember_vim_pending)
            self.installEventFilter(self)
            self._completer.popup().installEventFilter(self)
            self.results.installEventFilter(self)
        if self.vim.enabled != on:
            self.vim.set_enabled(on)
            if not on:
                self._clear_pending_hint_key()
                self._clear_vim_insert_start()
                if self.results.hasFocus():
                    self.setFocus()
        # set_enabled(False) leaves vim's mode as it was, so the label goes here
        self.vim_mode_changed.emit(vim.label(self.vim.mode) if on else "")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        event_type = event.type()
        if watched is self.results and event_type == QEvent.Type.ToolTip and self.results.toolTip():
            self._cursor_hint = None
        if watched is self and event_type == QEvent.Type.FocusOut:
            self._clear_pending_hint_key()
        if watched is self and isinstance(event, QKeyEvent):
            if event_type == QEvent.Type.KeyRelease and self._k_down is not None:
                k_key, tooltip = self._k_down
                if event.key() == k_key and not event.isAutoRepeat():
                    # On macOS, Qt hides tooltips on key release before this handler runs.
                    self._clear_pending_hint_key()
                    self._toggle_cursor_hint(tooltip)
                    self._update_typing()
                    return True
            elif (
                event_type in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and event.text() != "K"
                and not Qt.Key.Key_Shift <= event.key() <= Qt.Key.Key_ScrollLock
            ):
                # Shortcuts can consume KeyPress after ShortcutOverride.
                self._clear_pending_hint_key()
        if (
            event_type in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and (watched is self or watched is self._completer.popup())
            and self.vim_on()
            and isinstance(event, QKeyEvent)
            and self._handle_vim_key(watched, event)
        ):
            return True
        return super().eventFilter(watched, event)

    def _handle_vim_key(self, watched: QObject, event: QKeyEvent) -> bool:
        from side_vim import Mode

        key = vim.mapped_key(event, self.vim)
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
        if visual and not self._vim_pending and key in ("<", ">"):
            event.accept()
            if pressed:
                self.vim_indent.emit(key == ">")
            return True
        if mode is Mode.INSERT and key in ("<C-u>", "<C-w>"):
            event.accept()
            if pressed:
                self._delete_vim_insert(word=key == "<C-w>")
            return True
        if watched is not self or mode is not Mode.NORMAL:
            return False
        if key in ("t", "T") and re.fullmatch(r"[0-9]*g", self._vim_pending):
            event.accept()
            if pressed:
                digits = self._vim_pending[:-1]
                self.vim.normal()
                self.vim_tab.emit(key == "t", int(digits) if digits else None)
            return True
        if self._vim_pending:
            return False
        if key in ("<C-o>", "<C-i>"):
            event.accept()
            if pressed:
                self.vim_sheet_history.emit(key == "<C-i>")
            return True
        if event.text() != "K":
            return False
        if not event.isAutoRepeat():
            if pressed:
                before, self._tooltip_before_k = self._tooltip_before_k, None
                shown = visible_tooltip() if before is None else before
                self._k_down = event.key(), shown
            else:
                # On macOS, Qt hides the tooltip before the KeyPress gets here
                self._tooltip_before_k = visible_tooltip()
        return pressed

    def _vim_mode_changed(self, mode: Mode) -> None:
        from side_vim import Mode

        self._clear_pending_hint_key()
        self._clear_vim_insert_start()
        if mode is Mode.INSERT:
            self._track_vim_insert_start()
        self.vim_mode_changed.emit(vim.label(mode))
        self._update_typing()

    def _clear_vim_insert_start(self) -> None:
        self._vim_insert_start = None
        self._vim_last_cursor = None

    def _track_vim_insert_start(self) -> None:
        cursor = self.textCursor()
        last = self._vim_last_cursor
        # A text edit moves both the editor's cursor and the saved copy. Navigation moves
        # only the editor's cursor.
        if (
            last is None
            or cursor.document() != last.document()
            or cursor.position() != last.position()
        ):
            start = QTextCursor(cursor)
            start.clearSelection()
            start.setKeepPositionOnInsert(True)
            self._vim_insert_start = start
        self._vim_last_cursor = cursor

    def _remember_vim_pending(self, text: str) -> None:
        self._vim_pending = text

    def dismiss_cursor_hint(self) -> None:
        """Hide the hint opened by Vim's K."""
        if self._cursor_hint is not None and QToolTip.text() == self._cursor_hint[1]:
            QToolTip.hideText()
        self._cursor_hint = None

    def _clear_pending_hint_key(self) -> None:
        self._k_down = None
        self._tooltip_before_k = None

    def _toggle_cursor_hint(self, visible_text: str) -> None:
        """Show or hide the hint at the cursor. visible_text is the tooltip that was
        showing when K went down."""
        cursor = self.textCursor()
        pos = self.cursorRect().center()
        if self._cursor_hint is not None and visible_text == self._cursor_hint[1]:
            text = visible_text
        else:
            text = self.hint_at(pos) or self.result_warning(cursor.blockNumber())
        if not text:
            return
        if visible_text == text:
            QToolTip.hideText()
            self._cursor_hint = None
            return
        viewport = self.viewport()
        QToolTip.showText(viewport.mapToGlobal(pos), text, viewport)
        self._cursor_hint = cursor.position(), text

    def vim_on(self) -> bool:
        return self.vim is not None and self.vim.enabled

    def vim_insert(self) -> bool:
        """True when vim mode is off or in Insert mode: keys type text as usual."""
        if not self.vim_on():
            return True
        from side_vim import Mode

        return self.vim.mode is Mode.INSERT

    def vim_reset(self) -> None:
        """Another sheet is open: start it in Normal mode, like opening a file in vim."""
        if self.vim_on():
            self._clear_pending_hint_key()
            self.vim.set_enabled(True)

    def vim_accept_search(self, text: str, forward: bool) -> None:
        """Enter in the find bar: back to Normal mode, then jump like vim's / or ?."""
        if self.vim_on():
            self.vim.normal()
            self.vim.set_search(text, forward)

    def _vim_escape(self) -> bool:
        """Esc closes the autocomplete list before vim sees it."""
        popup = self._completer.popup()
        if popup.isVisible():
            popup.hide()
            return True
        return False

    def setReadOnly(self, read_only: bool) -> None:  # noqa: N802
        # the help sheet and the trash are read-only: nothing there to fix
        changed = read_only != self._document_read_only
        self._document_read_only = read_only
        super().setReadOnly(read_only)
        if changed:
            self._refresh_spelling()

    def _typing_word(self) -> tuple[int, int]:
        """(block, start) of the word being typed, the one the cursor touches. NO_WORD
        if there's none, or vim mode is outside Insert mode."""
        if not self.vim_insert():
            return NO_WORD
        cur = self.textCursor()
        at = cur.positionInBlock()
        for start, end, _word in words(cur.block().text()):
            if start <= at <= end:
                return cur.blockNumber(), start
        return NO_WORD

    def _rehighlight_blocks(self, *numbers: int) -> None:
        doc = self.document()
        self.blockSignals(True)
        try:
            for n in set(numbers):
                block = doc.findBlockByNumber(n)
                if n >= 0 and block.isValid():
                    self.highlighter.rehighlightBlock(block)
        finally:
            self.blockSignals(False)

    def set_engine(self, rates: RateTable, config: Config, opts: FormatOptions) -> None:
        self.rates, self.config, self.opts = rates, config, opts
        if self.syntax == CALCULON:
            self._last_text = None
            self.recalculate()

    @property
    def calculating(self) -> bool:
        return self.syntax == CALCULON

    def set_syntax(self, syntax: Syntax) -> None:
        if syntax == self.syntax:
            return
        self.syntax = syntax
        self._timer.stop()
        self._highlight_queue.invalidate()
        self._last_text = None
        self.highlighter.spans = []
        if not self.calculating:
            if self.results.hasFocus():
                self.setFocus()
            self._completer.popup().hide()
            QToolTip.hideText()
            self.dismiss_cursor_hint()
            self.results.clear_selection()
            self.result = None
            self.results.refresh_tooltip()
            self._variables = []
        self._refresh_spelling(force=True)
        self.results.setHidden(not self.calculating)
        self._update_margins()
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
        right = self.results_width if self.calculating else 0
        self.setViewportMargins(left, 0, right, 0)
        self._place_results()

    def setFont(self, font: QFont) -> None:  # noqa: N802
        super().setFont(font)
        self.document().setDefaultFont(font)
        self._set_tab_width()
        self.document().setDocumentMargin(DOCUMENT_MARGIN)
        self._update_margins()
        self.results.update()

    def _set_tab_width(self) -> None:
        self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 4)

    def _schedule(self) -> None:
        if self.syntax.highlight:
            self._highlight_queue.invalidate()
            if self.document().blockCount() != len(self.highlighter.spans):
                self.highlighter.spans = []
            self._last_text = None
            self._timer.start(100)
            return
        if self.syntax == PLAIN:
            return
        # long sheets: wait for a pause in typing so keystrokes never lag
        blocks = self.document().blockCount()
        self._timer.setInterval(0 if blocks < 150 else min(250, blocks // 2))
        self._timer.start()

    def recalculate(self) -> None:
        if self.syntax == PLAIN:
            return
        text = sheet_text(self.document())
        if text == self._last_text:
            return
        self._last_text = text
        if self.syntax.highlight:
            self._highlight_queue.submit(self.syntax.highlight, text)
            return
        self.result = evaluate_sheet(text, self.rates, self.config, self.opts)
        self._set_spans([line.spans for line in self.result.lines])
        self._variables = self.result.variables
        self.results.refresh_tooltip()
        self.results.update()
        self.evaluated.emit(self.result)

    def _highlight_failed(self) -> None:
        self._set_spans([])
        self.syntax_failed.emit()

    def _set_spans(self, new: Highlights) -> None:
        old = self.highlighter.spans
        self.highlighter.spans = new
        doc = self.document()
        with QSignalBlocker(self):
            if self.syntax.highlight and (not old or len(old) != len(new)):
                self.highlighter.rehighlight()
                return
            for n, spans in enumerate(new):
                if n >= len(old) or old[n] != spans:
                    block = doc.findBlockByNumber(n)
                    if block.isValid():
                        self.highlighter.rehighlightBlock(block)

    def result_text(self, block_number: int) -> str:
        if self.result is None or not 0 <= block_number < len(self.result.lines):
            return ""
        return self.result.lines[block_number].text

    def result_warning(self, block_number: int) -> str:
        if self.result is None or not 0 <= block_number < len(self.result.lines):
            return ""
        diagnostic = self.result.lines[block_number].diagnostic
        return self._diagnostic_text(diagnostic) if diagnostic is not None else ""

    def _diagnostic_text(self, diagnostic: Diagnostic) -> str:
        template = tr(self.opts.lang, diagnostic.template)
        if diagnostic == INPUT_WARNINGS["invalid_number"]:
            return diagnostic.render(template, sample=number_sample(self.opts.number_style))
        return diagnostic.render(template)

    def current_result(self) -> str:
        return self.result_text(self.textCursor().blockNumber())

    def focus_at_cursor(self) -> None:
        self.setFocus()
        self.ensureCursorVisible()

    def text_with_results(self) -> str:
        lines = sheet_text(self.document()).split("\n")
        width = max((len(line) for line in lines), default=0)
        out = []
        for n, line in enumerate(lines):
            res = self.result_text(n)
            out.append(f"{line.ljust(width)}  = {res}" if res else line)
        return "\n".join(out)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_results()

    def _place_results(self) -> None:
        vr = self.viewport().geometry()
        if self.calculating:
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

    def _update_typing(self) -> None:
        """Leaving a word, or Insert mode, shows whether the word is misspelled."""
        if self.highlighter.check is None:
            return
        old, new = self.highlighter.typing, self._typing_word()
        if new != old:
            self.highlighter.typing = new
            self._rehighlight_blocks(old[0], new[0])

    def _cursor_moved(self) -> None:
        if self.vim_on() and self.vim_insert():
            self._track_vim_insert_start()
        if self._cursor_hint is not None and self.textCursor().position() != self._cursor_hint[0]:
            self.dismiss_cursor_hint()
        self._update_typing()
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
        if self._document_read_only:
            return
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
        marker = self.syntax.comment
        if self._document_read_only or not marker:
            return
        prefix = marker + " "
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
        uncomment = all(t.lstrip().startswith(marker) for t in texts if t.strip())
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
                n = len(prefix) if rest.startswith(prefix) else len(marker)
                c.setPosition(b.position() + indent + n, QTextCursor.MoveMode.KeepAnchor)
                c.removeSelectedText()
            else:
                c.insertText(prefix)
        edit.endEditBlock()

    def set_find(self, needle: str) -> None:
        """Highlight every place `needle` appears (any case); empty clears it."""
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
        """(number of the selected match, from 1, or 0; how many there are)."""
        cur = self.textCursor()
        for n, m in enumerate(self._matches, 1):
            if (m.selectionStart(), m.selectionEnd()) == (cur.selectionStart(), cur.selectionEnd()):
                return n, len(self._matches)
        return 0, len(self._matches)

    def find_next(self, backward: bool = False, start: int | None = None) -> None:
        """Select the next match after the cursor (or `start`), going round at the end."""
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
        cur = self.textCursor()
        text = cur.block().text()[: cur.positionInBlock()]
        m = WORD_RE.search(text)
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
        """Type `word` at the cursor, with a space before it if it needs one."""
        if self.isReadOnly():
            return
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.removeSelectedText()
        text = cur.block().text()
        before, after = text[: cur.positionInBlock()], text[cur.positionInBlock() :]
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
        """A reference to the answer above, or to line N if N was just typed."""
        if self.isReadOnly():
            return
        cur = self.textCursor()
        if not cur.hasSelection():
            m = LINE_NUMBER_RE.search(cur.block().text()[: cur.positionInBlock()])
            if m:
                cur.movePosition(
                    QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(m.group())
                )
                cur.insertText(f"{self.words['line']}{m.group()}")
                self.setTextCursor(cur)
                return
        self.insert_word(self.words["prev"])

    def insert_reference(self, block_number: int) -> bool:
        """Put a reference to an earlier line's answer at the cursor; False if it can't."""
        if self.isReadOnly() or not 0 <= block_number < self.textCursor().blockNumber():
            return False
        self.insert_word(f"{self.words['line']}{block_number + 1}")
        return True

    def hint_at(self, pos: QPoint) -> str:
        """Return the warning or variable value under a viewport position."""
        if self.result is None:
            return ""
        cur = self.cursorForPosition(pos)
        block = cur.block()
        n = block.blockNumber()
        if n >= len(self.result.lines):
            return ""
        at = cur.positionInBlock()
        line = self.result.lines[n]
        hints = [
            (start, end, self._diagnostic_text(INPUT_WARNINGS[kind]))
            for start, end, kind in line.spans
            if kind in INPUT_WARNINGS
        ]
        offsets = text_offsets(block.text())
        for start, end, text in hints + line.hints:
            if end >= len(offsets):
                continue  # recalculation may still be scheduled after an edit
            start, end = offsets[start], offsets[end]
            if not start <= at <= end:
                continue
            first = QTextCursor(block)
            first.setPosition(block.position() + start)
            last = QTextCursor(block)
            last.setPosition(block.position() + end)
            a, b = self.cursorRect(first), self.cursorRect(last)
            if a.top() != b.top():  # wrapped onto two rows: close enough
                return text
            if a.left() <= pos.x() <= b.right() and a.top() <= pos.y() <= a.bottom():
                return text
        return ""

    def misspelled_at(self, pos: QPoint) -> QTextCursor | None:
        """The misspelled word under `pos` (viewport coordinates), selected, or None."""
        return self.misspelled_word(self.cursorForPosition(pos))

    def misspelled_word(self, cur: QTextCursor) -> QTextCursor | None:
        """The misspelled word `cur` is in or touches, selected, or None."""
        if self.highlighter.check is None:
            return None
        block, at = cur.block(), cur.positionInBlock()
        for start, end in self.highlighter.misspelled(block.blockNumber(), block.text()):
            if start <= at <= end:
                word = QTextCursor(block)
                word.setPosition(block.position() + start)
                word.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
                return word
        return None

    def spelling_actions(self, word: QTextCursor, parent: QObject) -> list[QAction]:
        """Suggestions for the misspelled `word`, then Add to Dictionary and Ignore."""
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
        """Put the suggestions for `word`, then Add to Dictionary and Ignore, into
        `menu`. Returns the suggestions."""
        actions = self.spelling_actions(word, menu)
        menu.addActions(actions[:-2])
        menu.addSeparator()
        menu.addActions(actions[-2:])
        return [act for act in actions[:-2] if act.isEnabled()]  # not "No suggestions"

    def misspelled_starts(self) -> list[int]:
        """Where each misspelled word starts, as positions in the sheet, in order."""
        starts = []
        block = self.document().firstBlock()
        while block.isValid():
            found = self.highlighter.misspelled(block.blockNumber(), block.text())
            starts += [block.position() + start for start, _ in found]
            block = block.next()
        return starts

    def _vim_spell(self, command: str, count: int | None) -> None:
        """vim's spelling commands, on the misspelled words spell check underlines."""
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
        """]s and [s: on to the next or previous misspelled word, round past the end."""
        starts = self.misspelled_starts()
        if not starts:
            return
        at = self.textCursor().position()
        for _ in range(count):
            if forward:
                at = starts[bisect_right(starts, at) % len(starts)]
            else:
                at = starts[bisect_left(starts, at) - 1]  # -1 is the last one
        cur = self.textCursor()
        cur.setPosition(at)
        self.setTextCursor(cur)

    def _suggest(self, word: QTextCursor, count: int | None) -> None:
        """z= shows the suggestions; 1 to 9 picks one. 2z= takes the second straight
        away, as in vim."""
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
        self._refresh_spelling()  # the same word may be underlined elsewhere

    def _menu_state(self) -> dict[str, bool]:
        """Which right-click items can do something right now."""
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
        """The right-click menu for `pos` (viewport coordinates).

        Spelling suggestions come first when `pos` is on a misspelled word. The rest
        copies the Edit menu's items, so it has the same text, icons and keys.
        """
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
                # the text after a tab shows as the shortcut, without claiming the key
                shortcut = source.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                text = f"{source.text()}\t{shortcut}" if shortcut else source.text()
                act = menu.addAction(source.icon(), text)
                act.setEnabled(state.get(key, True))
                act.triggered.connect(lambda _=False, a=source: a.trigger())
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            pos = self.cursorRect().center()
            where = self.viewport().mapToGlobal(pos)
        else:
            pos, where = event.pos(), event.globalPos()
            # like most editors: a click outside the selection moves the cursor there, so
            # Comment Line and Copy Line Result act on the line you clicked
            cur, at = self.textCursor(), self.cursorForPosition(pos).position()
            if not (cur.hasSelection() and cur.selectionStart() <= at <= cur.selectionEnd()):
                self.setTextCursor(self.cursorForPosition(pos))
        self.show_menu(self.context_menu(pos), where)

    def show_menu(self, menu: QMenu, where: QPoint) -> None:
        """Open `menu` at `where` (screen coordinates) and wait for a pick."""
        screen = QGuiApplication.screenAt(where) or self.screen()
        icons.show_in_menu(menu)
        menu.exec(fit_menu(where, menu.sizeHint(), screen.availableGeometry()))
        menu.deleteLater()

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip:
            self._cursor_hint = None
            text = self.hint_at(event.pos())
            if text:
                QToolTip.showText(event.globalPos(), text, self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def _delete_vim_insert(self, *, word: bool) -> None:
        self._completer.popup().hide()
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        if cursor.hasSelection() or cursor.atBlockStart():
            self.delete_to_line_edge(forward=False)
            return

        position = cursor.position()
        start = cursor.block().position()
        if word:
            cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
            start = position - vim.previous_word_width(cursor.selectedText())
            cursor.setPosition(position)
        # The first press stops where Insert mode started. The next press deletes the older
        # text too, as Vim does with 'backspace=start'.
        if self._vim_insert_start is not None:
            insert_start = self._vim_insert_start.position()
            if start < insert_start < position:
                start = insert_start
        cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.setTextCursor(cursor)

    def delete_to_line_edge(self, forward: bool) -> None:
        """Delete from the cursor to the start (or end) of the line, as one undo step.

        At the very start of a line it joins the line above, like Backspace.
        """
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

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        line_edge = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        if event.modifiers() == line_edge and event.key() in (
            Qt.Key.Key_Backspace,
            Qt.Key.Key_Delete,
        ):
            self._completer.popup().hide()
            if not self.vim_insert():
                return  # a typing key: it changes text only in Insert mode, like Qt's own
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

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:  # noqa: N802
        super().inputMethodEvent(event)
        if text := event.commitString():
            self._complete_after_input(text)

    def _complete_after_input(self, text: str) -> None:
        if not self.calculating or self.isReadOnly():
            return
        popup = self._completer.popup()
        if not (text.isalnum() or text == "_"):
            popup.hide()
            return
        prefix = self._word_before_cursor()
        if len(prefix) < 2:
            popup.hide()
            return
        low = prefix.lower()
        kinds = self._static_words | dict.fromkeys(self._variables, "variable")
        words = sorted(
            (w for w in kinds if w.lower().startswith(low) and w.lower() != low),
            key=lambda w: (KIND_ORDER.index(kinds[w]), len(w), w.lower()),
        )
        self._words.clear()
        for w in words[:200]:
            item = QStandardItem(w)
            item.setData(kinds[w], KIND_ROLE)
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
