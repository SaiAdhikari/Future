import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import re

import pandas as pd

from strategy_engine.oi_utils import aggregate_snapshot, classify_regime
from strategy_engine.config_utils import effective_trade_date
from strategy_engine.engine import StrategyEngine
from strategy_engine.models import StrategyResult
from strategy_engine.reports import write_strategy_reports
from strategy_engine.state import StrategyStateStore
from strategy_engine.strategies.nifty_option_zone_breakout_retest import (
    NiftyOptionZoneBreakoutRetest,
)
from strategy_engine.strategies.ema8_trend_scalper import EMA8TrendScalper
from strategy_engine.strategies.banknifty_fifth_candle import (
    BankNiftyFifthCandleStrategy,
    find_fifth_candle_pattern,
)
from strategy_engine.strategies.banknifty_30min_breakout import (
    BankNifty30MinuteBreakout,
    opening_three_candle_setup,
)
from strategy_engine.strategies.gap_reversal_day3 import (
    detect_gap_from_daily,
    find_day3_confirmation,
)
from strategy_engine.strategies.lowest_volume_pullback import (
    find_pullback_signal,
    opening_baseline,
)
from strategy_engine.strategy_config import (
    BANKNIFTY_30_MIN_BREAKOUT_STRATEGY,
    BANKNIFTY_FIFTH_CANDLE_STRATEGY,
    NIFTY_EMA8_TREND_SCALPER,
    NIFTY_OPTION_ZONE_STRATEGY,
)


SETTINGS = NIFTY_OPTION_ZONE_STRATEGY["settings"]


def row(symbol, option_type, oi, ltp):
    return {
        "tradingsymbol": symbol, "instrument_token": 1,
        "expiry": "2026-07-07", "strike": 24000,
        "option_type": option_type, "oi": oi, "ltp": ltp, "volume": 1000,
    }


