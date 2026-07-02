import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from core.report_consistency import validate_report_consistency
from option_engine import signal_lifecycle, trade_tracker
from scanner import signal_normalizer


def stock(action="BUY", trend="STRONG BULLISH", close=100.0):
    return {
        "symbol": "RELIANCE",
        "sector": "ENERGY",
        "trend": trend,
        "status": "🟢 READY" if action in ("BUY", "SELL") else "🟡 WATCHING",
        "action": action,
        "close": close,
        "day_high": 100.2,
        "day_low": 98.0,
        "distance_high": 0.2,
        "distance_low": 2.0,
        "relative_strength": 1.2,
        "volume_ratio": 1.3,
        "setup_type": "BREAKOUT CANDIDATE",
        "opportunity_score": 80,
        "confidence": "★★★★☆",
        "reason": "Test signal",
    }


class SignalNormalizationTests(unittest.TestCase):
    def test_tracked_and_closed_classification_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry = Path(temp_dir) / "normalized_signals.csv"
            with patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", registry):
                first = signal_normalizer.normalize_results(
                    [stock()], "2026-07-02 10:00:00"
                )[0]
                self.assertEqual(first["signal_stage"], "CONFIRMED BUY")
                self.assertEqual(first["trade_status"], "WAITING FOR ENTRY")

                signal_normalizer.update_trade_contract(
                    "RELIANCE", "BUY", "ACTIVE", timestamp="2026-07-02 10:05:00"
                )
                rerun = signal_normalizer.normalize_results(
                    [stock(action="PREPARE")], "2026-07-02 10:10:00"
                )[0]
                self.assertEqual(rerun["signal_stage"], "CONFIRMED BUY")
                self.assertEqual(rerun["action"], "BUY")
                self.assertEqual(rerun["trade_status"], "ACTIVE")

                signal_normalizer.update_trade_contract(
                    "RELIANCE",
                    "BUY",
                    "SL HIT",
                    close_stage=True,
                    timestamp="2026-07-02 10:15:00",
                )
                closed = signal_normalizer.normalize_results(
                    [stock()], "2026-07-02 10:20:00"
                )[0]
                self.assertEqual(closed["signal_stage"], "CLOSED")
                self.assertEqual(closed["trade_status"], "SL HIT")
                self.assertFalse(closed["is_confirmed"])

    def test_all_required_normalized_fields_are_emitted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                signal_normalizer,
                "SIGNAL_REGISTRY_FILE",
                Path(temp_dir) / "normalized_signals.csv",
            ):
                result = signal_normalizer.normalize_results([stock()])[0]
        for field in signal_normalizer.NORMALIZED_FIELDS:
            self.assertIn(field, result)

    def test_trade_tracker_keeps_original_option_plan(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            patches = (
                patch.object(signal_normalizer, "SIGNAL_REGISTRY_FILE", root / "registry.csv"),
                patch.object(trade_tracker, "TRADE_STATE_FILE", root / "trades.csv"),
                patch.object(trade_tracker, "TRADE_JOURNAL_FILE", root / "journal.csv"),
                patch.object(signal_lifecycle, "SIGNAL_TIMELINE_FILE", root / "timeline.csv"),
            )
            for active_patch in patches:
                active_patch.start()
            try:
                normalized = signal_normalizer.normalize_results(
                    [stock()], "2026-07-02 10:00:00"
                )[0]
                row = {
                    "Asset Type": "STOCK",
                    "Stock": "RELIANCE",
                    "Sector": "ENERGY",
                    "Spot Price": 100,
                    "Stock Action": "BUY",
                    "Stock Trend": "STRONG BULLISH",
                    "Signal Bucket": "CONFIRMED",
                    "Signal Stage": normalized["signal_stage"],
                    "Action": normalized["action"],
                    "Trade Status": normalized["trade_status"],
                    "Option Bias": normalized["option_bias"],
                    "Signal Created Time": normalized["signal_created_time"],
                    "Last Updated Time": normalized["last_updated_time"],
                    "Signal Age": normalized["signal_age"],
                    "Option Symbol": "RELIANCE100CE",
                    "CE/PE": "CE",
                    "LTP": 100,
                    "Entry": 100,
                    "SL": 80,
                    "Target": 120,
                    "Target 2": 140,
                    "Option Entry": 100,
                    "Option SL": 80,
                    "Option Target 1": 120,
                    "Option Target 2": 140,
                    "Underlying Entry": 100,
                    "Underlying Stop Loss": 99,
                    "Underlying Target": 102,
                    "Underlying Target 2": 103,
                    "Active": True,
                }
                first, open_trades, _ = trade_tracker.update_trade_state(
                    pd.DataFrame([row])
                )
                self.assertEqual(first.iloc[0]["Trade Status"], "ACTIVE")
                self.assertEqual(open_trades.iloc[0]["Entry"], 100)

                changed = dict(row)
                changed.update(
                    {
                        "LTP": 105,
                        "Entry": 150,
                        "SL": 130,
                        "Target": 180,
                        "Target 2": 200,
                        "Option Entry": 150,
                        "Option SL": 130,
                        "Option Target 1": 180,
                        "Option Target 2": 200,
                    }
                )
                second, second_open, _ = trade_tracker.update_trade_state(
                    pd.DataFrame([changed])
                )
                self.assertEqual(second.iloc[0]["Option Entry"], 100)
                self.assertEqual(second.iloc[0]["Option SL"], 80)
                self.assertEqual(second.iloc[0]["Option Target 1"], 120)
                self.assertEqual(second_open.iloc[0]["Entry"], 100)
            finally:
                for active_patch in reversed(patches):
                    active_patch.stop()


class ReportConsistencyTests(unittest.TestCase):
    def _write_reports(self, root):
        live = root / "output" / "live"
        equity = live / "options" / "equity"
        equity.mkdir(parents=True)
        row = {
            "Stock": "RELIANCE",
            "Signal Stage": "CONFIRMED BUY",
            "Action": "BUY",
            "Trade Status": "ACTIVE",
            "Option Bias": "BUY CALL",
        }
        pd.DataFrame([row]).to_csv(live / "scanner.csv", index=False)
        summary = (
            "RELIANCE Stage=CONFIRMED BUY | Action=BUY | Trade=ACTIVE | "
            "Bias=BUY CALL | Trend=STRONG BULLISH | Score=80\n"
        )
        (live / "dashboard.txt").write_text(summary, encoding="utf-8")
        (live / "watchlist.txt").write_text(summary, encoding="utf-8")
        pd.DataFrame([row]).to_csv(equity / "signals.csv", index=False)
        (equity / "signals.txt").write_text(
            "Stock            : RELIANCE\n"
            "Signal Type      : CONFIRMED BUY\n"
            "Action           : BUY\n"
            "Option Bias      : BUY CALL\n"
            "Status           : ACTIVE\n",
            encoding="utf-8",
        )

    def test_consistent_reports_pass_and_conflict_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._write_reports(root)
            self.assertEqual(validate_report_consistency(root, emit=False), [])

            dashboard = root / "output" / "live" / "dashboard.txt"
            dashboard.write_text(
                dashboard.read_text(encoding="utf-8").replace(
                    "Action=BUY", "Action=SELL"
                ),
                encoding="utf-8",
            )
            warnings = validate_report_consistency(root, emit=False)
            self.assertTrue(any("dashboard.txt" in warning for warning in warnings))


if __name__ == "__main__":
    unittest.main()
