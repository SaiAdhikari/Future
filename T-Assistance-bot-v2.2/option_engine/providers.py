"""Replaceable provider interfaces for live option data and Greeks."""

from typing import Protocol, Sequence

from option_engine.models import GreekMetrics, OptionSnapshot


class OptionDataProvider(Protocol):
    def get_option_chain(self, underlying: str, spot_price: float) -> Sequence[OptionSnapshot]:
        """Return nearest-expiry ATM, ATM-1 and ATM+1 CE/PE snapshots."""

    def get_intraday_candles(self, contract):
        """Return recent 5-minute premium candles for support/resistance."""


class GreeksProvider(Protocol):
    def calculate(self, snapshot: OptionSnapshot, spot_price: float) -> GreekMetrics:
        """Return available Greeks for a contract."""


class NullGreeksProvider:
    """Kite quotes do not provide Greeks; replace this provider later."""

    def calculate(self, snapshot, spot_price):
        return GreekMetrics()
