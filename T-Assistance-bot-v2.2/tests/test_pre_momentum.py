import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from pre_momentum.radar import build_pre_momentum, write_pre_momentum_report


def scanner_row(**updates):
    row = {
        "Stock": "HCLTECH",
        "Sector": "IT",
        "Trend": "STRONG BULLISH",
        "Action": "BUY",
        "Signal Stage": "MOMENTUM BUY",
        "Close": 100.0,
        "Day High": 100.4,
        "Day Low": 98.0,
        "Relative Strength": 1.25,
        "Volume Ratio": 1.2,
        "Opportunity Score": 66,
        "Signal Created Time": "2026-07-07 09:40:00",
        "Last Updated Time": "2026-07-07 09:40:00",
    }
    row.update(updates)
    return row


class PreMomentumTests(unittest.TestCase):
    def _root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        (root / "output" / "live").mkdir(parents=True)
        (root / "output" / "history").mkdir(parents=True)
        self.addCleanup(temp.cleanup)
        return root

    def test_building_pressure_before_full_confirmation_is_visible(self):
        root = self._root()
        live = root / "output" / "live"
        history = root / "output" / "history"
        pd.DataFrame([scanner_row()]).to_csv(live / "scanner.csv", index=False)
        for index, score in enumerate((45, 55, 62), 1):
            path = history / f"scanner_20260707_094{index}00.csv"
            pd.DataFrame(
                [scanner_row(**{"Close": 99 + index * 0.2, "Opportunity Score": score})]
            ).to_csv(
                path, index=False
            )
            timestamp = datetime(2026, 7, 7, 9, 40 + index).timestamp()
            os.utime(path, (timestamp, timestamp))

        radar = build_pre_momentum(live, history)

        self.assertEqual(radar.iloc[0]["Stock"], "HCLTECH")
        self.assertIn(radar.iloc[0]["Radar Status"], {"READY TO TRIGGER", "BUILDING"})
        self.assertEqual(radar.iloc[0]["Direction"], "BUY")

    def test_premium_buy_now_becomes_top_fresh_action(self):
        root = self._root()
        live = root / "output" / "live"
        options = live / "options" / "equity"
        options.mkdir(parents=True)
        pd.DataFrame(
            [scanner_row(**{"Signal Stage": "CONFIRMED BUY", "Opportunity Score": 85})]
        ).to_csv(
            live / "scanner.csv", index=False
        )
        pd.DataFrame(
            [{
                "Stock": "HCLTECH",
                "Option Symbol": "HCLTECH26JUL1080CE",
                "premium_current": 59,
                "premium_ideal_entry_zone": "58–60",
                "premium_final_decision": "BUY NOW",
                "premium_entry_status": "BUY NOW",
                "premium_decision_reason": "Premium is near support and moving up.",
            }]
        ).to_csv(options / "signals.csv", index=False)

        text_file, csv_file = write_pre_momentum_report(live, root / "output" / "history")
        radar = pd.read_csv(csv_file)

        self.assertIn("PRE-MOMENTUM RADAR", text_file.read_text(encoding="utf-8"))
        self.assertEqual(radar.iloc[0]["Final Action"], "BUY NOW")
        self.assertEqual(radar.iloc[0]["Radar Status"], "BUY NOW")

    def test_late_option_is_not_shown_as_fresh(self):
        root = self._root()
        live = root / "output" / "live"
        options = live / "options" / "equity"
        options.mkdir(parents=True)
        pd.DataFrame(
            [scanner_row(**{"Signal Stage": "CONFIRMED SELL", "Action": "SELL", "Trend": "STRONG BEARISH"})]
        ).to_csv(
            live / "scanner.csv", index=False
        )
        pd.DataFrame(
            [{
                "Stock": "HCLTECH",
                "Option Symbol": "HCLTECH26JUL1080PE",
                "premium_current": 75,
                "premium_ideal_entry_zone": "55–58",
                "premium_final_decision": "LATE / MISSED",
                "premium_entry_status": "LATE / CHASING",
            }]
        ).to_csv(options / "signals.csv", index=False)

        radar = build_pre_momentum(live, root / "output" / "history")

        self.assertEqual(radar.iloc[0]["Direction"], "SELL")
        self.assertEqual(radar.iloc[0]["Radar Status"], "LATE / CHASING")

    def test_strong_late_but_near_entry_becomes_continuation(self):
        root = self._root()
        live = root / "output" / "live"
        options = live / "options" / "equity"
        options.mkdir(parents=True)
        pd.DataFrame(
            [scanner_row(**{
                "Signal Stage": "MOMENTUM SELL",
                "Action": "SELL",
                "Trend": "STRONG BEARISH",
                "Opportunity Score": 92,
                "Relative Strength": -1.4,
                "Volume Ratio": 1.8,
                "Close": 97.9,
                "Day Low": 97.7,
            })]
        ).to_csv(live / "scanner.csv", index=False)
        pd.DataFrame(
            [{
                "Stock": "HCLTECH",
                "Option Symbol": "HCLTECH26JUL1080PE",
                "premium_current": 75,
                "premium_ideal_entry_zone": "73–76",
                "premium_final_decision": "LATE / MISSED",
                "premium_entry_status": "BUY NOW",
                "Fresh Entry Possible": "YES",
                "Distance From Entry %": 0.4,
            }]
        ).to_csv(options / "signals.csv", index=False)

        radar = build_pre_momentum(live, root / "output" / "history")

        self.assertEqual(radar.iloc[0]["Direction"], "SELL")
        self.assertEqual(radar.iloc[0]["Radar Status"], "CONTINUATION SELL")
        self.assertEqual(radar.iloc[0]["Final Action"], "CONTINUATION SELL")
        self.assertEqual(radar.iloc[0]["Momentum Status"], "IN PROGRESS")

    def test_momentum_signal_locks_original_values_and_updates_current_status(self):
        root = self._root()
        live = root / "output" / "live"
        options = live / "options" / "equity"
        options.mkdir(parents=True)
        pd.DataFrame(
            [scanner_row(**{"Signal Stage": "CONFIRMED SELL", "Action": "SELL", "Trend": "STRONG BEARISH"})]
        ).to_csv(live / "scanner.csv", index=False)
        pd.DataFrame(
            [{
                "Stock": "HCLTECH",
                "Option Symbol": "HCLTECH26JUL1080PE",
                "premium_current": 59,
                "premium_ideal_entry_zone": "58–60",
                "premium_final_decision": "BUY NOW",
                "premium_decision_reason": "Premium is near trigger.",
            }]
        ).to_csv(options / "signals.csv", index=False)

        first = build_pre_momentum(live, root / "output" / "history")
        self.assertEqual(first.iloc[0]["Original Final Action"], "BUY NOW")
        self.assertEqual(first.iloc[0]["Original Premium"], 59)

        pd.DataFrame(
            [{
                "Stock": "HCLTECH",
                "Option Symbol": "HCLTECH26JUL1080PE",
                "premium_current": 82,
                "premium_ideal_entry_zone": "58–60",
                "premium_final_decision": "LATE / MISSED",
            }]
        ).to_csv(options / "signals.csv", index=False)
        second = build_pre_momentum(live, root / "output" / "history")

        self.assertEqual(second.iloc[0]["Original Final Action"], "BUY NOW")
        self.assertEqual(float(second.iloc[0]["Original Premium"]), 59.0)
        self.assertEqual(second.iloc[0]["Current Premium"], 82)
        self.assertEqual(second.iloc[0]["Momentum Status"], "LATE / MISSED")
        self.assertEqual(second.iloc[0]["Current Stage"], "MOVE ALREADY EXTENDED")


if __name__ == "__main__":
    unittest.main()
