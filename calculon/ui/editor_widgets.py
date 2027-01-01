import re
from collections.abc import Callable, Iterable, Iterator
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEasingCurve,
    QModelIndex,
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
    QColor,
    QFont,
    QFontMetrics,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QSyntaxHighlighter,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QScrollBar,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QStyleOptionViewItem,
    QWidget,
)

from ..engine.sheet import INPUT_WARNINGS
from ..services.spelling import misspelled
from .theme import Theme

if TYPE_CHECKING:
    from ..engine import LineResult
    from .editor import SheetEdit

SYMBOL_RUN = re.compile(r"[-=<>!+*|/&:~.^%]{2,}")
KIND_ROLE = Qt.ItemDataRole.UserRole + 1
NOT_PROSE = INPUT_WARNINGS.keys() | {"number", "unit", "variable", "keyword", "operator", "tag"}
NO_WORD = (-1, -1)


def text_offsets(text: str) -> range | list[int]:
    if all(ord(ch) <= 0xFFFF for ch in text):
        return range(len(text) + 1)
    offsets = [0]
    for ch in text:
        offsets.append(offsets[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return offsets


class Highlighter(QSyntaxHighlighter):
    def __init__(self, editor: SheetEdit, theme: Theme):
        super().__init__(editor)
        self.editor = editor
        self.spans: list[list[tuple[int, int, str]]] = []
        self.check: Callable[[str], bool] | None = None
        self.typing: tuple[int, int] = NO_WORD
        self.set_theme(theme)

    def update_spans(self, lines: list[LineResult]) -> None:
        old = self.spans
        self.spans = [line.spans for line in lines]
        self.rehighlight_blocks(
            n for n, spans in enumerate(self.spans) if n >= len(old) or old[n] != spans
        )

    def rehighlight_blocks(self, numbers: Iterable[int]) -> None:
        doc = self.document()
        with QSignalBlocker(self.editor):
            for n in numbers:
                if n >= 0 and (block := doc.findBlockByNumber(n)).isValid():
                    self.rehighlightBlock(block)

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
        }
        self.misspelled_color = QColor(theme.misspelled)
        self._warning_format = fmt(theme.number)
        self._warning_format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        self._warning_format.setUnderlineColor(QColor(theme.invalid_number))

    def _misspelled(self, n: int, text: str) -> list[tuple[int, int]]:
        if self.check is None:
            return []
        spans = self.spans[n] if n < len(self.spans) else []
        skip = [(a, b) for a, b, cls in spans if cls in NOT_PROSE]
        return misspelled(text, self.check, skip)

    def misspelled_ranges(self, block: QTextBlock) -> Iterator[tuple[int, int]]:
        text = block.text()
        found = self._misspelled(block.blockNumber(), text)
        if found:
            offsets = text_offsets(text)
            base = block.position()
            for start, end in found:
                yield base + offsets[start], base + offsets[end]

    def highlightBlock(self, text: str) -> None:
        block_number = self.currentBlock().blockNumber()
        spans = self.spans[block_number] if block_number < len(self.spans) else None
        if spans is None and (self.check is None or not self.editor.plain_mode):
            return
        offsets = text_offsets(text)
        if spans is not None:
            self._highlight_calculation(text, spans, offsets)
        for start, end in self._misspelled(block_number, text):
            if (block_number, start) == self.typing:
                continue
            left, right = offsets[start], offsets[end]
            char_format = self.format(left)
            char_format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            char_format.setUnderlineColor(self.misspelled_color)
            self.setFormat(left, right - left, char_format)

    def _highlight_calculation(
        self, text: str, spans: list[tuple[int, int, str]], offsets: range | list[int]
    ) -> None:
        for start, end, kind in spans:
            char_format = self.formats.get(kind)
            if char_format is not None and start < len(text):
                left, right = offsets[start], offsets[min(end, len(text))]
                self.setFormat(left, right - left, char_format)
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


def block_at(editor: SheetEdit, y: int) -> int:
    block = editor.firstVisibleBlock()
    offset = editor.contentOffset()
    while block.isValid():
        geo = editor.blockBoundingGeometry(block).translated(offset)
        if geo.top() <= y < geo.bottom():
            return block.blockNumber()
        if geo.top() > y:
            break
        block = block.next()
    return -1


class ResultsArea(QWidget):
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

    def sizeHint(self) -> QSize:
        return QSize(self.editor.results_width, 0)

    def _near_edge(self, x: int) -> bool:
        return x < 6

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        x = int(event.position().x())
        if self._drag_x is not None:
            width = self.editor.results_width - (x - self._drag_x)
            self.editor.set_results_width(width)
            return
        n = block_at(self.editor, int(event.position().y()))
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

    def leaveEvent(self, event) -> None:
        self.hover_block = -1
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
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
        line = block_at(self.editor, int(position.y()))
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

    def keyPressEvent(self, event: QKeyEvent) -> None:
        event.accept()

    def focusInEvent(self, event) -> None:
        self._select(self._selected_block())

    def focusOutEvent(self, event) -> None:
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

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        x = int(event.position().x())
        if event.button() != Qt.MouseButton.LeftButton or self._near_edge(x):
            super().mouseDoubleClickEvent(event)
            return
        n = self._answer_before_scroll
        self._answer_before_scroll = None
        if n is None:
            n = block_at(self.editor, int(event.position().y()))
        if self.editor.result_text(n):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._select(self.editor.document().findBlockByNumber(n))
            self.insert_selected_reference()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._finish_resize()

    def hideEvent(self, event: QHideEvent) -> None:
        self._finish_resize()
        super().hideEvent(event)

    def _finish_resize(self) -> None:
        if self._drag_x is not None:
            self._drag_x = None
            self.resized.emit(self.editor.results_width)

    def paintEvent(self, event) -> None:
        ed = self.editor
        theme = ed.theme
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(theme.bg))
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
                    shown = line.short or line.text
                    text = fm.elidedText(shown, Qt.TextElideMode.ElideLeft, rect.width())
                    painter.drawText(
                        rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text
                    )
                    if line.is_total:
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
    def __init__(self, editor: SheetEdit):
        super().__init__(editor)
        self.editor = editor

    def width_needed(self) -> int:
        digits = max(2, len(str(self.editor.blockCount())))
        return self.editor.fontMetrics().horizontalAdvance("9") * digits + 18

    def mousePressEvent(self, event: QMouseEvent) -> None:
        n = block_at(self.editor, int(event.position().y()))
        if n < 0:
            return
        block = self.editor.document().findBlockByNumber(n)
        cur = QTextCursor(block)
        cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def paintEvent(self, event) -> None:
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

    def enterEvent(self, event) -> None:
        self._hover = True
        self.reveal()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._hide_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self._hide_timer.start()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        theme = self.editor.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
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
    BADGE_PAD = 7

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
        theme = self.editor.theme
        colours = {
            "variable": theme.variable,
            "function": theme.keyword,
            "currency": theme.unit,
            "unit": theme.unit,
            "keyword": theme.keyword,
        }
        return colours.get(kind or "", theme.muted)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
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
