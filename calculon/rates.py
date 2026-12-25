import logging
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal

from .engine import RateTable
from .paths import FALLBACK_RATES, data_dir
from .repositories.rates import RateCache, request_rates

if TYPE_CHECKING:
    from PySide6.QtNetwork import QNetworkAccessManager

log = logging.getLogger(__name__)

STALE_AFTER = 24 * 3600
CHECK_EVERY_MS = 60 * 60 * 1000
MAX_BYTES = 2_000_000


def fetch_rates(
    manager: QNetworkAccessManager, url: str, done: Callable[[RateTable | None, str], None]
) -> None:
    request_rates(manager, url, done, MAX_BYTES)


def cache_file() -> Path:
    return data_dir() / "rates-cache.json"


class RatesService(QObject):
    changed = Signal()
    status_changed = Signal()

    def __init__(
        self,
        sources: list[str],
        parent: QObject | None = None,
        *,
        cache: RateCache | None = None,
        clock: Callable[[], float] = time.time,
        fetch: Callable = fetch_rates,
    ):
        super().__init__(parent)
        self.sources = sources
        self._cache = cache if cache is not None else RateCache(cache_file(), FALLBACK_RATES)
        self._clock = clock
        self._fetch = fetch
        self.error = ""
        self.busy = False
        self._net: QNetworkAccessManager | None = None
        self._pending: list[str] = []
        self.table, self.fetched_at = self._cache.load()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_if_stale)
        self._timer.start(CHECK_EVERY_MS)

    def set_sources(self, sources: list[str]) -> None:
        if sources != self.sources:
            self.sources = sources
            self.refresh()

    def refresh_if_stale(self) -> None:
        if self._clock() - self.fetched_at > STALE_AFTER:
            self.refresh()

    def refresh(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.error = ""
        self._pending = list(self.sources)
        self.status_changed.emit()
        self._next()

    def _next(self) -> None:
        if not self._pending:
            self.busy = False
            self.status_changed.emit()
            return
        if self._net is None:
            from PySide6.QtNetwork import QNetworkAccessManager

            self._net = QNetworkAccessManager(self)
        url = self._pending.pop(0)
        self._fetch(self._net, url, partial(self._source_finished, url))

    def _source_finished(self, url: str, table: RateTable | None, error: str) -> None:
        if table is None:
            self.error = error
            log.info("rates from %s failed: %s", url, error)
            self._next()
            return
        self.table = table
        self.fetched_at = self._clock()
        self.error = ""
        self._pending = []
        self.busy = False
        self._cache.save(self.table, self.fetched_at)
        self.changed.emit()
        self.status_changed.emit()
