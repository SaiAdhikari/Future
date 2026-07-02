import os
import tempfile
import unittest

import pandas as pd

from core.report_manager import generate_reports
from scanner.engine import analyze_stock, run_scanner


def candles(direction="up"):
    index = pd.date_range("2026-06-26 09:15", periods=60, freq="5min")
    if direction == "up":
        close = pd.Series([100 + (10 * i / 59) for i in range(60)], index=index)
    else:
        close = pd.Series([110 - (10 * i / 59) for i in range(60)], index=index)

    volume = pd.Series([1000] * 59 + [3000], index=index)
    return pd.DataFrame(
        {
            "Open": close.shift(1).fillna(close.iloc[0]),
            "High": close + 0.10,
            "Low": close - 0.10,
            "Close": close,
            "Volume": volume,
        },
        index=index,
    )


class ScannerTests(unittest.TestCase):
    def test_bullish_stock_becomes_ready_buy(self):
        stock = analyze_stock("RELIANCE", 0.25, lambda _: candles("up"))

        self.assertEqual(stock["trend"], "STRONG BULLISH")
        self.assertEqual(stock["status"], "🟢 READY")
        self.assertEqual(stock["action"], "BUY")
        self.assertEqual(stock["setup_type"], "BREAKOUT CANDIDATE")

    def test_bearish_stock_becomes_ready_sell(self):
        stock = analyze_stock("RELIANCE", 0.25, lambda _: candles("down"))

        self.assertEqual(stock["trend"], "STRONG BEARISH")
        self.assertEqual(stock["status"], "🟢 READY")
        self.assertEqual(stock["action"], "SELL")
        self.assertEqual(stock["setup_type"], "BREAKDOWN CANDIDATE")

    def test_each_stock_is_downloaded_once(self):
        calls = []

        def loader(symbol):
            calls.append(symbol)
            return candles("up")

        results = run_scanner(["RELIANCE", "TCS"], 0.0, loader)

        self.assertEqual(calls, ["RELIANCE", "TCS"])
        self.assertEqual(len(results), 2)

    def test_all_reports_are_generated(self):
        result = analyze_stock("RELIANCE", 0.25, lambda _: candles("up"))
        market = {
            "NIFTY": {"name": "NIFTY", "change": 0.5, "trend": "BULLISH"},
            "BANKNIFTY": {"name": "BANKNIFTY", "change": 0.4, "trend": "BULLISH"},
        }

        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as temp_dir:
            try:
                os.chdir(temp_dir)
                files = generate_reports([result], market)
                self.assertEqual(len(files), 8)
                self.assertTrue(all(path.exists() for path in files))
                self.assertEqual(len(list((files[0].parents[1] / "history").iterdir())), 8)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
