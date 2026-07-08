"""User-editable strategy definitions. Update manual levels before each session."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
STRATEGY_OUTPUT_DIR = PROJECT_ROOT / "output" / "live" / "strategies"
STRATEGY_STATE_DIR = PROJECT_ROOT / "strategy_engine" / "state"
STRATEGY_CACHE_DIR = PROJECT_ROOT / "strategy_engine" / "cache"


NIFTY_OPTION_ZONE_STRATEGY = {
    "enabled": True,
    "priority": 100,
    "strategy_id": "NIFTY_OPTION_ZONE_BREAKOUT_RETEST",
    "strategy_name": "Buyers and Sellers",
    "strategy_class": "strategy_engine.strategies.nifty_option_zone_breakout_retest:NiftyOptionZoneBreakoutRetest",
    "underlying": "NIFTY",
    "spot_quote": "NSE:NIFTY 50",
    # Manual session inputs. Review these before running on a new trading day.
    "trade_date": "AUTO",
    "expiry_type": "WEEKLY",
    "expiry_date": "2026-07-14",
    "ce": {
        "enabled": True,
        "tradingsymbol": "NIFTY2671424400CE",
        "strike": 24400,
        "option_type": "CE",
        "premium_support_zones": [65, 36],
        "premium_resistance_zones": [92, 138],
    },
    "pe": {
        "enabled": True,
        "tradingsymbol": "NIFTY2671424400PE",
        "strike": 24400,
        "option_type": "PE",
        "premium_support_zones": [209, 246],
        "premium_resistance_zones": [179],
    },
    "settings": {
        "timeframe": "5minute",
        "lookback_days": 5,
        "retest_tolerance_pct": 1.5,
        "zone_close_buffer_pct": 0.2,
        "require_retest": True,
        "max_candles_after_breakout": 6,
        "volume_confirmation_required": False,
        "generate_watch_before_retest": True,
        "pre_breakout_watch_distance_pct": 3.0,
        "sideways_prefer_second_buyer_zone": True,
        "premium_tick_size": 0.05,
        "max_option_risk_pct": 25.0,
        "allow_reentry_after_close": False,
        # OI snapshots use one fixed 09:15 ATM basket for the entire session.
        "oi_strikes_each_side": 10,
        "oi_snapshot_interval_minutes": 15,
        "minimum_oi_snapshots": 3,
        "oi_sideways_lower": 0.77,
        "oi_sideways_upper": 1.30,
        "oi_trending_bearish": 0.50,
        "oi_trending_bullish": 2.0,
    },
}


NIFTY_EMA8_TREND_SCALPER = {
    "enabled": True,
    "priority": 90,
    "strategy_id": "NIFTY_8_EMA_TREND_SCALPER",
    "strategy_name": "NIFTY Option 8 EMA Trend Scalper",
    "strategy_class": "strategy_engine.strategies.ema8_trend_scalper:EMA8TrendScalper",
    "underlying": "NIFTY",
    "spot_quote": "NSE:NIFTY 50",
    # Manual session inputs. Update the date, expiry and contracts before trading.
    "trade_date": "AUTO",
    "expiry_type": "WEEKLY",
    "expiry_date": "2026-07-14",
    "ce": {
        "enabled": True,
        "tradingsymbol": "NIFTY2671424200CE",
        "strike": 24200,
        "option_type": "CE",
    },
    "pe": {
        "enabled": True,
        "tradingsymbol": "NIFTY2671424400PE",
        "strike": 24400,
        "option_type": "PE",
    },
    "settings": {
        "timeframe": "15minute",
        "timeframe_minutes": 15,
        "lookback_days": 5,
        "ema_period": 8,
        "fixed_sl_points": 15.0,
        "target_rr": 2.0,
        "target_2_rr": 3.0,
        "use_trailing_ema_exit": True,
        "require_next_candle_hold": True,
        "allow_reentry_after_close": False,
        "allow_lean_oi_signal": True,
        "allow_developing_oi_signal": True,
        "early_oi_quality_cap": 78.0,
        "show_opposite_rotation_watch": True,
        "rotation_watch_distance_pct": 8.0,
        # OI is a direction gate. EMA8 is calculated on the selected option premium.
        "oi_strikes_each_side": 10,
        "oi_snapshot_interval_minutes": 15,
        "minimum_oi_snapshots": 3,
        "oi_sideways_lower": 0.80,
        "oi_sideways_upper": 1.25,
        "oi_trending_bearish": 0.66,
        "oi_trending_bullish": 1.50,
    },
}


BANKNIFTY_FIFTH_CANDLE_STRATEGY = {
    "enabled": True,
    "priority": 80,
    "strategy_id": "BANKNIFTY_FIFTH_CANDLE_BREAKOUT",
    "strategy_name": "Bank Nifty 3C's",
    "strategy_class": "strategy_engine.strategies.banknifty_fifth_candle:BankNiftyFifthCandleStrategy",
    "underlying": "BANKNIFTY",
    "spot_quote": "NSE:NIFTY BANK",
    "trade_date": "AUTO",
    "option_expiry": "NEAREST_AVAILABLE",
    "settings": {
        "timeframe": "5minute",
        "lookback_days": 3,
        "same_colour_candle_count": 5,
        # Red candles do not reset the green sequence and vice versa.
        "ignore_opposite_colour_candles": True,
        # The screenshot rule compares closes; entry uses the fifth candle high/low.
        "comparison_field": "Close",
        "entry_buffer_points": 0.05,
        "max_wait_candles": 3,
        "max_setup_range_points": 350,
        "target_1_rr": 1.0,
        "target_2_rr": 2.0,
        "allow_reentry_after_close": False,
    },
}


BANKNIFTY_30_MIN_BREAKOUT_STRATEGY = {
    "enabled": True,
    "priority": 85,
    "strategy_id": "BANKNIFTY_30_MIN_BREAKOUT",
    "strategy_name": "Bank Nifty 30 Mins Breakout",
    "strategy_class": "strategy_engine.strategies.banknifty_30min_breakout:BankNifty30MinuteBreakout",
    "underlying": "BANKNIFTY",
    "spot_quote": "NSE:NIFTY BANK",
    "trade_date": "AUTO",
    "option_expiry": "NEAREST_AVAILABLE",
    "settings": {
        "range_timeframe": "30minute",
        "trigger_timeframe": "5minute",
        "lookback_days": 3,
        "first_candle_start": "09:15",
        "third_candle_close": "10:45",
        "entry_buffer_points": 0.0,
        "max_third_candle_range_points": 350,
        "expire_new_entries_at": "15:00",
        "oi_strikes_each_side": 10,
        "oi_snapshot_interval_minutes": 15,
        "minimum_oi_snapshots": 3,
        "oi_sideways_lower": 0.77,
        "oi_sideways_upper": 1.30,
        "oi_trending_bearish": 0.50,
        "oi_trending_bullish": 2.0,
        "target_1_rr": 1.0,
        "target_2_rr": 2.0,
        "allow_reentry_after_close": False,
    },
}


GAP_REVERSAL_DAY3_STRATEGY = {
    "enabled": True,
    "priority": 80,
    "strategy_id": "GAP_REVERSAL_DAY3",
    "strategy_name": "Gap Reversal Day-3",
    "strategy_class": "strategy_engine.strategies.gap_reversal_day3:GapReversalDay3",
    "underlying": "STOCKS",
    "trade_date": "AUTO",
    "settings": {
        "daily_timeframe": "day",
        "daily_lookback_days": 8,
        "execution_timeframe": "5minute",
        "timeframe_minutes": 5,
        "intraday_lookback_days": 3,
        "minimum_gap_pct": 1.0,
        "entry_buffer_points": 0.05,
        "target_1_rr": 1.0,
        "target_2_rr": 2.0,
        "expire_new_entries_at": "15:00",
    },
}


LOWEST_VOLUME_INTRADAY_PULLBACK_STRATEGY = {
    "enabled": True,
    "priority": 85,
    "strategy_id": "LOWEST_VOLUME_INTRADAY_PULLBACK",
    "strategy_name": "Lowest Volume Intraday Pullback",
    "strategy_class": "strategy_engine.strategies.lowest_volume_pullback:LowestVolumeIntradayPullback",
    "underlying": "SCANNER_STOCKS",
    "trade_date": "AUTO",
    "settings": {
        "timeframe": "5minute",
        "lookback_days": 5,
        "tick_size": 0.05,
        "minimum_body_pct": 0.30,
        "entry_valid_candles": 4,
        "target_1_rr": 2.0,
        "trail_until": "15:15",
    },
}


# Future NIFTY/BANKNIFTY strategies can be added here without changing engine.py.
STRATEGY_REGISTRY = [
    NIFTY_OPTION_ZONE_STRATEGY,
    NIFTY_EMA8_TREND_SCALPER,
    BANKNIFTY_FIFTH_CANDLE_STRATEGY,
    BANKNIFTY_30_MIN_BREAKOUT_STRATEGY,
    GAP_REVERSAL_DAY3_STRATEGY,
    LOWEST_VOLUME_INTRADAY_PULLBACK_STRATEGY,
]
