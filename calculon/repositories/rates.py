import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..engine import RatesError, RateTable

if TYPE_CHECKING:
    from PySide6.QtNetwork import QNetworkAccessManager

log = logging.getLogger(__name__)

MAX_BYTES = 2_000_000


def cache_file() -> Path:
    from ..paths import data_dir

    return data_dir() / "rates-cache.json"


@dataclass(frozen=True)
class RateCache:
    path: Path
    fallback: Path

    def load(self) -> tuple[RateTable, float]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            cached = data["table"]
            if not isinstance(cached, dict):
                raise RatesError("invalid rates cache")
            fetched_at = float(data["fetched_at"])
            table = RateTable.parse(json.dumps(cached), cached.get("source", ""))
        except OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError:
            pass
        else:
            return table, fetched_at
        try:
            return RateTable.parse(self.fallback.read_bytes(), "bundled snapshot"), 0.0
        except OSError, RatesError:
            log.warning("no bundled rates found at %s", self.fallback)
            return RateTable(), 0.0

    def save(self, table: RateTable, fetched_at: float) -> None:
        path = self.path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"fetched_at": fetched_at, "table": json.loads(table.to_json())}
            path.write_text(json.dumps(payload), encoding="utf-8")
        except OSError:
            log.warning("could not write the rates cache", exc_info=True)


def fetch_rates(
    manager: QNetworkAccessManager, url: str, done: Callable[[RateTable | None, str], None]
) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QNetworkReply, QNetworkRequest

    from . import net

    request = net.request(url)
    request.setAttribute(
        QNetworkRequest.Attribute.RedirectPolicyAttribute,
        QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy,
    )
    reply = manager.get(request)
    read_limit = MAX_BYTES + 1
    reply.setReadBufferSize(read_limit)
    deadline = QTimer(reply)
    deadline.setSingleShot(True)
    abort_reason = ""
    size_error = "rates response is too large"

    def abort(reason: str) -> None:
        nonlocal abort_reason
        abort_reason = reason
        reply.abort()

    def abort_if_oversized() -> None:
        if reply.bytesAvailable() > MAX_BYTES:
            abort(size_error)

    def finish() -> None:
        deadline.stop()
        reply.deleteLater()
        if abort_reason or reply.error() != QNetworkReply.NetworkError.NoError:
            done(None, abort_reason or reply.errorString())
            return
        body = reply.read(read_limit)
        if len(body) > MAX_BYTES:
            done(None, size_error)
            return
        try:
            table = RateTable.parse(bytes(body), request.url().host())
        except RatesError as exc:
            done(None, str(exc))
            return
        done(table, "")

    deadline.timeout.connect(lambda: abort("rates request timed out"))
    reply.readyRead.connect(abort_if_oversized)
    reply.finished.connect(finish)
    deadline.start(net.TIMEOUT_MS)
