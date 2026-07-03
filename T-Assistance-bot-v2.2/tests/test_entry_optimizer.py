import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from core.report_manager import generate_reports
from entry_optimizer.optimizer import ENTRY_FIELDS, optimize_entry
from scanner.engine import analyze_stock
from tests.test_scanner import candles


def scanner_record(action="BUY", trend="STRONG BULLISH", close=110):
    return {
        "symbol": "RELIANCE",
        "sector": "ENERGY",
        "action": action,
        "trend": trend,
        "close": close,
        "day_high": 111,
        "day_low": 100,
        "opportunity_score": 85,
        "rank_score": 120,
        "strength": 80,
        "signal_stage": "CONFIRMED BUY",
        "trade_status": "WAITING FOR ENTRY",
        "option_bias": "BUY CALL",
        "grade": "A",
        "confidence": "★★★★☆",
        "reason": "test",
    }


class EntryOptimizerTests(unittest.TestCase):
    def test_optimizer_is_additive_and_keeps_scanner_values(self):
        source = scanner_record()
        optimized = optimize_entry(source, candles("up"))

        for key, value in source.items():
            self.assertEqual(optimized[key], value)
        for field in ENTRY_FIELDS:
            self.assertIn(field, optimized)
        self.assertIn(
            optimized["entry_style"],
            {
                "BUY NOW", "WAIT FOR EMA8 PULLBACK", "WAIT FOR SUPPORT",
                "WAIT FOR VWAP RETEST", "LATE ENTRY",
            },
        )

    def test_extended_move_is_late_but_signal_is_unchanged(self):
        frame = candles("up")
        frame.loc[frame.index[-1], ["Open", "High", "Low", "Close"]] = [119, 121, 118, 120]
        source = scanner_record(close=120)
        source["day_high"] = 121
        optimized = optimize_entry(source, frame)

        self.assertEqual(optimized["entry_style"], "LATE ENTRY")
        self.assertEqual(optimized["entry_status"], "LATE ENTRY")
        self.assertEqual(optimized["action"], "BUY")
        self.assertEqual(optimized["opportunity_score"], 85)

    def test_bearish_signal_uses_one_retest_trigger(self):
        source = scanner_record(action="SELL", trend="STRONG BEARISH", close=100)
        source["signal_stage"] = "CONFIRMED SELL"
        source["option_bias"] = "BUY PUT"
        optimized = optimize_entry(source, candles("down"))

        self.assertIn(
            optimized["entry_style"],
            {
                "BUY NOW", "WAIT FOR EMA8 RETEST",
                "WAIT FOR RESISTANCE RETEST", "WAIT FOR VWAP RETEST",
                "LATE ENTRY",
            },
        )
        self.assertNotIn(" AND ", optimized["entry_trigger"])

    def test_support_model_is_used_without_ema_confirmation(self):
        frame = candles("up")
        frame.loc[frame.index[-1], ["Open", "High", "Low", "Close"]] = [106, 106.2, 104.8, 105]
        source = scanner_record(close=105)
        optimized = optimize_entry(source, frame)

        self.assertNotEqual(optimized["entry_trigger"], "EMA8")
        self.assertIn(
            optimized["entry_trigger"],
            {
                "VWAP", "CURRENT DAY LOW", "PREVIOUS DAY LOW",
                "PREVIOUS DAY HIGH", "PREVIOUS 1H LOW", "PREVIOUS 1H HIGH",
            },
        )
        self.assertEqual(optimized["action"], "BUY")

    def test_entry_columns_are_added_to_requested_reports(self):
        result = analyze_stock("RELIANCE", 0.25, lambda _: candles("up"))
        market = {
            "NIFTY": {"name": "NIFTY", "change": 0.5, "trend": "BULLISH"},
            "BANKNIFTY": {"name": "BANKNIFTY", "change": 0.4, "trend": "BULLISH"},
        }

        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as temp_dir:
            try:
                os.chdir(temp_dir)
                generate_reports([result], market)
                expected = (
                    "output/live/TODAY.txt",
                    "output/live/dashboard.txt",
                    "output/live/scanner.txt",
                    "output/live/entry_optimizer/signals.txt",
                )
                for filename in expected:
                    text = Path(filename).read_text(encoding="utf-8")
                    self.assertIn("underlying", text.lower())
                    self.assertIn("not option", text.lower())
                self.assertTrue(Path("output/live/watchlist.txt").exists())
                scanner = pd.read_csv("output/live/scanner.csv")
                for column in (
                    "Entry Style", "Ideal Entry Zone", "Current Price",
                    "Distance %", "Entry Quality", "RR Now",
                    "RR After Pullback",
                ):
                    self.assertIn(column, scanner.columns)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
