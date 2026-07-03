import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from entry_optimizer import premium_optimizer
from option_engine import option_timing, trade_tracker
from option_engine import v2_report
from option_engine.models import OptionContract, OptionSnapshot
from option_engine.v2_engine import OptionEngineV2
from option_engine.v2_risk import build_entry_plan
from scanner import signal_normalizer
from reports.writers import today_writer, tracked_trades_writer


def stock(symbol="RELIANCE", action="PREPARE", close=100.0):
    return {
        "symbol": symbol,
        "sector": "ENERGY",
        "trend": "STRONG BULLISH",
        "status": "🟢 READY" if action == "BUY" else "🟡 WATCHING",
        "action": action,
        "close": close,
        "day_high": close + 0.2,
        "day_low": close - 2,
        "distance_high": 0.2,
        "distance_low": 2.0,
        "relative_strength": 1.2,
        "volume_ratio": 1.3,
        "setup_type": "BREAKOUT CANDIDATE",
        "opportunity_score": 80,
        "confidence": "★★★★☆",
        "reason": "Test signal",
    }


def snapshot(
    bid=9.5, ask=10.0, volume=1000, previous_close=9.5,
    symbol="RELIANCE100CE", strike=100,
):
    contract = OptionContract(
        underlying="RELIANCE",
        tradingsymbol=symbol,
        instrument_token=1,
        expiry=date(2026, 7, 30),
        strike=strike,
        option_type="CE",
        lot_size=500,
    )
    return OptionSnapshot(
        contract=contract,
        ltp=10,
        bid=bid,
        ask=ask,
        volume=volume,
        oi=10000,
        previous_oi=9000,
        average_volume=800,
        open=9,
        high=10,
        low=8,
        previous_close=previous_close,
    )


class Provider:
    def __init__(self, item):
        self.item = item

    def get_option_chain(self, stock, spot):
        return [self.item]

    def get_intraday_candles(self, contract):
        return []


class ChainProvider(Provider):
    def get_option_chain(self, stock, spot):
        return self.item


class CandleProvider(Provider):
    def get_intraday_candles(self, contract):
        del contract
        rows = []
        for index, timestamp in enumerate(
            pd.date_range("2026-07-03 09:15:00", periods=10, freq="5min")
        ):
            rows.append(
                {
                    "date": timestamp,
                    "open": 10,
                    "high": 12 if index == 0 else 10.4,
                    "low": 8 if index == 0 else 9.6,
                    "close": 10,
                    "volume": 1000,
                    "oi": 10000,
                }
            )
        return rows


