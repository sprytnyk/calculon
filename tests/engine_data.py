from datetime import datetime
from decimal import Decimal

from calculon.engine import Config, RateTable

RATES = RateTable(
    base="USD",
    rates={
        "EUR": Decimal("0.9"),
        "GBP": Decimal("0.8"),
        "UAH": Decimal("41"),
        "AUD": Decimal("1.5"),
        "JPY": Decimal("150"),
    },
)
NOW = datetime(2026, 11, 10, 18, 30)
CONFIG = Config(now=lambda: NOW)
