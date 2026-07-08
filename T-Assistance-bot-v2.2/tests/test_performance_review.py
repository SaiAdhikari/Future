import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from performance_review.writer import write_performance_review


NOW = datetime(2026, 7, 8, 15, 35, 0)


class PerformanceReviewTests(unittest.TestCase):
    def _root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        self.addCleanup(temp.cleanup)
        (root / "output" / "live" / "options" / "equity").mkdir(parents=True)
        (root / "output" / "live" / "options" / "index").mkdir(parents=True)
        (root / "output" / "live" / "strategies").mkdir(parents=True)
        (root / "option_engine" / "state").mkdir(parents=True)
        return root

    def test_review_splits_system_strategy_and_missed_moves(self):
        root = self._root()
        live = root / "output" / "live"
        pd.DataFrame([{
            "Stock": "SUNPHARMA", "CE/PE": "PE",
            "Option Symbol": "SUNPHARMA26JUL1860PE",
            "premium_signal_time": "2026-07-08 10:00:00",
            "premium_final_decision": "BUY NOW",
            "Option Entry": 20, "Option SL": 16,
            "Option Target 1": 28, "Option Target 2": 32,
            "premium_current": 29, "Trade Status": "NOT ACTIVE",
        }]).to_csv(live / "options" / "equity" / "signals.csv", index=False)
        pd.DataFrame(columns=["Stock"]).to_csv(live / "options" / "index" / "signals.csv", index=False)
        pd.DataFrame([{
            "Stock": "SUNPHARMA", "Option Symbol": "SUNPHARMA26JUL1860PE",
            "Last Seen Time": "2026-07-08 15:20:00",
            "Move From Signal %": 45.0,
        }]).to_csv(root / "option_engine" / "state" / "option_observations.csv", index=False)
        pd.DataFrame([{
            "Strategy Key": "NIFTY_8_EMA", "Strategy Name": "NIFTY EMA",
            "Generated At": "2026-07-08 12:30:00",
            "Level Basis": "OPTION PREMIUM", "Option Type": "PE",
            "Option": "NIFTY2671424400PE", "Signal Time": "2026-07-08 12:30:00",
            "Status": "SL HIT", "Entry": 272, "Stop Loss": 257,
            "Target 1": 302, "Target 2": 317, "Current Premium": 250,
        }]).to_csv(live / "strategies" / "strategy_history.csv", index=False)
        pd.DataFrame([{
            "Stock": "WIPRO", "Direction": "SELL",
            "Original Option": "WIPRO26JUL170PE",
            "Momentum Created Time": "2026-07-08 13:00:00",
            "Original Final Action": "WAIT FOR BREAKOUT",
            "Original Premium": 5.0, "Current Premium": 5.8,
            "Momentum Status": "LATE / MISSED",
        }]).to_csv(live / "PRE_MOMENTUM.csv", index=False)

        text_file, csv_file, missed_text, missed_csv = write_performance_review(
            live, now=NOW
        )
        text = text_file.read_text(encoding="utf-8")
        csv = pd.read_csv(csv_file)
        missed = pd.read_csv(missed_csv)

        self.assertIn("PERFORMANCE REVIEW", text)
        self.assertIn("SYSTEM PASSED", text)
        self.assertIn("STRATEGY FAILED", text)
        self.assertIn("MISSED MOVES", missed_text.read_text(encoding="utf-8"))
        self.assertIn("PASSED", set(csv["Result"]))
        self.assertIn("FAILED", set(csv["Result"]))
        self.assertIn("MISSED", set(missed["Result"]))


if __name__ == "__main__":
    unittest.main()