class V23Tests(unittest.TestCase):
    def test_large_cap_late_entry_and_room_are_calibrated(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", Path(temp) / "registry.csv"):
                signal_normalizer.normalize_results(
                    [stock()], "2026-07-03 10:00:00"
                )
                result = signal_normalizer.normalize_results(
                    [stock(action="BUY", close=101.3)], "2026-07-03 10:15:00"
                )[0]
        self.assertEqual(result["signal_stage"], "LATE ENTRY")
        self.assertLess(result["timing_score"], 40)
        self.assertEqual(result["opportunity_remaining_pct"], 0)

    def test_high_beta_uses_wider_threshold(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", Path(temp) / "registry.csv"):
                signal_normalizer.normalize_results(
                    [stock(symbol="BAJFINANCE")], "2026-07-03 10:00:00"
                )
                result = signal_normalizer.normalize_results(
                    [stock(symbol="BAJFINANCE", action="BUY", close=101.3)],
                    "2026-07-03 10:15:00",
                )[0]
        self.assertEqual(result["signal_stage"], "CONFIRMED BUY")
        self.assertGreaterEqual(result["timing_score"], 40)

    def test_index_percentage_threshold_is_persistent(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", Path(temp) / "registry.csv"):
                signal_normalizer.normalize_index_signal(
                    "NIFTY", "BULLISH", "BUY", 24000, 70, "★★★☆☆", "test",
                    "2026-07-03 10:00:00",
                )
                result = signal_normalizer.normalize_index_signal(
                    "NIFTY", "BULLISH", "BUY", 24120, 70, "★★★☆☆", "test",
                    "2026-07-03 10:15:00",
                )
        self.assertEqual(result["signal_stage"], "LATE ENTRY")
        self.assertLess(result["timing_score"], 40)

    def test_tracked_index_keeps_direction_for_reversal_warning(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", Path(temp) / "registry.csv"):
                signal_normalizer.normalize_index_signal(
                    "NIFTY", "BULLISH", "BUY", 24000, 70, "★★★☆☆", "test",
                    "2026-07-03 10:00:00",
                )
                signal_normalizer.update_trade_contract(
                    "NIFTY", "BUY", "ACTIVE",
                    timestamp="2026-07-03 10:05:00",
                    signal_stage="CONFIRMED BUY",
                    option_bias="BUY CALL",
                )
                result = signal_normalizer.normalize_index_signal(
                    "NIFTY", "BEARISH", "SELL", 23900, 70, "★★★☆☆", "reversed",
                    "2026-07-03 10:15:00",
                )
        self.assertEqual(result["trend"], "BEARISH")
        self.assertEqual(result["signal_stage"], "CONFIRMED BUY")
        self.assertEqual(result["action"], "BUY")
        self.assertEqual(result["direction"], "BUY")

    def test_option_risk_is_bounded_to_requested_ranges(self):
        plan = build_entry_plan(snapshot(ask=100))
        self.assertEqual(plan["stop_loss"], 75)
        self.assertGreaterEqual(plan["target_1"], 130)
        self.assertLessEqual(plan["target_1"], 140)
        self.assertGreaterEqual(plan["target_2"], 150)
        self.assertLessEqual(plan["target_2"], 160)

    def test_zero_bid_and_low_volume_block_active_option(self):
        row = pd.Series(
            {
                "Asset Type": "STOCK", "Stock": "RELIANCE", "Sector": "ENERGY",
                "Trend": "STRONG BULLISH", "Action": "BUY", "Close": 100,
                "Day High": 100, "Day Low": 98, "Strength": 100,
                "Relative Strength": 2, "Volume Ratio": 2, "Setup": "BREAKOUT",
                "Confidence": "★★★★★", "Reason": "test", "Signal Stage": "CONFIRMED BUY",
                "Trade Status": "WAITING FOR ENTRY", "Option Bias": "BUY CALL",
                "Timing Score": 100, "Opportunity Remaining %": 100,
                "Signal Created Time": "2026-07-03 10:00:00", "Signal Age": "0m",
                "Is Confirmed": True, "Is Momentum": False, "Is Late Entry": False,
            }
        )
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                option_timing, "OPTION_OBSERVATION_FILE", Path(temp) / "observations.csv"
            ):
                with patch.object(
                    trade_tracker, "TRADE_STATE_FILE", Path(temp) / "trades.csv"
                ):
                    result = OptionEngineV2(
                        Provider(snapshot(bid=0, ask=10, volume=10))
                    )._analyze_candidate(row)
        self.assertFalse(result["Active"])
        self.assertIn("zero bid or ask", result["Option Eligibility Note"])
        self.assertIn("volume", result["Option Eligibility Note"])

    def test_wide_spread_blocks_active_option(self):
        row = pd.Series(
            {
                "Asset Type": "STOCK", "Stock": "RELIANCE", "Sector": "ENERGY",
                "Trend": "STRONG BULLISH", "Action": "BUY", "Close": 100,
                "Day High": 100, "Day Low": 98, "Strength": 100,
                "Relative Strength": 2, "Volume Ratio": 2, "Setup": "BREAKOUT",
                "Confidence": "★★★★★", "Reason": "test", "Signal Stage": "CONFIRMED BUY",
                "Trade Status": "WAITING FOR ENTRY", "Option Bias": "BUY CALL",
                "Timing Score": 100, "Opportunity Remaining %": 100,
                "Signal Created Time": "2026-07-03 10:00:00", "Signal Age": "0m",
                "Is Confirmed": True, "Is Momentum": False, "Is Late Entry": False,
            }
        )
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                option_timing, "OPTION_OBSERVATION_FILE", Path(temp) / "observations.csv"
            ):
                with patch.object(
                    trade_tracker, "TRADE_STATE_FILE", Path(temp) / "trades.csv"
                ):
                    result = OptionEngineV2(
                        Provider(snapshot(bid=8, ask=10, volume=1000))
                    )._analyze_candidate(row)
        self.assertFalse(result["Active"])
        self.assertIn("spread", result["Option Eligibility Note"])

    def test_option_move_over_35_percent_is_late_before_activation(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                option_timing, "OPTION_OBSERVATION_FILE", Path(temp) / "observations.csv"
            ):
                first = option_timing.calibrate_option_timing(
                    "RELIANCE", "RELIANCE100CE", "2026-07-03 10:00:00", 10
                )
                second = option_timing.calibrate_option_timing(
                    "RELIANCE", "RELIANCE100CE", "2026-07-03 10:00:00", 14
                )
        self.assertFalse(first[0])
        self.assertTrue(second[0])
        self.assertEqual(second[1], 40)
        self.assertIn("LATE OPTION ENTRY", second[2])

    def test_v2_engine_keeps_the_locked_contract(self):
        row = pd.Series(
            {
                "Asset Type": "STOCK", "Stock": "RELIANCE", "Sector": "ENERGY",
                "Trend": "STRONG BULLISH", "Action": "BUY", "Close": 100,
                "Day High": 100, "Day Low": 98, "Strength": 100,
                "Relative Strength": 2, "Volume Ratio": 2, "Setup": "BREAKOUT",
                "Confidence": "★★★★★", "Reason": "test", "Signal Stage": "CONFIRMED BUY",
                "Trade Status": "ACTIVE", "Option Bias": "BUY CALL",
                "Timing Score": 100, "Opportunity Remaining %": 100,
                "Signal Created Time": "2026-07-03 10:00:00", "Signal Age": "0m",
                "Is Confirmed": True, "Is Momentum": False, "Is Late Entry": False,
            }
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state_file = root / "trades.csv"
            pd.DataFrame(
                [{
                    "Status": "ACTIVE", "Asset Type": "STOCK",
                    "Stock": "RELIANCE", "Stock Action": "BUY",
                    "Option Symbol": "RELIANCE100CE",
                    "Signal Created Time": "2026-07-03 10:00:00",
                }]
            ).to_csv(state_file, index=False)
            with patch.object(trade_tracker, "TRADE_STATE_FILE", state_file):
                with patch.object(
                    option_timing, "OPTION_OBSERVATION_FILE", root / "observations.csv"
                ):
                    result = OptionEngineV2(
                        ChainProvider([
                            snapshot(symbol="RELIANCE100CE", strike=100, volume=1000),
                            snapshot(symbol="RELIANCE105CE", strike=105, volume=100000),
                        ])
                    )._analyze_candidate(row)
        self.assertEqual(result["Option Symbol"], "RELIANCE100CE")

    def test_v2_engine_attaches_selected_contract_premium_entry_view(self):
        row = pd.Series(
            {
                "Asset Type": "STOCK", "Stock": "RELIANCE", "Sector": "ENERGY",
                "Trend": "STRONG BULLISH", "Action": "BUY", "Close": 100,
                "Day High": 100, "Day Low": 98, "Strength": 100,
                "Relative Strength": 2, "Volume Ratio": 2, "Setup": "BREAKOUT",
                "Confidence": "★★★★★", "Reason": "test", "Signal Stage": "CONFIRMED BUY",
                "Trade Status": "WAITING FOR ENTRY", "Option Bias": "BUY CALL",
                "Timing Score": 100, "Opportunity Remaining %": 100,
                "Signal Created Time": "2026-07-03 09:30:00", "Signal Age": "30m",
                "Is Confirmed": True, "Is Momentum": False, "Is Late Entry": False,
            }
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(
                option_timing, "OPTION_OBSERVATION_FILE", root / "observations.csv"
            ), patch.object(
                trade_tracker, "TRADE_STATE_FILE", root / "trades.csv"
            ), patch.object(
                premium_optimizer, "PREMIUM_ENTRY_STATE_FILE", root / "premium.csv"
            ):
                result = OptionEngineV2(CandleProvider(snapshot()))._analyze_candidate(row)

        self.assertEqual(result["Stock Action"], "BUY")
        self.assertEqual(result["Option Symbol"], "RELIANCE100CE")
        self.assertEqual(result["premium_current"], 10)
        self.assertEqual(result["premium_entry_status"], "BUY NOW")
        self.assertEqual(result["premium_entry_time"], "2026-07-03 10:00:00")

    def test_reports_separate_fresh_old_missed_and_reversal_sections(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scanner_file = root / "scanner.csv"
            index_file = root / "index_summary.csv"
            equity_file = root / "equity.csv"
            index_options_file = root / "index_options.csv"
            today_file = root / "TODAY.txt"
            tracked_file = root / "tracked_trades.txt"
            detail_file = root / "signals.txt"

            pd.DataFrame(
                [{
                    "Stock": "RELIANCE", "Sector": "ENERGY",
                    "Trend": "STRONG BULLISH", "Rank": 80, "Strength": 80,
                    "Signal Stage": "CONFIRMED BUY", "Action": "BUY",
                    "Option Bias": "BUY CALL", "Timing Score": 90,
                    "Opportunity Score": 80, "Trade Status": "ACTIVE",
                }]
            ).to_csv(scanner_file, index=False)
            pd.DataFrame(
                [{
                    "Index": "NIFTY", "Trend": "BULLISH", "Change": 0.4,
                    "Close": 24000, "Day High": 24020, "Day Low": 23800,
                }]
            ).to_csv(index_file, index=False)
            results = pd.DataFrame(
                [
                    {
                        "Asset Type": "STOCK", "Stock": "RELIANCE", "Sector": "ENERGY",
                        "Signal Stage": "CONFIRMED BUY", "Signal Type": "Confirmed BUY",
                        "Action": "BUY", "Stock Action": "BUY", "Option Symbol": "RELIANCE100CE",
                        "Option Entry": 100, "Option SL": 80, "Option Target 1": 130,
                        "Option Target 2": 150, "Signal Score": 80, "Trade Quality": "STRONG",
                        "Trade Status": "ACTIVE", "Fresh Entry Allowed": True,
                        "Entry Missed": False, "Current Setup Status": "FRESH TRADABLE",
                        "Reversal Warning": False, "Active": True,
                    },
                    {
                        "Asset Type": "STOCK", "Stock": "TCS", "Sector": "IT",
                        "Signal Stage": "CONFIRMED BUY", "Signal Type": "Confirmed BUY",
                        "Action": "BUY", "Stock Action": "BUY", "Option Symbol": "TCS2000CE",
                        "Signal Score": 75, "Trade Quality": "GOOD", "Trade Status": "NOT ACTIVE",
                        "Fresh Entry Allowed": False, "Entry Missed": True,
                        "Current Setup Status": "MISSED / LATE ENTRY",
                        "Reversal Warning": False, "Active": True,
                    },
                ]
            )
            results.to_csv(equity_file, index=False)
            pd.DataFrame(columns=results.columns).to_csv(index_options_file, index=False)
            tracked = pd.DataFrame(
                [
                    {
                        "Trade ID": "OLD1", "Stock": "HDFCBANK", "CE/PE": "CE",
                        "Option Symbol": "HDFCBANK100CE", "Signal Created Time": "2026-07-02 10:00:00",
                        "Entry": 100, "SL": 80, "Target": 130, "Target 2": 150,
                        "Current LTP": 110, "Status": "ACTIVE", "Current P&L %": 10,
                        "Current Setup Status": "ACTIVE OLD TRADE", "Reversal Warning": False,
                    },
                    {
                        "Trade ID": "REV1", "Stock": "INFY", "Stock Action": "BUY", "CE/PE": "CE",
                        "Option Symbol": "INFY100CE", "Signal Created Time": "2026-07-02 10:00:00",
                        "Entry": 100, "SL": 80, "Target": 130, "Target 2": 150,
                        "Current LTP": 95, "Status": "ACTIVE", "Current P&L %": -5,
                        "Current Setup Status": "EXIT / INVALIDATED", "Reversal Warning": True,
                    },
                ]
            )
            patches = (
                patch.object(today_writer, "SCANNER_FILE", scanner_file),
                patch.object(today_writer, "INDEX_FILE", index_file),
                patch.object(today_writer, "OPTION_SIGNALS_CSV", equity_file),
                patch.object(today_writer, "INDEX_OPTION_SIGNALS_CSV", index_options_file),
                patch.object(today_writer, "OUTPUT_FILE", today_file),
                patch.object(today_writer, "load_trade_state", return_value=tracked),
                patch.object(tracked_trades_writer, "OUTPUT_FILE", tracked_file),
            )
            for active_patch in patches:
                active_patch.start()
            try:
                today_writer.write_today()
                tracked_trades_writer.write_tracked_trades(tracked)
                v2_report._write_text(
                    detail_file, "TEST", results, [], tracked,
                    pd.DataFrame(), pd.DataFrame(),
                )
            finally:
                for active_patch in reversed(patches):
                    active_patch.stop()

            for path in (today_file, tracked_file, detail_file):
                text = path.read_text(encoding="utf-8")
                self.assertIn("FRESH TRADES", text)
                self.assertIn("ACTIVE OLD TRADES", text)
                self.assertIn("MISSED / LATE ENTRIES", text)
                self.assertIn("REVERSAL WARNINGS", text)


if __name__ == "__main__":
    unittest.main()
