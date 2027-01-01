from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply

from .. import __repo__
from . import net

LATEST_URL = f"https://api.github.com/repos/{__repo__}/releases/latest"
MAX_BYTES = 1_000_000


def fetch_latest(parent: QObject, done: Callable[[bytes | None], None]) -> None:
    manager = QNetworkAccessManager(parent)
    reply = manager.get(net.request(LATEST_URL))

    def finish() -> None:
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            done(None)
        else:
            done(bytes(reply.read(MAX_BYTES)))

    reply.finished.connect(finish)
