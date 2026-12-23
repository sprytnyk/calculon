import logging
from contextlib import suppress

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot

from ..syntax import Highlight, Highlights

log = logging.getLogger(__name__)


class HighlightQueue(QObject):
    ready = Signal(object)
    failed = Signal()
    _finished = Signal(int, object)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._revision = 0
        self._busy = False
        self._pending: tuple[Highlight, str] | None = None
        self._finished.connect(self._receive)

    def invalidate(self) -> None:
        self._revision += 1
        self._pending = None

    def submit(self, highlight: Highlight, text: str) -> None:
        self.invalidate()
        if self._busy:
            self._pending = highlight, text
            return
        self._busy = True
        revision = self._revision

        def run() -> None:
            try:
                lines = highlight(text)
            except Exception:
                log.exception("Syntax highlighting failed")
                lines = None
            with suppress(RuntimeError):
                self._finished.emit(revision, lines)

        QThreadPool.globalInstance().start(run)

    @Slot(int, object)
    def _receive(self, revision: int, lines: Highlights | None) -> None:
        self._busy = False
        if self._pending:
            self.submit(*self._pending)
        elif revision == self._revision:
            if lines is None:
                self.failed.emit()
            else:
                self.ready.emit(lines)