def candles(failed=False, with_entry=False):
    records = [
        ("2026-07-06 09:20:00", 90, 94, 89, 93, 100),
        ("2026-07-06 09:25:00", 93, 99, 92, 98, 110),
        ("2026-07-06 09:30:00", 99, 104, 98.5, 102, 140),
    ]
    if failed:
        records.append(("2026-07-06 09:35:00", 102, 102, 98, 98, 150))
    else:
        records.append(("2026-07-06 09:35:00", 101, 103, 99.5, 102.5, 160))
    if with_entry:
        records.append(("2026-07-06 09:40:00", 102.5, 104, 101, 103.5, 170))
    return pd.DataFrame(
        [item[1:] for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def sideways_support_candles():
    records = [
        ("2026-07-06 10:00:00", 42, 43, 40, 41, 100),
        ("2026-07-06 10:05:00", 40, 41, 37, 38, 120),
        ("2026-07-06 10:10:00", 36.0, 37.2, 35.8, 36.5, 180),
    ]
    return pd.DataFrame(
        [item[1:] for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def strategy_config():
    config = {
        **NIFTY_OPTION_ZONE_STRATEGY,
        "ce": {**NIFTY_OPTION_ZONE_STRATEGY["ce"]},
        "pe": {**NIFTY_OPTION_ZONE_STRATEGY["pe"]},
        "settings": {**NIFTY_OPTION_ZONE_STRATEGY["settings"]},
    }
    config["ce"]["premium_support_zones"] = [80, 90]
    config["ce"]["premium_resistance_zones"] = [100, 120]
    config["settings"]["sideways_prefer_second_buyer_zone"] = False
    return config


def oi_context(regime="SIDEWAYS"):
    return {
        "regime": regime, "reason": f"{regime} OI persisted",
        "structural_pcr": 1.0, "cumulative_flow_ratio": 1.0,
        "recent_flow_ratio": 1.0,
    }


def banknifty_green_pattern():
    records = [
        ("2026-07-06 09:15:00", 99, 101, 98, 100),       # green 1
        ("2026-07-06 09:20:00", 100, 100.5, 98.5, 99),   # red ignored
        ("2026-07-06 09:25:00", 99, 100.2, 98.7, 99.8),  # green 2
        ("2026-07-06 09:30:00", 98.5, 100, 98, 99.5),    # green 3
        ("2026-07-06 09:35:00", 99.6, 100, 98.2, 98.8),  # red ignored
        ("2026-07-06 09:40:00", 98, 99.8, 97.8, 99),     # green 4
        ("2026-07-06 09:45:00", 98.8, 101, 98.5, 100),   # green 5 trigger
    ]
    return pd.DataFrame(
        [item[1:] + (1000,) for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def banknifty_red_pattern():
    records = [
        ("2026-07-06 09:15:00", 101, 102, 99.5, 100),
        ("2026-07-06 09:20:00", 99.5, 101, 99, 100.5),   # green ignored
        ("2026-07-06 09:25:00", 100.5, 101, 99.8, 100.2),
        ("2026-07-06 09:30:00", 100.8, 101.2, 100, 100.4),
        ("2026-07-06 09:35:00", 100, 101, 99.8, 100.7),  # green ignored
        ("2026-07-06 09:40:00", 101, 101.5, 100.2, 100.6),
        ("2026-07-06 09:45:00", 100.5, 101, 99, 99.5),
    ]
    return pd.DataFrame(
        [item[1:] + (1000,) for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def banknifty_30minute_range(valid=True):
    records = [
        ("2026-07-06 09:15:00", 100, 120, 80, 100),
        ("2026-07-06 09:45:00", 100, 115 if valid else 121, 85, 105),
        ("2026-07-06 10:15:00", 105, 110, 90, 100),
    ]
    return pd.DataFrame(
        [item[1:] + (1000,) for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def banknifty_30minute_trigger(option_type="CE"):
    if option_type == "CE":
        row = ("2026-07-06 10:45:00", 100, 111, 95, 110.5, 1000)
    else:
        row = ("2026-07-06 10:45:00", 100, 105, 89, 89.5, 1000)
    return pd.DataFrame(
        [row[1:]], index=pd.to_datetime([row[0]]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def ema_premium_candles():
    prior_times = pd.date_range("2026-07-03 12:00:00", periods=8, freq="15min")
    prior = [(time, 91, 92, 89, 90, 1000) for time in prior_times]
    current = [
        (pd.Timestamp("2026-07-06 09:15:00"), 92, 102, 91, 100, 1800),
        (pd.Timestamp("2026-07-06 09:30:00"), 99, 103, 97, 101, 1600),
    ]
    records = prior + current
    return pd.DataFrame(
        [item[1:] for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def gap_daily_candles(gap_type="GAP_UP"):
    if gap_type == "GAP_UP":
        records = [
            ("2026-07-06", 96, 100, 95, 98, 1000),
            ("2026-07-07", 104, 108, 102, 106, 1100),
        ]
    else:
        records = [
            ("2026-07-06", 104, 110, 100, 108, 1000),
            ("2026-07-07", 96, 98, 92, 94, 1100),
        ]
    return pd.DataFrame(
        [item[1:] for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def gap_day3_candles(option_type="PE"):
    if option_type == "PE":
        row = ("2026-07-08 09:35:00", 103, 103.5, 100.8, 101.5, 1000)
    else:
        row = ("2026-07-08 09:35:00", 97, 100.5, 96.5, 99.5, 1000)
    return pd.DataFrame(
        [row[1:]], index=pd.to_datetime([row[0]]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def low_volume_pullback_candles():
    prior_times = pd.date_range("2026-07-03 14:00:00", periods=55, freq="5min")
    prior = [(time, 90 + i * 0.2, 91 + i * 0.2, 89 + i * 0.2, 90.5 + i * 0.2, 2000) for i, time in enumerate(prior_times)]
    current = [
        (pd.Timestamp("2026-07-06 09:15:00"), 101, 102, 100, 101.5, 1200),
        (pd.Timestamp("2026-07-06 09:20:00"), 101.5, 102.5, 101, 102, 900),
        (pd.Timestamp("2026-07-06 09:25:00"), 102, 103, 101.8, 102.8, 1500),
        (pd.Timestamp("2026-07-06 09:30:00"), 102.8, 104, 102.5, 103.5, 1000),
        (pd.Timestamp("2026-07-06 09:35:00"), 103.5, 103.8, 102.4, 102.6, 600),
    ]
    records = prior + current
    return pd.DataFrame(
        [item[1:] for item in records],
        index=pd.to_datetime([item[0] for item in records]),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


class EMAPremiumProvider:
    def __init__(self, premium=105):
        self.premium = premium

    def spot_price(self, key):
        return 24000

    def resolve_contract(self, symbol, expiry, option_type):
        match = re.search(r"(\d{5})(CE|PE)$", str(symbol))
        strike = float(match.group(1)) if match else (24000 if option_type == "CE" else 24100)
        return {
            "tradingsymbol": symbol, "instrument_token": 10,
            "expiry": expiry, "strike": strike,
            "option_type": option_type,
        }

    def option_quotes(self, contracts):
        return [{**contract, "ltp": self.premium, "oi": 1000, "volume": 1000} for contract in contracts]

    def intraday_candles(self, contract, timeframe, lookback):
        return ema_premium_candles()


class EMAParallelProvider(EMAPremiumProvider):
    def option_quotes(self, contracts):
        rows = []
        for contract in contracts:
            ltp = 105 if contract["option_type"] == "CE" else 95
            rows.append({**contract, "ltp": ltp, "oi": 1000, "volume": 1000})
        return rows


class StrategyEngineTests(unittest.TestCase):
    @staticmethod
    def _ema_oi(regime="TRENDING BULLISH"):
        return {
            "regime": regime, "reason": f"{regime} OI persisted",
            "oi_ce": 1000000, "oi_pe": 2000000,
            "structural_pcr": 2.0, "cumulative_flow_ratio": 2.1,
            "recent_flow_ratio": 1.8,
        }

    def test_gap_reversal_detects_gap_and_day3_confirmation(self):
        now = datetime(2026, 7, 8, 9, 45)
        candidate = detect_gap_from_daily(gap_daily_candles("GAP_UP"), 1.0, now=now)

        self.assertEqual(candidate["gap_type"], "GAP_UP")
        self.assertEqual(candidate["day2_low"], 102)

        option_type, signal_time, candle = find_day3_confirmation(
            gap_day3_candles("PE"), candidate, now
        )

        self.assertEqual(option_type, "PE")
        self.assertEqual(signal_time.strftime("%H:%M"), "09:35")
        self.assertLess(float(candle["Close"]), candidate["day2_low"])

    def test_lowest_volume_pullback_detects_buy_signal_from_scanner_shortlist(self):
        frame = low_volume_pullback_candles()
        session = frame[frame.index.date == datetime(2026, 7, 6).date()]
        baseline = opening_baseline(session)

        signal_time, candle = find_pullback_signal(
            session, baseline, "BUY", {"minimum_body_pct": 0.30, "entry_valid_candles": 4}
        )

        self.assertEqual(baseline["baseline_volume"], 900)
        self.assertEqual(signal_time.strftime("%H:%M"), "09:35")
        self.assertLess(float(candle["Close"]), float(candle["Open"]))

    def test_ema8_scalper_uses_option_premium_and_locks_original_levels(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "ce": {**NIFTY_EMA8_TREND_SCALPER["ce"]},
            "pe": {**NIFTY_EMA8_TREND_SCALPER["pe"]},
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        provider = EMAPremiumProvider(105)
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=self._ema_oi(),
        ):
            store = StrategyStateStore(Path(temp) / "state")
            first, errors = EMA8TrendScalper().run(
                config, provider, store, datetime(2026, 7, 6, 9, 45)
            )
            locked = (first[0].entry, first[0].stop_loss, first[0].target_1, first[0].target_2)
            provider.premium = 120
            updated, _ = EMA8TrendScalper().run(
                config, provider, store, datetime(2026, 7, 6, 10, 0)
            )

        self.assertFalse(errors)
        self.assertEqual(first[0].option_type, "CE")
        self.assertEqual(first[0].signal_stage, "EMA8_BUY")
        self.assertEqual(first[0].signal_time, "2026-07-06 09:45:00")
        self.assertEqual(locked, (101.0, 86.0, 131.0, 146.0))
        self.assertEqual(
            (updated[0].entry, updated[0].stop_loss, updated[0].target_1, updated[0].target_2),
            locked,
        )
        self.assertEqual(updated[0].current_premium, 120.0)

    def test_ema8_scalper_rejects_non_nifty_underlying(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "underlying": "RELIANCE",
            "spot_quote": "NSE:RELIANCE",
            "ce": {
                **NIFTY_EMA8_TREND_SCALPER["ce"],
                "tradingsymbol": "RELIANCE26JUL1300CE",
                "strike": 1300,
            },
            "pe": {
                **NIFTY_EMA8_TREND_SCALPER["pe"],
                "tradingsymbol": "RELIANCE26JUL1300PE",
                "strike": 1300,
            },
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp:
            results, errors = EMA8TrendScalper().run(
                config, EMAPremiumProvider(), StrategyStateStore(Path(temp) / "state"),
                datetime(2026, 7, 6, 9, 45),
            )

        self.assertTrue(errors)
        self.assertEqual(results[0].action, "NO_SIGNAL")
        self.assertEqual(results[0].status, "DATA / CONFIG FAILURE")
        self.assertIn("dedicated to NIFTY options only", results[0].reason)

    def test_auto_trade_date_resolves_to_run_date(self):
        self.assertEqual(
            effective_trade_date({"trade_date": "AUTO"}, datetime(2026, 7, 7, 9, 20)),
            "2026-07-07",
        )
        self.assertEqual(
            effective_trade_date({"trade_date": "2026-07-06"}, datetime(2026, 7, 7, 9, 20)),
            "2026-07-06",
        )

    def test_sideways_oi_uses_deeper_buyer_support_zone(self):
        config = strategy_config()
        config["settings"]["sideways_prefer_second_buyer_zone"] = True
        config["ce"]["premium_support_zones"] = [65, 36]
        config["ce"]["premium_resistance_zones"] = [92, 138]
        result, state = NiftyOptionZoneBreakoutRetest().evaluate_side(
            config,
            config["ce"],
            {"tradingsymbol": "NIFTY2670724400CE"},
            sideways_support_candles(),
            36.5,
            oi_context("SIDEWAYS"),
            {},
            datetime(2026, 7, 6, 10, 15),
        )

        self.assertEqual(result.status, "ACTIVE")
        self.assertEqual(result.signal_stage, "SUPPORT_BUY")
        self.assertEqual(result.zone, 36.0)
        self.assertEqual(result.risk_reward, "1:1")
        self.assertIn("deeper buyer support", result.reason)
        self.assertEqual(state["target_2"], None)

    def test_ema8_scalper_is_disabled_in_sideways_oi(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=self._ema_oi("SIDEWAYS"),
        ):
            results, errors = EMA8TrendScalper().run(
                config, EMAPremiumProvider(), StrategyStateStore(Path(temp) / "state"),
                datetime(2026, 7, 6, 9, 45),
            )
        self.assertFalse(errors)
        self.assertEqual(results[0].action, "NO_SIGNAL")
        self.assertEqual(results[0].signal_stage, "NO_SIGNAL")
        self.assertIn("disabled", results[0].reason)

    def test_ema8_scalper_allows_developing_directional_oi(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "ce": {**NIFTY_EMA8_TREND_SCALPER["ce"]},
            "pe": {**NIFTY_EMA8_TREND_SCALPER["pe"]},
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        developing_bearish = {
            "regime": "DEVELOPING",
            "reason": "1/3 OI snapshots collected",
            "oi_ce": 2000000,
            "oi_pe": 1000000,
            "structural_pcr": 0.5,
            "cumulative_flow_ratio": None,
            "recent_flow_ratio": None,
        }
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=developing_bearish,
        ):
            results, errors = EMA8TrendScalper().run(
                config, EMAPremiumProvider(), StrategyStateStore(Path(temp) / "state"),
                datetime(2026, 7, 6, 9, 45),
            )
        self.assertFalse(errors)
        self.assertEqual(results[0].option_type, "PE")
        self.assertEqual(results[0].signal_stage, "EMA8_BUY")
        self.assertEqual(results[0].action, "BUY")
        self.assertLessEqual(results[0].strategy_quality, 78.0)
        self.assertIn("EARLY OI", results[0].reason)

    def test_ema8_scalper_marks_already_moved_premium_as_late(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=self._ema_oi(),
        ):
            results, _ = EMA8TrendScalper().run(
                config, EMAPremiumProvider(135), StrategyStateStore(Path(temp) / "state"),
                datetime(2026, 7, 6, 9, 45),
            )
        self.assertEqual(results[0].status, "LATE / MISSED")
        self.assertEqual(results[0].signal_stage, "LATE_MISSED")
        self.assertEqual(results[0].action, "AVOID")

    def test_ema8_scalper_bearish_oi_evaluates_pe_only(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "ce": {**NIFTY_EMA8_TREND_SCALPER["ce"]},
            "pe": {**NIFTY_EMA8_TREND_SCALPER["pe"]},
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=self._ema_oi("TRENDING BEARISH"),
        ):
            results, _ = EMA8TrendScalper().run(
                config, EMAPremiumProvider(), StrategyStateStore(Path(temp) / "state"),
                datetime(2026, 7, 6, 9, 45),
            )
        self.assertEqual(results[0].option_type, "PE")
        self.assertEqual(results[0].option_symbol, config["pe"]["tradingsymbol"])

    def test_ema8_scalper_tracks_old_side_and_shows_opposite_rotation_watch(self):
        config = {
            **NIFTY_EMA8_TREND_SCALPER,
            "ce": {**NIFTY_EMA8_TREND_SCALPER["ce"]},
            "pe": {**NIFTY_EMA8_TREND_SCALPER["pe"]},
            "settings": {**NIFTY_EMA8_TREND_SCALPER["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp, patch(
            "strategy_engine.strategies.ema8_trend_scalper.update_oi_context",
            return_value=self._ema_oi("TRENDING BEARISH"),
        ):
            store = StrategyStateStore(Path(temp) / "state")
            payload, runtime = store.load_runtime(config["strategy_id"], "2026-07-06")
            runtime["trade"] = {
                "contract": {
                    "tradingsymbol": config["pe"]["tradingsymbol"],
                    "instrument_token": 10,
                    "expiry": config["expiry_date"],
                    "strike": config["pe"]["strike"],
                    "option_type": "PE",
                },
                "option_type": "PE",
                "status": "ACTIVE",
                "action": "BUY",
                "signal_stage": "EMA8_BUY",
                "signal_time": "2026-07-06 09:45:00",
                "trigger_candle_time": "2026-07-06 09:30:00",
                "entry": 95.0,
                "stop_loss": 50.0,
                "target_1": 200.0,
                "target_2": 250.0,
                "ema_at_signal": 90.0,
                "invalidation_level": 50.0,
                "risk_reward": "1:2 / 1:3",
                "target_rule": "locked",
                "levels_provisional": False,
                "strategy_quality": 80,
                "target_achievable": True,
                "reason": "Existing PE signal",
            }
            store.save_runtime(payload)
            results, errors = EMA8TrendScalper().run(
                config, EMAParallelProvider(), store, datetime(2026, 7, 6, 9, 45)
            )

        self.assertFalse(errors)
        self.assertEqual(results[0].option_type, "PE")
        self.assertEqual(results[0].status, "ACTIVE")
        rotation = [result for result in results if result.option_type == "CE"]
        self.assertEqual(len(rotation), 1)
        self.assertEqual(rotation[0].status, "REVERSAL WATCH")
        self.assertEqual(rotation[0].signal_stage, "EMA8_ROTATION_WATCH")
        self.assertEqual(rotation[0].action, "WATCH")
        self.assertTrue(rotation[0].levels_provisional)
        self.assertIn("opposite CE premium", rotation[0].reason)

    def test_engine_sorts_by_priority_and_marks_contract_confluence(self):
        low = StrategyResult("LOW", "Low", "NIFTY", "CE", "SAME_CE", "ACTIVE", action="BUY")
        high = StrategyResult("HIGH", "High", "NIFTY", "CE", "SAME_CE", "ACTIVE", action="BUY")

        class FixedEngine(StrategyEngine):
            def _run_one(self, config, now):
                return ([high], []) if config["strategy_id"] == "HIGH" else ([low], [])

        engine = FixedEngine(
            provider=object(), state_store=object(),
            registry=[
                {"enabled": True, "strategy_id": "LOW", "priority": 10, "settings": {}},
                {"enabled": True, "strategy_id": "HIGH", "priority": 100, "settings": {}},
            ],
        )
        results, errors = engine.run(datetime(2026, 7, 6, 10, 0))
        self.assertFalse(errors)
        self.assertEqual([result.strategy_id for result in results], ["HIGH", "LOW"])
        self.assertEqual([result.confluence_count for result in results], [2, 2])

    def test_banknifty_30minute_containment_and_oi_target_routing(self):
        setup = opening_three_candle_setup(banknifty_30minute_range())
        self.assertIsNotNone(setup)
        self.assertIsNone(opening_three_candle_setup(banknifty_30minute_range(valid=False)))

        settings = BANKNIFTY_30_MIN_BREAKOUT_STRATEGY["settings"]
        one_r = BankNifty30MinuteBreakout._levels(
            setup.iloc[-1], "CE", settings,
            {"regime": "SIDEWAYS"},
        )
        two_r = BankNifty30MinuteBreakout._levels(
            setup.iloc[-1], "CE", settings,
            {"regime": "TRENDING BULLISH"},
        )
        self.assertEqual(one_r["entry"], 110)
        self.assertEqual(one_r["stop_loss"], 90)
        self.assertEqual(one_r["target_1"], 130)
        self.assertIsNone(one_r["target_2"])
        self.assertIn("1:1", one_r["target_rule"])
        self.assertEqual(two_r["target_2"], 150)
        self.assertIn("1:2", two_r["target_rule"])

    def test_banknifty_30minute_breakout_selects_correct_side_and_silences_invalid_setup(self):
        class Provider:
            def __init__(self, option_type="CE", valid=True):
                self.option_type = option_type
                self.valid = valid

            def spot_price(self, key):
                return 111 if self.option_type == "CE" else 89

            def index_candles(self, key, timeframe, lookback, now=None):
                return (
                    banknifty_30minute_range(valid=self.valid)
                    if timeframe == "30minute"
                    else banknifty_30minute_trigger(self.option_type)
                )

            def nearest_atm_contract(self, underlying, spot, option_type, as_of_date=None):
                return {
                    "tradingsymbol": f"BANKNIFTY_ATM_{option_type}",
                    "instrument_token": 1, "expiry": "2026-07-28",
                    "strike": round(spot), "option_type": option_type,
                }

            def build_oi_universe(self, underlying, expiry, spot, each_side):
                return [
                    {"tradingsymbol": "OIC", "instrument_token": 2, "expiry": expiry, "strike": 100, "option_type": "CE"},
                    {"tradingsymbol": "OIP", "instrument_token": 3, "expiry": expiry, "strike": 100, "option_type": "PE"},
                ]

            def option_quotes(self, contracts):
                return [
                    {**contract, "timestamp": "2026-07-06 11:00:00", "oi": 1000,
                     "ltp": 50, "volume": 1000}
                    for contract in contracts
                ]

        config = {
            **BANKNIFTY_30_MIN_BREAKOUT_STRATEGY,
            "settings": {**BANKNIFTY_30_MIN_BREAKOUT_STRATEGY["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp:
            ce, ce_errors = BankNifty30MinuteBreakout().run(
                config, Provider("CE"), StrategyStateStore(Path(temp) / "ce"),
                datetime(2026, 7, 6, 11, 0),
            )
            pe, pe_errors = BankNifty30MinuteBreakout().run(
                config, Provider("PE"), StrategyStateStore(Path(temp) / "pe"),
                datetime(2026, 7, 6, 11, 0),
            )
            no_setup, no_errors = BankNifty30MinuteBreakout().run(
                config, Provider("CE", valid=False),
                StrategyStateStore(Path(temp) / "none"),
                datetime(2026, 7, 6, 11, 0),
            )

        self.assertFalse(ce_errors or pe_errors or no_errors)
        self.assertEqual(len(ce), 1)
        self.assertEqual(ce[0].option_type, "CE")
        self.assertEqual(ce[0].option_symbol, "BANKNIFTY_ATM_CE")
        self.assertEqual(ce[0].entry, 110)
        self.assertEqual(ce[0].stop_loss, 90)
        self.assertEqual(ce[0].risk_reward, "1:1")
        self.assertIn("OI momentum", ce[0].reason)
        self.assertEqual(pe[0].option_type, "PE")
        self.assertEqual(pe[0].entry, 90)
        self.assertEqual(pe[0].stop_loss, 110)
        self.assertEqual(no_setup, [])

    def test_banknifty_green_and_red_patterns_ignore_opposite_colours(self):
        ce = find_fifth_candle_pattern(banknifty_green_pattern(), "CE")
        pe = find_fifth_candle_pattern(banknifty_red_pattern(), "PE")
        self.assertIsNotNone(ce)
        self.assertIsNotNone(pe)
        self.assertEqual(ce.index[-1], pd.Timestamp("2026-07-06 09:45:00"))
        self.assertEqual(pe.index[-1], pd.Timestamp("2026-07-06 09:45:00"))

    def test_banknifty_strategy_emits_only_triggered_side_with_index_levels(self):
        class BankProvider:
            def __init__(self):
                self.spot = 100

            def index_candles(self, key, timeframe, lookback, now=None):
                return banknifty_green_pattern()

            def spot_price(self, key):
                return self.spot

            def nearest_atm_contract(self, underlying, spot, option_type, as_of_date=None):
                return {
                    "tradingsymbol": f"BANKNIFTY_ATM_{option_type}",
                    "instrument_token": 1, "expiry": "2026-07-28",
                    "strike": 100, "option_type": option_type,
                }

            def option_quotes(self, contracts):
                return [{**contract, "oi": 1000, "ltp": 50, "volume": 1000} for contract in contracts]

        config = {
            **BANKNIFTY_FIFTH_CANDLE_STRATEGY,
            "settings": {**BANKNIFTY_FIFTH_CANDLE_STRATEGY["settings"]},
        }
        provider = BankProvider()
        with tempfile.TemporaryDirectory() as temp:
            store = StrategyStateStore(Path(temp) / "state")
            strategy = BankNiftyFifthCandleStrategy()
            results, errors = strategy.run(
                config, provider, store,
                datetime(2026, 7, 6, 10, 0),
            )
            original_levels = (
                results[0].entry, results[0].stop_loss,
                results[0].target_1, results[0].target_2,
            )
            provider.spot = 102
            updated, _ = strategy.run(
                config, provider, store, datetime(2026, 7, 6, 10, 15)
            )

        self.assertFalse(errors)
        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.option_type, "CE")
        self.assertEqual(result.option_symbol, "BANKNIFTY_ATM_CE")
        self.assertEqual(result.level_basis, "BANKNIFTY INDEX")
        self.assertEqual(result.entry, 101.05)
        self.assertEqual(result.stop_loss, 98.45)
        self.assertEqual(result.target_1, 103.65)
        self.assertEqual(result.target_2, 106.25)
        self.assertEqual(updated[0].status, "ACTIVE")
        self.assertEqual(
            (updated[0].entry, updated[0].stop_loss, updated[0].target_1, updated[0].target_2),
            original_levels,
        )

    def test_banknifty_red_pattern_selects_pe_and_no_pattern_emits_nothing(self):
        class BankProvider:
            def __init__(self, frame):
                self.frame = frame

            def index_candles(self, key, timeframe, lookback, now=None):
                return self.frame

            def spot_price(self, key):
                return 100

            def nearest_atm_contract(self, underlying, spot, option_type, as_of_date=None):
                return {
                    "tradingsymbol": f"BANKNIFTY_ATM_{option_type}",
                    "instrument_token": 1, "expiry": "2026-07-28",
                    "strike": 100, "option_type": option_type,
                }

            def option_quotes(self, contracts):
                return [{**contract, "oi": 1000, "ltp": 45, "volume": 1000} for contract in contracts]

        config = {
            **BANKNIFTY_FIFTH_CANDLE_STRATEGY,
            "settings": {**BANKNIFTY_FIFTH_CANDLE_STRATEGY["settings"]},
        }
        with tempfile.TemporaryDirectory() as temp:
            pe_results, _ = BankNiftyFifthCandleStrategy().run(
                config, BankProvider(banknifty_red_pattern()),
                StrategyStateStore(Path(temp) / "pe"), datetime(2026, 7, 6, 10, 0),
            )
            no_results, _ = BankNiftyFifthCandleStrategy().run(
                config, BankProvider(banknifty_green_pattern().iloc[:5]),
                StrategyStateStore(Path(temp) / "none"), datetime(2026, 7, 6, 9, 45),
            )

        self.assertEqual(len(pe_results), 1)
        self.assertEqual(pe_results[0].option_type, "PE")
        self.assertEqual(pe_results[0].entry, 98.95)
        self.assertEqual(pe_results[0].stop_loss, 101.05)
        self.assertEqual(pe_results[0].target_1, 96.85)
        self.assertEqual(pe_results[0].target_2, 94.75)
        self.assertEqual(no_results, [])

    def test_cumulative_and_recent_oi_are_calculated_separately(self):
        baseline = [
            row("C1", "CE", 100, 10), row("C2", "CE", 100, 10),
            row("P1", "PE", 100, 10), row("P2", "PE", 100, 10),
        ]
        current = [
            row("C1", "CE", 200, 9), row("C2", "CE", 200, 9),
            row("P1", "PE", 150, 9.5), row("P2", "PE", 150, 9.5),
        ]
        snapshot = aggregate_snapshot(
            current, baseline, baseline, 24000, "2026-07-06 10:00:00", SETTINGS
        )

        self.assertEqual(snapshot["Cumulative Flow Ratio"], 0.5)
        self.assertEqual(snapshot["Recent Flow Ratio"], 0.5)
        self.assertEqual(snapshot["Flow Label"], "TRENDING BEARISH")
        self.assertEqual(snapshot["Call Build State"], "SHORT BUILD-UP")

    def test_oi_regime_requires_persistence(self):
        history = pd.DataFrame(
            [
                {"Flow Label": "UNAVAILABLE", "Call Build State": "MIXED / QUIET"},
                {"Flow Label": "TRENDING BEARISH", "Call Build State": "SHORT BUILD-UP"},
                {"Flow Label": "TRENDING BEARISH", "Call Build State": "SHORT BUILD-UP"},
            ]
        )
        regime, reason = classify_regime(history, SETTINGS)
        self.assertEqual(regime, "TRENDING BEARISH")
        self.assertIn("consecutive", reason)

    def test_sideways_retest_creates_locked_one_to_one_plan(self):
        config = strategy_config()
        strategy = NiftyOptionZoneBreakoutRetest()
        result, state = strategy.evaluate_side(
            config, config["ce"], {}, candles(), 102, oi_context(), {},
            datetime(2026, 7, 6, 9, 45),
        )

        self.assertEqual(result.status, "WAITING FOR ENTRY")
        self.assertEqual(result.signal_time, "2026-07-06 09:40:00")
        self.assertEqual(result.entry, 103.05)
        self.assertEqual(result.stop_loss, 99.45)
        self.assertEqual(result.target_1, 106.65)
        self.assertIsNone(result.target_2)
        self.assertEqual(result.risk_reward, "1:1")
        self.assertIn("1:1 target", result.reason)

        original = (result.entry, result.stop_loss, result.target_1, result.target_2)
        updated, state = strategy.evaluate_side(
            config, config["ce"], {}, candles(with_entry=True), 103.5,
            oi_context(), state, datetime(2026, 7, 6, 9, 50),
        )
        self.assertEqual(updated.status, "ACTIVE")
        self.assertEqual(
            (updated.entry, updated.stop_loss, updated.target_1, updated.target_2),
            original,
        )

    def test_failed_retest_never_becomes_signal(self):
        config = strategy_config()
        result, _ = NiftyOptionZoneBreakoutRetest().evaluate_side(
            config, config["ce"], {}, candles(failed=True), 98,
            oi_context(), {}, datetime(2026, 7, 6, 9, 45),
        )
        self.assertEqual(result.status, "FAILED BREAKOUT")
        self.assertIn("closed back below", result.reason)

    def test_trending_regime_creates_one_to_two_target_reason(self):
        config = strategy_config()
        result, _ = NiftyOptionZoneBreakoutRetest().evaluate_side(
            config, config["ce"], {}, candles(), 102,
            oi_context("TRENDING BULLISH"), {}, datetime(2026, 7, 6, 9, 45),
        )
        self.assertEqual(result.risk_reward, "1:1 / 1:2")
        self.assertIsNotNone(result.target_2)
        self.assertIn("1:2 target", result.reason)

    def test_prebreakout_watch_has_provisional_levels(self):
        config = strategy_config()
        frame = candles().iloc[:2]
        result, _ = NiftyOptionZoneBreakoutRetest().evaluate_side(
            config, config["ce"], {}, frame, 98, oi_context(), {},
            datetime(2026, 7, 6, 9, 35),
        )
        self.assertEqual(result.status, "PRE-BREAKOUT WATCH")
        self.assertTrue(result.levels_provisional)
        self.assertIsNotNone(result.entry)
        self.assertIn(result.seller_view, {
            "SELLER WALL WEAKENING", "SELLER WALL STRONG", "BUYERS / SELLERS CONTESTED",
        })

    def test_reports_are_isolated_under_strategy_folder(self):
        config = strategy_config()
        result, _ = NiftyOptionZoneBreakoutRetest().evaluate_side(
            config, config["ce"], {}, candles(), 102, oi_context(), {},
            datetime(2026, 7, 6, 9, 45),
        )
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "output" / "live" / "strategies"
            files = write_strategy_reports([result], output_dir=output)
            write_strategy_reports([result], output_dir=output)
            names = {path.name for path in files.values()}
            csv = pd.read_csv(files["signals_csv"])
            history = pd.read_csv(files["history"])
            signals_text = files["signals"].read_text(encoding="utf-8")

        self.assertEqual(
            names,
            {
                "strategy_summary.txt", "strategy_signals.txt",
                "strategy_signals.csv", "strategy_watchlist.txt",
                "strategy_failures.txt", "strategy_history.csv",
                "gap_candidates.txt", "gap_watchlist.txt",
                "gap_signals.txt", "gap_history.csv",
            },
        )
        self.assertEqual(csv.iloc[0]["Risk Reward"], "1:1")
        self.assertEqual(len(history), 2)
        self.assertEqual(csv.iloc[0]["Level Basis"], "OPTION PREMIUM")
        self.assertIn("1:1 target", csv.iloc[0]["Reason"])
        self.assertIn("LIVE / IN-PROGRESS STRATEGY TRADES", signals_text)
        self.assertIn("Signal Time", signals_text)
        self.assertIn("Trigger Time", signals_text)
        self.assertIn("LIVE / WAITING", signals_text)
        self.assertIn("Target rule: 1:1 target because cumulative OI structure", signals_text)

    def test_engine_builds_regime_from_three_persisted_snapshots(self):
        class FakeProvider:
            def __init__(self):
                self.run_number = 0

            def resolve_contract(self, symbol, expiry, option_type):
                return {
                    "tradingsymbol": symbol, "instrument_token": 10 if option_type == "CE" else 11,
                    "expiry": expiry, "strike": 24000, "option_type": option_type,
                }

            def spot_price(self, key):
                return 24000

            def build_oi_universe(self, underlying, expiry, spot, each_side):
                return [
                    {"tradingsymbol": "OIC", "instrument_token": 1, "expiry": expiry, "strike": 24000, "option_type": "CE"},
                    {"tradingsymbol": "OIP", "instrument_token": 2, "expiry": expiry, "strike": 24000, "option_type": "PE"},
                ]

            def option_quotes(self, contracts):
                sequence = [(1000, 1000, 10), (1200, 1100, 9), (1400, 1200, 8)]
                ce_oi, pe_oi, ce_ltp = sequence[min(self.run_number, 2)]
                rows = []
                for contract in contracts:
                    symbol = contract["tradingsymbol"]
                    if symbol == "OIC":
                        oi, ltp = ce_oi, ce_ltp
                    elif symbol == "OIP":
                        oi, ltp = pe_oi, 10
                    else:
                        oi, ltp = 500, 102
                    rows.append({**contract, "timestamp": "2026-07-06 09:45:00", "oi": oi, "ltp": ltp, "volume": 1000})
                self.run_number += 1
                return rows

            def intraday_candles(self, contract, timeframe, lookback):
                return candles()

        config = strategy_config()
        config["ce"]["tradingsymbol"] = "CMAIN"
        config["ce"]["strike"] = 24000
        config["pe"]["tradingsymbol"] = "PMAIN"
        config["pe"]["strike"] = 24000
        config["pe"]["premium_support_zones"] = [80, 90]
        config["pe"]["premium_resistance_zones"] = [100, 120]
        with tempfile.TemporaryDirectory() as temp:
            engine = StrategyEngine(
                provider=FakeProvider(), state_store=StrategyStateStore(Path(temp) / "state"),
                registry=[config],
            )
            engine.run(now=datetime(2026, 7, 6, 9, 15))
            engine.run(now=datetime(2026, 7, 6, 9, 30))
            results, errors = engine.run(now=datetime(2026, 7, 6, 9, 45))

        pe = next(result for result in results if result.option_type == "PE")
        self.assertFalse(errors)
        self.assertEqual(pe.oi_regime, "TRENDING BEARISH")
        self.assertEqual(pe.status, "WAITING FOR ENTRY")
        self.assertIn("1:2 target", pe.reason)

    def test_strategy_engine_rejects_symbol_strike_mismatch(self):
        class MismatchProvider:
            def resolve_contract(self, symbol, expiry, option_type):
                return {
                    "tradingsymbol": symbol,
                    "instrument_token": 10,
                    "expiry": expiry,
                    "strike": 22400,
                    "option_type": option_type,
                }

            def spot_price(self, key):
                return 24000

        config = strategy_config()
        config["ce"]["tradingsymbol"] = "NIFTY2671422400CE"
        config["ce"]["strike"] = 24400
        with tempfile.TemporaryDirectory() as temp:
            engine = StrategyEngine(
                provider=MismatchProvider(),
                state_store=StrategyStateStore(Path(temp) / "state"),
                registry=[config],
            )
            results, errors = engine.run(now=datetime(2026, 7, 6, 9, 15))

        self.assertTrue(errors)
        self.assertTrue(all(result.status == "DATA / CONFIG FAILURE" for result in results))
        self.assertIn("strike mismatch", errors[0])


if __name__ == "__main__":
    unittest.main()
