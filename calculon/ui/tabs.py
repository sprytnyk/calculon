from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QLabel, QTabBar, QToolButton

from ..storage import SheetStore
from ..workspace import HELP, NOTE, SHEET, TRASHED, Document, Workspace
from . import icons


def title(doc: Document, workspace: Workspace, tr) -> str:
    if doc.kind == HELP:
        return tr("help")
    if doc.kind == TRASHED:
        return f"{SheetStore.display_name(doc.key)} ({tr('trash')})"
    if doc.kind == NOTE and not doc.target:
        return doc.note.partition("\n")[0].strip()[:40] or tr("untitled")
    path = workspace.path(doc)
    name = SheetStore.display_name(doc.key) if doc.kind == SHEET else path.name
    parents = [
        other.parent.parts
        for d in workspace.documents
        if d is not doc and (other := workspace.path(d)) and other.name == path.name
    ]
    if not parents:
        return name
    parts = path.parent.parts
    for size in range(1, len(parts) + 1):
        suffix = parts[-size:]
        if all(parent[-size:] != suffix for parent in parents):
            return f"{name}  ·  {Path(*suffix)}"
    return name


class Tabs(QTabBar):
    def __init__(self, tr):
        super().__init__()
        self.tr = tr
        self.setObjectName("sheets")
        self.setDocumentMode(True)
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setMovable(True)
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._left = self.findChild(QToolButton, "ScrollLeftButton")
        self._right = self.findChild(QToolButton, "ScrollRightButton")
        for button in (self._left, self._right):
            button.clicked.disconnect()
            button.installEventFilter(self)
        self._left.clicked.connect(lambda: self.setCurrentIndex(self.currentIndex() - 1))
        self._right.clicked.connect(lambda: self.setCurrentIndex(self.currentIndex() + 1))
        self.currentChanged.connect(self._sync_arrows)

    def _sync_arrows(self) -> None:
        self._left.setEnabled(self.currentIndex() > 0)
        self._right.setEnabled(self.currentIndex() < self.count() - 1)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.EnabledChange:
            self._sync_arrows()
        return super().eventFilter(obj, event)

    def retranslate(self) -> None:
        for button, key in ((self._left, "previous_tab"), (self._right, "next_tab")):
            label = self.tr(key)
            button.setAccessibleName(label)
            button.setToolTip(label)

    def refresh(self, index: int, doc: Document, workspace: Workspace) -> None:
        label = title(doc, workspace, self.tr)
        if doc.kind == NOTE and doc.note:
            label = "•  " + label
        button = self.tabButton(index, self.ButtonPosition.RightSide)
        button.setIcon(icons.icon("close"))
        button.setToolTip(self.tr("close_tab"))
        self.setTabToolTip(index, str(workspace.path(doc) or label))
        self.setAccessibleTabName(index, label)
        self._label(index, label, doc.preview)

    def _label(self, index: int, title: str, preview: bool) -> None:
        side = self.ButtonPosition.LeftSide
        label = self.tabButton(index, side)
        if not preview:
            if label:
                self.setTabButton(index, side, None)
                label.deleteLater()
            self.setTabText(index, title.replace("&", "&&"))
            return
        if label is None:
            self.setTabText(index, "")
            label = QLabel(self)
            label.setContentsMargins(12, 0, 0, 0)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            font = label.font()
            font.setItalic(True)
            label.setFont(font)
            self.setTabButton(index, side, label)
        label.setText(label.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, 200))
        label.adjustSize()

    def render(self, workspace: Workspace) -> None:
        with QSignalBlocker(self):
            while self.count() > len(workspace.documents):
                self.removeTab(self.count() - 1)
            for index, doc in enumerate(workspace.documents):
                if index == self.count():
                    self.addTab("")
                    close = QToolButton(self)
                    close.setObjectName("tabClose")
                    close.setFixedSize(28, 20)
                    close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    close.clicked.connect(self._close_clicked)
                    self.setTabButton(index, self.ButtonPosition.RightSide, close)
                self.setTabData(index, doc)
                self.refresh(index, doc, workspace)
            if workspace.active:
                self.setCurrentIndex(workspace.documents.index(workspace.active))
        self._sync_arrows()
        self.updateGeometry()

    def _close_clicked(self) -> None:
        self.tabCloseRequested.emit(self.tabAt(self.sender().geometry().center()))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            index = self.tabAt(event.position().toPoint())
            if index >= 0:
                self.tabCloseRequested.emit(index)
            return
        super().mouseReleaseEvent(event)
