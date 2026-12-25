from collections.abc import Callable

from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply

from .. import net


class ReleaseRepository:
    def __init__(self, manager: QNetworkAccessManager):
        self.manager = manager

    def fetch(self, url: str, done: Callable[[QNetworkReply], None]) -> None:
        reply = self.manager.get(net.request(url))
        reply.finished.connect(lambda: done(reply))

    @staticmethod
    def read(reply: QNetworkReply, limit: int) -> bytes | None:
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            return None
        return bytes(reply.read(limit).data())
