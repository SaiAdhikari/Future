"""Normalized result contract shared by every custom strategy."""

from dataclasses import asdict, dataclass
from typing import Optional


@dataclass
class StrategyResult:
    strategy_id: str
    strategy_name: str
    underlying: str
    option_type: str
    option_symbol: str
    status: str
    strategy_key: str = ""
    priority: int = 0
    generated_at: str = "-"
    timeframe: str = "-"
    signal_stage: str = "NO_SIGNAL"
    strike: Optional[float] = None
    expiry_date: str = "-"
    trigger_candle_time: str = "-"
    invalidation_level: Optional[float] = None
    oi_ce: Optional[float] = None
    oi_pe: Optional[float] = None
    oi_ratio: Optional[float] = None
    oi_view: str = "UNAVAILABLE"
    strategy_quality: float = 0.0
    target_achievable: Optional[bool] = None
    confluence_count: int = 1
    level_basis: str = "OPTION PREMIUM"
    action: str = "WAIT"
    signal_time: str = "-"
    last_updated_time: str = "-"
    current_premium: Optional[float] = None
    zone: Optional[float] = None
    distance_pct: Optional[float] = None
    breakout_capacity: str = "UNAVAILABLE"
    seller_view: str = "UNAVAILABLE"
    oi_regime: str = "DATA UNAVAILABLE"
    structural_pcr: Optional[float] = None
    cumulative_flow_ratio: Optional[float] = None
    recent_flow_ratio: Optional[float] = None
    entry: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    risk_reward: str = "-"
    target_rule: str = "-"
    levels_provisional: bool = False
    reason: str = "-"

    def __post_init__(self):
        if not self.strategy_key:
            self.strategy_key = self.strategy_id
        if self.generated_at == "-" and self.last_updated_time != "-":
            self.generated_at = self.last_updated_time

    def as_dict(self):
        return asdict(self)
