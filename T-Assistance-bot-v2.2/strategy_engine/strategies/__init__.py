"""Available custom strategy implementations."""

from strategy_engine.strategies.nifty_option_zone_breakout_retest import (
    NiftyOptionZoneBreakoutRetest,
)
from strategy_engine.strategies.ema8_trend_scalper import EMA8TrendScalper

__all__ = ["NiftyOptionZoneBreakoutRetest", "EMA8TrendScalper"]
