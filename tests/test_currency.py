import json
from decimal import Decimal
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QByteArray, QObject, QTimer, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from calculon.controllers.rates import RatesController
from calculon.engine.currency import RatesError, RateTable
from calculon.paths import FALLBACK_RATES
from calculon.repositories import rates
from calculon.repositories.rates import RateCache
from calculon.services.rates import STALE_AFTER, RatesService


def test_parse_frankfurter_v2_rates() -> None:
    table = RateTable.parse(
        '[{"date":"2026-11-16","base":"USD","quote":"EUR","rate":0.9},'
        '{"date":"2026-11-16","base":"USD","quote":"GBP","rate":0.8}]'
    )
    assert table.base == "USD"
    assert table.rates == {"USD": Decimal(1), "EUR": Decimal("0.9"), "GBP": Decimal("0.8")}


@pytest.mark.parametrize(
    "value",
    [
        '"NaN"',
        '"sNaN"',
        '"-NaN"',
        '"NaN123"',
        "NaN",
        '"Infinity"',
        '"-Infinity"',
        "Infinity",
        "-Infinity",
        "1e9999",
        "-1e9999",
        "0",
        "-1",
        '"invalid"',
    ],
)
def test_parse_skips_unusable_rates(value: str) -> None:
    table = RateTable.parse('{"rates": {"EUR": ' + value + ', "GBP": 0.8}}')
    assert table.rates == {"USD": Decimal(1), "GBP": Decimal("0.8")}

    with pytest.raises(RatesError, match="no usable rates in the document"):
        RateTable.parse('{"rates": {"EUR": ' + value + "}}")


@pytest.mark.parametrize("field,value", [("base", "<b>USD</b>"), ("updated", "Infinity")])
def test_rates_reject_invalid_metadata(field, value) -> None:
    with pytest.raises(RatesError, match="invalid"):
        RateTable.parse(json.dumps({"rates": {"EUR": 0.9}, field: value}))


@pytest.mark.parametrize("success", [True, False])
def test_rates_retry_uses_injected_clock_and_cache(success):
    cache = Mock(spec=RateCache)
    original = RateTable()
    cache.load.return_value = original, 10
    clock = Mock(return_value=10 + STALE_AFTER)
    requests = []
    events = []

    def fetch(url, done):
        requests.append((url, done))

    service = RatesService(
        cache,
        fetch,
        clock=clock,
        changed=lambda: events.append("changed"),
        status_changed=lambda: events.append("busy" if service.busy else "idle"),
    )
    assert not service.stale()
    clock.return_value += 1
    assert service.stale()
    service.refresh(["first", "second"])
    service.refresh(["ignored"])
    assert len(requests) == 1
    primary, finish_primary = requests[0]
    assert primary == "first"
    finish_primary(None, "offline")
    assert len(requests) == 2
    fallback, finish_fallback = requests[1]
    assert fallback == "second"
    cache.save.assert_not_called()
    assert events == ["busy"]
    if success:
        table = RateTable()
        finish_fallback(table, "")
        cache.save.assert_called_once_with(table, clock.return_value)
        assert service.table is table
        assert not service.stale() and not service.error
        assert events == ["busy", "changed", "idle"]
    else:
        finish_fallback(None, "unavailable")
        cache.save.assert_not_called()
        assert service.table is original
        assert service.stale() and service.error == "unavailable"
        assert events == ["busy", "idle"]
    assert not service.busy


@pytest.mark.parametrize("old_reply", [None, RateTable()])
def test_source_change_during_refresh_uses_only_latest_settings(app, old_reply):
    cache = Mock(spec=RateCache)
    cached = RateTable()
    cache.load.return_value = cached, 0
    requests = []
    controller = RatesController(
        ["old", "fallback"], cache=cache, fetch=lambda url, done: requests.append((url, done))
    )
    published = []
    controller.changed.connect(lambda: published.append(controller.service.table))
    controller.refresh()
    controller.set_sources(["intermediate"])
    controller.set_sources(["new"])
    controller.refresh()
    requests[0][1](old_reply, "offline" if old_reply is None else "")
    assert [url for url, _ in requests] == ["old", "new"]
    assert controller.service.table is cached
    assert not published
    cache.save.assert_not_called()
    latest = RateTable()
    requests[1][1](latest, "")
    assert published == [latest]
    assert controller.service.table is latest
    cache.save.assert_called_once_with(latest, controller.service.fetched_at)
    assert not controller.service.busy


class FakeRatesReply(QObject):
    readyRead = Signal()
    finished = Signal()

    def __init__(self, body: bytes = b"") -> None:
        super().__init__()
        self.body = body
        self.buffer_size = 0
        self.aborted = False

    def setReadBufferSize(self, size: int) -> None:
        self.buffer_size = size

    def bytesAvailable(self) -> int:
        return len(self.body)

    def read(self, size: int) -> QByteArray:
        return QByteArray(self.body[:size])

    def error(self) -> QNetworkReply.NetworkError:
        return QNetworkReply.NetworkError.NoError

    def abort(self) -> None:
        self.aborted = True
        self.finished.emit()


@pytest.mark.parametrize("failure", ["oversize", "timeout", "timestamp"])
def test_bad_rate_reply_uses_fallback(app, monkeypatch, tmp_path, failure) -> None:
    primary = FakeRatesReply(b'{"rates":{"EUR":0.9},"updated":"Infinity"}')
    fallback = FakeRatesReply(b'{"rates":{"EUR":0.8}}')
    replies = iter((primary, fallback))
    requests = []

    def get(_manager, request):
        requests.append(request)
        return next(replies)

    cache = tmp_path / "rates.json"
    monkeypatch.setattr(rates, "MAX_BYTES", 100)
    controller = RatesController(
        ["https://primary.invalid/rates", "https://fallback.invalid/rates"],
        cache=RateCache(cache, FALLBACK_RATES),
    )
    monkeypatch.setattr(QNetworkAccessManager, "get", get)
    service = controller.service
    last_good = service.table
    assert not controller.findChildren(QNetworkAccessManager)
    controller.refresh_if_stale()

    assert requests[0].attribute(QNetworkRequest.Attribute.RedirectPolicyAttribute) == (
        QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy
    )
    assert primary.buffer_size == rates.MAX_BYTES + 1
    if failure == "oversize":
        primary.body = b" " * rates.MAX_BYTES
        primary.readyRead.emit()
        assert len(requests) == 1
        primary.body += b" "
        primary.readyRead.emit()
        assert primary.aborted
    elif failure == "timeout":
        primary.findChild(QTimer).timeout.emit()
        assert primary.aborted
    else:
        primary.finished.emit()

    assert len(requests) == 2
    assert service.table is last_good
    assert not cache.exists()
    fallback.finished.emit()
    assert not service.busy
    assert service.table.rate("USD", "EUR") == Decimal("0.8")
    assert json.loads(cache.read_text())["table"]["source"] == "fallback.invalid"
    controller.refresh_if_stale()
    assert len(requests) == 2
