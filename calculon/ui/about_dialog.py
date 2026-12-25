import math

from PySide6.QtCore import QElapsedTimer, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QPen, QPixmap, QShowEvent
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..repositories.releases import ReleaseRepository
from ..updates import LATEST_URL, MAX_BYTES, Newer, Result, read_latest
from .theme import Theme

TURN_MS = 1568
CYCLE_MS = 1333
GROW = 250
SHORTEST = 20


def _ease(x: float) -> float:
    return x * x * (3 - 2 * x)


class Spinner(QWidget):
    def __init__(self, colour: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.colour = QColor(colour)
        self.setFixedSize(18, 18)
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

    def showEvent(self, event: QShowEvent) -> None:
        self._clock.start()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        ms = self._clock.elapsed() if self._clock.isValid() else 0
        cycle, phase = divmod(ms / CYCLE_MS, 1)
        head = _ease(min(phase * 2, 1)) * GROW
        tail = _ease(max(phase * 2 - 1, 0)) * GROW
        start = ms / TURN_MS * 360 + tail + cycle * GROW
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = 2.0
        pen = QPen(self.colour, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        box = QRectF(self.rect()).adjusted(width, width, -width, -width)
        p.drawArc(box, -math.floor(start * 16), -math.floor((head - tail + SHORTEST) * 16))


class AboutDialog(QDialog):
    def __init__(
        self,
        tr,
        theme: Theme,
        icon: QPixmap,
        parent: QWidget | None = None,
        *,
        releases: ReleaseRepository | None = None,
    ):
        super().__init__(parent)
        self.t = tr
        self.theme = theme
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("about"))

        picture = QLabel()
        picture.setPixmap(icon)
        picture.setAlignment(Qt.AlignmentFlag.AlignTop)
        text = QLabel(tr("about_text", version=__version__))
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setOpenExternalLinks(True)

        self.spinner = Spinner(theme.accent)
        self.status = QLabel(tr("update_checking"))
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setOpenExternalLinks(True)
        status_row = QHBoxLayout()
        status_row.addWidget(self.spinner)
        status_row.addWidget(self.status, 1)

        right = QVBoxLayout()
        right.addWidget(text)
        right.addLayout(status_row)
        top = QHBoxLayout()
        top.addWidget(picture)
        top.addLayout(right, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(buttons)

        self.releases = (
            releases if releases is not None else ReleaseRepository(QNetworkAccessManager(self))
        )
        self.check()

    def check(self) -> None:
        self.releases.fetch(LATEST_URL, self.finished_check)

    def finished_check(self, reply: QNetworkReply) -> None:
        body = self.releases.read(reply, MAX_BYTES)
        self.show_result(read_latest(body, __version__) if body is not None else "failed")

    def show_result(self, result: Result) -> None:
        self.spinner.hide()
        self.status.setStyleSheet("")
        if isinstance(result, Newer):
            self.status.setText(self.t("update_newer", version=result.version, url=result.url))
        elif result == "up_to_date":
            self.status.setText(self.t("update_none"))
            self.status.setStyleSheet(f"color: {self.theme.accent};")
        else:
            self.status.setText(self.t("update_failed"))
