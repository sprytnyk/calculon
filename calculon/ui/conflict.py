from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..services.file_sync import Conflict


class ConflictNotice(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("conflictNotice")
        self.hide()
        layout = QVBoxLayout(self)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.buttons = QHBoxLayout()
        layout.addLayout(self.buttons)
        self.reload = QPushButton()
        self.save_copy = QPushButton()
        self.overwrite = QPushButton()
        for button in (self.reload, self.save_copy, self.overwrite):
            self.buttons.addWidget(button)

    def render(self, conflict: Conflict | None, tr) -> None:
        readable = conflict is not None and conflict.readable
        if conflict and conflict.error:
            message = tr("save_failed", error=conflict.error)
        else:
            message = tr("save_conflict" if readable else "save_copy_only")
        self.message.setText(message)
        self.reload.setVisible(readable)
        self.overwrite.setVisible(readable)
        self.reload.setText(tr("reload_from_disk"))
        self.save_copy.setText(tr("save_copy"))
        self.overwrite.setText(tr("overwrite_file"))

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            buttons = (self.reload, self.save_copy, self.overwrite)
            needed = sum(b.sizeHint().width() for b in buttons if not b.isHidden())
            narrow = needed + 2 * self.buttons.spacing() > self.width() - 24
            direction = QHBoxLayout.Direction
            self.buttons.setDirection(direction.TopToBottom if narrow else direction.LeftToRight)
        return super().event(event)
