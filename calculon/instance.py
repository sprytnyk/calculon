import json
from hashlib import sha256
from pathlib import Path

from PySide6.QtCore import QLockFile, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class Instance(QLocalServer):
    requested = Signal(list)

    def start(self, directory: Path, paths: list[str]) -> bool:
        directory.mkdir(parents=True, exist_ok=True)
        name = "calculon-" + sha256(str(directory.resolve()).encode()).hexdigest()[:24]
        lock = QLockFile(str(directory / "startup.lock"))
        if not lock.tryLock(3000):
            raise OSError(f"Cannot lock {lock.fileName()}")
        try:
            if self._forward(name, paths):
                return False
            self.setSocketOptions(self.SocketOption.UserAccessOption)
            if not self.listen(name):
                raise OSError(self.errorString())
            return True
        finally:
            lock.unlock()

    def _forward(self, name: str, paths: list[str]) -> bool:
        client = QLocalSocket()
        client.connectToServer(name)
        if not client.waitForConnected(3000):
            errors = QLocalSocket.LocalSocketError
            if client.error() == errors.ConnectionRefusedError:
                self.removeServer(name)
            elif client.error() != errors.ServerNotFoundError:
                raise OSError(client.errorString())
            return False

        data = json.dumps(paths).encode() + b"\n"
        if client.write(data) != len(data):
            raise OSError(client.errorString())
        while client.bytesToWrite():
            if not client.waitForBytesWritten(3000):
                raise OSError(client.errorString())
        client.disconnectFromServer()
        return True

    def accept_requests(self) -> None:
        self.newConnection.connect(self._receive)
        self._receive()

    def _receive(self) -> None:
        while self.hasPendingConnections():
            client = self.nextPendingConnection()
            client.disconnected.connect(client.deleteLater)
            client.readyRead.connect(self._ready)
            self._read(client)

    def _ready(self) -> None:
        self._read(self.sender())

    def _read(self, client: QLocalSocket) -> None:
        if not client.canReadLine():
            return
        data = bytes(client.readLine())
        client.disconnectFromServer()
        try:
            paths = json.loads(data)
        except ValueError:
            return
        if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
            self.requested.emit(paths)
