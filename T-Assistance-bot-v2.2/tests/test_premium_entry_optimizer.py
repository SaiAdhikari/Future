import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from entry_optimizer import premium_optimizer
from entry_optimizer import premium_report
from entry_optimizer.premium_decision import (
    PREMIUM_DECISION_FIELDS,
    decide_premium_entry,
)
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

    def test_entry_time_never_predates_signal(self):
        with tempfile.TemporaryDirectory() as temp:
            state_file = Path(temp) / "premium.csv"
            with patch.object(
                premium_optimizer, "PREMIUM_ENTRY_STATE_FILE", state_file
            ):
                result = optimize_premium_entry(
                    stock="TCS",
                    option_symbol="TCS26JUL2080PE",
                    current_premium=10,
                    candles=premium_candles(),
                    signal_time="2026-07-03 10:05:00",
                    stop_loss=7.5,
                    target=13.5,
                )

        self.assertEqual(result["premium_entry_time"], "2026-07-03 10:05:00")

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
        for field in PREMIUM_DECISION_FIELDS:
            self.assertIn(field, csv.columns)


class PremiumDecisionTests(unittest.TestCase):
    NOW = datetime(2026, 7, 3, 12, 0, 0)

    @staticmethod
    def row(**updates):
        row = {
            "Signal Stage": "CONFIRMED BUY",
            "Trade Status": "WAITING FOR ENTRY",
            "Current Setup Status": "FRESH TRADABLE",
            "Trade Quality": "GOOD",
            "Fresh Entry Allowed": True,
            "Entry Missed": False,
            "Reversal Warning": False,
            "Gap Up Old Trade": False,
            "Bid": 10,
            "Ask": 10.1,
            "premium_current": 10,
            "premium_candle_time": "2026-07-03 11:55:00",
            "premium_entry_status": "BUY NOW",
        }
        row.update(updates)
        return row

    def test_fresh_confirmed_buy_now_is_actionable(self):
        result = decide_premium_entry(self.row(), now=self.NOW)
        self.assertEqual(result["premium_final_decision"], "BUY NOW")
        self.assertEqual(result["premium_data_status"], "CURRENT")
        self.assertEqual(result["signal_lifecycle_stage"], "BUY_NOW")
        self.assertEqual(result["signal_trade_quality"], "EARLY")

    def test_lifecycle_and_eligibility_override_premium_buy_now(self):
        cases = (
            ({"Trade Status": "CLOSED"}, "CLOSED"),
            ({"Current Setup Status": "ACTIVE OLD TRADE"}, "OLD TRADE / DO NOT FRESH ENTER"),
            ({"Entry Missed": True}, "LATE / MISSED"),
            ({"Current Setup Status": "NOT TRADABLE"}, "AVOID"),
            ({"Reversal Warning": True}, "EXIT / INVALIDATED"),
            ({"Signal Stage": "MOMENTUM BUY"}, "WATCH"),
        )
        for updates, expected in cases:
            with self.subTest(expected=expected):
                result = decide_premium_entry(self.row(**updates), now=self.NOW)
                self.assertEqual(result["premium_final_decision"], expected)

    def test_strong_momentum_can_be_actionable_before_confirmation(self):
        buy_now = decide_premium_entry(
            self.row(
                **{
                    "Signal Stage": "MOMENTUM SELL",
                    "Current Setup Status": "MOMENTUM SETUP",
                    "Trade Status": "NOT ACTIVE",
                    "Signal Score": 72,
                }
            ),
            now=self.NOW,
        )
        pullback = decide_premium_entry(
            self.row(
                **{
                    "Signal Stage": "PREPARE SELL",
                    "Current Setup Status": "PREPARE / WATCH",
                    "Trade Status": "NOT ACTIVE",
                    "Signal Score": 72,
                    "premium_entry_status": "WAIT FOR EMA8 PULLBACK",
                }
            ),
            now=self.NOW,
        )

        self.assertEqual(buy_now["premium_final_decision"], "BUY NOW")
        self.assertEqual(pullback["premium_final_decision"], "WAIT FOR PULLBACK")

    def test_weak_momentum_stays_watch(self):
        result = decide_premium_entry(
            self.row(
                **{
                    "Signal Stage": "MOMENTUM BUY",
                    "Current Setup Status": "MOMENTUM SETUP",
                    "Trade Status": "NOT ACTIVE",
                    "Signal Score": 36,
                }
            ),
            now=self.NOW,
        )

        self.assertEqual(result["premium_final_decision"], "WATCH")

    def test_extended_buy_now_waits_for_pullback_or_marks_late(self):
        pullback = decide_premium_entry(
            self.row(
                premium_current=10.6,
                premium_ideal_entry_zone="9.8–10.0",
                premium_ema8=10.0,
            ),
            now=self.NOW,
        )
        late = decide_premium_entry(
            self.row(
                premium_current=11.0,
                premium_ideal_entry_zone="9.8–10.0",
                premium_ema8=10.0,
            ),
            now=self.NOW,
        )

        self.assertEqual(pullback["premium_final_decision"], "WAIT FOR PULLBACK")
        self.assertEqual(pullback["signal_lifecycle_stage"], "PULLBACK_EXPECTED")
        self.assertEqual(late["premium_final_decision"], "LATE / MISSED")
        self.assertEqual(late["signal_lifecycle_stage"], "MOVE ALREADY EXTENDED")

    def test_market_closed_and_stale_data_block_buy_now(self):
        closed = decide_premium_entry(
            self.row(), now=datetime(2026, 7, 3, 15, 40, 0)
        )
        stale = decide_premium_entry(
            self.row(premium_candle_time="2026-07-03 11:30:00"), now=self.NOW
        )
        self.assertEqual(
            closed["premium_final_decision"], "MARKET CLOSED / REVIEW ONLY"
        )
        self.assertEqual(stale["premium_final_decision"], "AVOID")
        self.assertEqual(stale["premium_data_status"], "STALE")

    def test_wait_statuses_map_to_clear_final_decisions(self):
        pullback = decide_premium_entry(
            self.row(premium_entry_status="WAIT NEAR PREMIUM SUPPORT"), now=self.NOW
        )
        breakout = decide_premium_entry(
            self.row(premium_entry_status="WAIT FOR PREMIUM BREAKOUT"), now=self.NOW
        )
        self.assertEqual(pullback["premium_final_decision"], "WAIT FOR PULLBACK")
        self.assertEqual(breakout["premium_final_decision"], "WAIT FOR BREAKOUT")


if __name__ == "__main__":
    unittest.main()
