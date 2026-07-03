import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from entry_optimizer import premium_optimizer
from entry_optimizer import premium_report
from entry_optimizer.premium_optimizer import (
    ALLOWED_PREMIUM_ENTRY_STATUSES,
    PREMIUM_FIELDS,
    optimize_premium_entry,
)
from entry_optimizer.premium_report import write_premium_entry_reports


def premium_candles(closes=None):
    closes = closes or [10.0] * 10
    timestamps = pd.date_range("2026-07-03 09:15:00", periods=len(closes), freq="5min")
    rows = []
    for index, (timestamp, close) in enumerate(zip(timestamps, closes)):
        rows.append(
            {
                "date": timestamp,
                "open": close,
                "high": 12.0 if index == 0 else close + 0.4,
                "low": 8.0 if index == 0 else close - 0.4,
                "close": close,
                "volume": 1000,
                "oi": 10000,
            }
        )
    return rows


class PremiumEntryOptimizerTests(unittest.TestCase):
    def _optimize(self, state_file, current=10.0, candles=None):
        with patch.object(premium_optimizer, "PREMIUM_ENTRY_STATE_FILE", state_file):
            return optimize_premium_entry(
                stock="RELIANCE",
                option_symbol="RELIANCE26JUL100CE",
                current_premium=current,
                candles=premium_candles() if candles is None else candles,
                signal_time="2026-07-03 09:30:00",
                stop_loss=7.5,
                target=13.5,
            )

    def test_buy_now_uses_premium_candle_time_and_required_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self._optimize(Path(temp) / "premium.csv")

        self.assertEqual(result["premium_entry_status"], "BUY NOW")
        self.assertEqual(result["premium_entry_time"], "2026-07-03 10:00:00")
        self.assertEqual(result["premium_signal_time"], "2026-07-03 09:30:00")
        self.assertTrue(set(PREMIUM_FIELDS).issubset(result))
        self.assertIn(result["premium_entry_status"], ALLOWED_PREMIUM_ENTRY_STATUSES)

    def test_extended_premium_is_late_not_buy_now(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self._optimize(Path(temp) / "premium.csv", current=14.0)

        self.assertEqual(result["premium_entry_status"], "LATE / CHASING")
        self.assertEqual(result["premium_entry_time"], "-")

    def test_near_resistance_waits_for_premium_breakout(self):
        candles = premium_candles([11.4] * 10)
        with tempfile.TemporaryDirectory() as temp:
            result = self._optimize(
                Path(temp) / "premium.csv", current=11.85, candles=candles
            )

        self.assertEqual(
            result["premium_entry_status"], "WAIT FOR PREMIUM BREAKOUT"
        )

    def test_entry_time_is_not_overwritten_by_later_scan(self):
        with tempfile.TemporaryDirectory() as temp:
            state_file = Path(temp) / "premium.csv"
            first = self._optimize(state_file)
            later = premium_candles() + [
                {
                    "date": pd.Timestamp("2026-07-03 10:05:00"),
                    "open": 10.0, "high": 10.4, "low": 9.6, "close": 10.0,
                    "volume": 1000, "oi": 10000,
                }
            ]
            second = self._optimize(state_file, candles=later)

        self.assertEqual(first["premium_entry_time"], "2026-07-03 10:00:00")
        self.assertEqual(second["premium_entry_time"], first["premium_entry_time"])

    def test_missing_candles_is_data_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self._optimize(Path(temp) / "premium.csv", candles=[])

        self.assertEqual(result["premium_entry_status"], "DATA UNAVAILABLE")
        self.assertEqual(result["premium_entry_time"], "-")

    def test_premium_report_is_simple_and_keeps_machine_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state_file = root / "state.csv"
            result = self._optimize(state_file)
            frame = pd.DataFrame(
                [{
                    "Stock": "RELIANCE",
                    "Signal Stage": "CONFIRMED BUY",
                    "Option Symbol": "RELIANCE26JUL100CE",
                    "CE/PE": "CE",
                    **result,
                }]
            )
            text_file = root / "premium_entry_signals.txt"
            csv_file = root / "premium_entry_signals.csv"
            with patch.object(premium_report, "OUTPUT_DIR", root), patch.object(
                premium_report, "TEXT_FILE", text_file
            ), patch.object(premium_report, "CSV_FILE", csv_file):
                write_premium_entry_reports(frame)

            text = text_file.read_text(encoding="utf-8")
            csv = pd.read_csv(csv_file)

        self.assertIn("FINAL ACTIONABLE ENTRY", text)
        self.assertIn("Signal Time", text)
        self.assertIn("Entry Time", text)
        for field in PREMIUM_FIELDS:
            self.assertIn(field, csv.columns)


if __name__ == "__main__":
    unittest.main()
