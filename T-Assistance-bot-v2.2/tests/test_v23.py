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

    def test_confirmed_signal_does_not_regress_to_momentum_same_cycle(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", Path(temp) / "registry.csv"):
                first = signal_normalizer.normalize_results(
                    [stock(symbol="M&M", action="BUY")], "2026-07-06 11:45:00"
                )[0]
                momentum_input = stock(symbol="M&M", action="OBSERVE", close=100.2)
                momentum_input["relative_strength"] = 2.0
                momentum_input["volume_ratio"] = 2.0
                momentum_input["opportunity_score"] = 85
                second = signal_normalizer.normalize_results(
                    [momentum_input], "2026-07-06 12:00:00"
                )[0]
        self.assertEqual(first["signal_stage"], "CONFIRMED BUY")
        self.assertEqual(second["signal_stage"], "CONFIRMED BUY")
        self.assertEqual(second["trade_status"], "WAITING FOR ENTRY")

    def test_old_option_day_low_closes_locked_trade_at_original_sl(self):
        trade = {
            "Created At": "2026-07-02 11:20:37",
            "Signal Created Time": "2026-07-02 11:20:37",
            "Stock Action": "SELL", "Status": "ACTIVE",
            "SL": 66.19, "Target": 121.34, "Target 2": 143.41,
            "Underlying SL": 4045, "Underlying Target": 3990,
            "Underlying Target 2": 3970,
        }
        row = {
            "LTP": 77.6, "Option Low": 66.0, "Option High": 90.0,
            "Spot Price": 4020, "Day High": 4030, "Day Low": 4000,
        }
        self.assertEqual(
            trade_tracker._status_for(trade, row, "2026-07-06 10:07:00"),
            "SL HIT",
        )

    def test_untracked_momentum_is_not_classified_as_closed(self):
        classification = trade_tracker._classification(
            {
                "Signal Stage": "MOMENTUM SELL", "Signal Type": "Momentum SELL",
                "Trade Status": "NOT ACTIVE", "Stock Action": "SELL",
                "Stock Trend": "STRONG BEARISH", "Active": False,
            },
            None,
            "2026-07-06 12:00:00",
        )
        self.assertEqual(classification["Current Setup Status"], "MOMENTUM SETUP")

    def test_prepare_rows_are_option_candidates_for_early_entry(self):
        frame = pd.DataFrame(
            [
                {
                    "Stock": "SUNPHARMA", "Sector": "PHARMA",
                    "Trend": "STRONG BEARISH", "Action": "PREPARE",
                    "Close": 1908.0, "Strength": -80,
                    "Relative Strength": -0.8, "Confidence": "★★★☆☆",
                    "Reason": "Near breakdown", "Signal Stage": "PREPARE SELL",
                    "Trade Status": "NOT ACTIVE", "Option Bias": "BUY PUT",
                    "Timing Score": 70, "Signal Created Time": "2026-07-08 10:02:00",
                    "Last Updated Time": "2026-07-08 10:02:00",
                    "Signal Age": "0m", "Is Late Entry": False,
                    "Is Confirmed": False, "Is Momentum": False,
                    "Is Watchlist": True,
                }
            ]
        )

        candidates = OptionEngineV2._build_stock_candidates(frame)

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates.iloc[0]["Action"], "SELL")
        self.assertEqual(candidates.iloc[0]["Signal Bucket"], "PREPARE")

    def test_reversal_invalidates_trade_and_cannot_reopen_same_cycle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state_file = root / "trades.csv"
            record = {column: "" for column in trade_tracker.TRADE_COLUMNS}
            record.update(
                {
                    "Trade ID": "T1", "Signal Cycle ID": "SIG_TEST",
                    "Signal Created Time": "2026-07-06 10:00:00",
                    "Created At": "2026-07-06 10:00:00", "Status": "ACTIVE",
                    "Asset Type": "STOCK", "Stock": "DRREDDY",
                    "Stock Action": "BUY", "Signal Type": "Confirmed BUY",
                    "Option Symbol": "DRREDDY100CE", "Entry": 40, "SL": 32,
                    "Target": 52, "Target 2": 60,
                    "Current Setup Status": "ACTIVE OLD TRADE",
                }
            )
            pd.DataFrame([record], columns=list(trade_tracker.TRADE_COLUMNS)).to_csv(
                state_file, index=False
            )

            def row(trend):
                return pd.DataFrame(
                    [{
                        "Signal Cycle ID": "SIG_TEST", "Asset Type": "STOCK",
                        "Stock": "DRREDDY", "Stock Action": "BUY", "Action": "BUY",
                        "Stock Trend": trend, "Signal Stage": "CONFIRMED BUY",
                        "Signal Type": "Confirmed BUY", "Signal Bucket": "CONFIRMED",
                        "Trade Status": "ACTIVE", "Option Symbol": "DRREDDY100CE",
                        "LTP": 39, "Spot Price": 100, "Active": True,
                        "Option Entry": 40, "Option SL": 32,
                        "Option Target 1": 52, "Option Target 2": 60,
                    }]
                )

            patches = (
                patch.object(trade_tracker, "TRADE_STATE_FILE", state_file),
                patch.object(trade_tracker, "TRADE_JOURNAL_FILE", root / "journal.csv"),
                patch.object(trade_tracker, "_now", return_value="2026-07-06 14:15:00"),
                patch.object(trade_tracker, "enrich_signal_lifecycle", side_effect=lambda frame, _: frame.copy()),
                patch.object(trade_tracker, "apply_registry_to_frame", side_effect=lambda frame: frame.copy()),
                patch.object(trade_tracker, "_publish_trade_lifecycle"),
                patch.object(trade_tracker, "mark_signal_closed"),
                patch.object(trade_tracker, "append_signal_event"),
                patch.object(trade_tracker, "timeline_for", return_value=""),
            )
            for active_patch in patches:
                active_patch.start()
            try:
                trade_tracker.update_trade_state(row("STRONG BEARISH"))
                trade_tracker.update_trade_state(row("STRONG BULLISH"))
            finally:
                for active_patch in reversed(patches):
                    active_patch.stop()

            state = pd.read_csv(state_file)
        self.assertEqual(len(state), 1)
        self.assertEqual(state.iloc[0]["Status"], "INVALIDATED")
        self.assertEqual(state.iloc[0]["Current Setup Status"], "EXIT / INVALIDATED")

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
