from PySide6.QtCore import QObject, QTimer, Signal

from ..paths import FALLBACK_RATES
from ..repositories.rates import RateCache, cache_file, fetch_rates
from ..services.rates import RateCallback, RateFetcher, RatesService

CHECK_EVERY_MS = 60 * 60 * 1000


def rate_fetcher(parent: QObject) -> RateFetcher:
    manager = None

    def fetch(url: str, done: RateCallback) -> None:
        nonlocal manager
        if manager is None:
            from PySide6.QtNetwork import QNetworkAccessManager

            manager = QNetworkAccessManager(parent)
        fetch_rates(manager, url, done)

    return fetch


class RatesController(QObject):
    changed = Signal()
    status_changed = Signal()

    def __init__(
        self,
        sources: list[str],
        parent: QObject | None = None,
        *,
        cache: RateCache | None = None,
        fetch: RateFetcher | None = None,
    ):
        super().__init__(parent)
        self.sources = sources
        self.service = RatesService(
            cache if cache is not None else RateCache(cache_file(), FALLBACK_RATES),
            fetch if fetch is not None else rate_fetcher(self),
            changed=self.changed.emit,
            status_changed=self.status_changed.emit,
        )
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_if_stale)
        self._timer.start(CHECK_EVERY_MS)

    def set_sources(self, sources: list[str]) -> None:
        if sources != self.sources:
            self.sources = sources
            self.service.refresh(sources, replace=True)

    def refresh_if_stale(self) -> None:
        if self.service.stale():
            self.refresh()

    def refresh(self) -> None:
        self.service.refresh(self.sources)
