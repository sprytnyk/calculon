import logging
import time
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from ..engine import RateTable

if TYPE_CHECKING:
    from ..repositories.rates import RateCache

log = logging.getLogger(__name__)

STALE_AFTER = 24 * 3600
type RateCallback = Callable[[RateTable | None, str], None]
type RateFetcher = Callable[[str, RateCallback], None]


class RatesService:
    def __init__(
        self,
        cache: RateCache,
        fetch: RateFetcher,
        *,
        changed: Callable[[], None],
        status_changed: Callable[[], None],
        clock: Callable[[], float] = time.time,
    ):
        self._cache = cache
        self._fetch = fetch
        self._changed = changed
        self._status_changed = status_changed
        self._clock = clock
        self.error = ""
        self.busy = False
        self._pending: list[str] = []
        self._superseded = False
        self.table, self.fetched_at = cache.load()

    def stale(self) -> bool:
        return self._clock() - self.fetched_at > STALE_AFTER

    def refresh(self, sources: list[str], *, replace: bool = False) -> None:
        if self.busy and not replace:
            return
        self._pending = list(sources)
        self.error = ""
        if self.busy:
            self._superseded = True
            return
        self.busy = True
        self._status_changed()
        self._next()

    def _next(self) -> None:
        if not self._pending:
            self.busy = False
            self._status_changed()
            return
        url = self._pending.pop(0)
        self._fetch(url, partial(self._source_finished, url))

    def _source_finished(self, url: str, table: RateTable | None, error: str) -> None:
        if self._superseded:
            self._superseded = False
            self._next()
            return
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
        self._changed()
        self._status_changed()
