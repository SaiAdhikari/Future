import unittest

import pandas as pd

from option_engine.journey import enrich_journey, journey_for


class SignalJourneyTests(unittest.TestCase):
    def test_near_entry_stays_reviewable(self):
        row = {
            "Entry": 100,
            "SL": 80,
            "Target": 130,
            "Target 2": 160,
            "Current LTP": 102,
            "Status": "ACTIVE",
            "Current Setup Status": "ACTIVE OLD TRADE",
        }

        journey = journey_for(row)

        self.assertEqual(journey["Journey Status"], "NEAR ENTRY")
        self.assertEqual(journey["Fresh Entry Possible"], "REVIEW")

    def test_running_trade_is_not_fresh_entry(self):
        row = {
            "Entry": 100,
            "SL": 80,
            "Target": 130,
            "Target 2": 160,
            "Current LTP": 122,
            "Status": "ACTIVE",
        }

        journey = journey_for(row)

        self.assertIn(journey["Journey Status"], {"IN PROGRESS", "RUNNING WELL"})
        self.assertEqual(journey["Fresh Entry Possible"], "NO — ALREADY MOVING")

    def test_terminal_status_is_respected(self):
        frame = enrich_journey(
            pd.DataFrame(
                [{
                    "Entry": 100,
                    "SL": 80,
                    "Target": 130,
                    "Target 2": 160,
                    "Current LTP": 78,
                    "Status": "SL HIT",
                }]
            )
        )

        self.assertEqual(frame.iloc[0]["Journey Status"], "SL HIT")
        self.assertEqual(frame.iloc[0]["Fresh Entry Possible"], "NO")


if __name__ == "__main__":
    unittest.main()
