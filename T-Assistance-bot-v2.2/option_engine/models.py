"""Typed data contracts shared by Option Engine V2 modules."""

from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class OptionContract:
    underlying: str
    tradingsymbol: str
    instrument_token: int
    expiry: date
    strike: float
    option_type: str
    lot_size: int


@dataclass(frozen=True)
class OptionSnapshot:
    contract: OptionContract
    ltp: float
    bid: float
    ask: float
    volume: int
    oi: int
    previous_oi: int
    average_volume: float
    open: float
    high: float
    low: float
    previous_close: float

    @property
    def oi_change(self):
        return self.oi - self.previous_oi

    @property
    def oi_change_percent(self):
        if self.previous_oi <= 0:
            return 0.0
        return (self.oi_change / self.previous_oi) * 100

    @property
    def premium_change_percent(self):
        if self.previous_close <= 0:
            return 0.0
        return ((self.ltp - self.previous_close) / self.previous_close) * 100

    @property
    def volume_ratio(self):
        if self.average_volume <= 0:
            return 0.0
        return self.volume / self.average_volume


@dataclass(frozen=True)
class GreekMetrics:
    delta: Optional[float] = None
    gamma: Optional[float] = None
    theta: Optional[float] = None
    vega: Optional[float] = None
    iv: Optional[float] = None
