import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from future_predictor.writer import write_predictor_report


NOW = datetime(2026, 7, 8, 10, 0, 0)


class FuturePredictorTests(unittest.TestCase):
    def _root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        self.addCleanup(temp.cleanup)
        (root / "output" / "live" / "options" / "equity").mkdir(parents=True)
        (root / "output" / "live" / "options" / "index").mkdir(parents=True)
        (root / "output" / "live" / "strategies").mkdir(parents=True)
        (root / "intelligence" / "state").mkdir(parents=True)
        return root

    def test_predictor_combines_index_options_momentum_and_strategies(self):
        root = self._root()
        live = root / "output" / "live"
        pd.DataFrame([{
            "Index": "NIFTY", "Data Time": "2026-07-08 09:55:00",
            "Outlook": "BEARISH", "Movement Score": -88,
            "Evidence": "HIGH", "Confirmation": "DEVELOPING",
            "Breadth Up": 0, "Breadth Down": 10,
            "OI View": "CALL WRITING, PE LONG BUILD-UP",
        }]).to_csv(root / "intelligence" / "state" / "movement_latest.csv", index=False)
        pd.DataFrame([{
            "Stock": "SUNPHARMA", "Action": "SELL", "CE/PE": "PE",
            "Option Symbol": "SUNPHARMA26JUL1860PE",
            "premium_current": 20.5, "premium_final_decision": "BUY NOW",
            "premium_entry_status": "BUY NOW",
            "premium_ideal_entry_zone": "19.8–20.6",
            "Option SL": 16.4, "Option Target 1": 27.0, "Option Target 2": 31.5,
            "premium_signal_time": "2026-07-08 09:50:00",
            "premium_decision_reason": "Premium is near valid trigger.",
        }]).to_csv(live / "options" / "equity" / "signals.csv", index=False)
        pd.DataFrame(columns=["Stock"]).to_csv(live / "options" / "index" / "signals.csv", index=False)
        pd.DataFrame([{
            "Stock": "SUNPHARMA", "Direction": "SELL",
            "Original Radar Status": "READY TO BREAKOUT",
            "Original Final Action": "WAIT FOR BREAKOUT",
            "Momentum Created Time": "2026-07-08 09:45:00",
            "Original Option": "SUNPHARMA26JUL1860PE",
            "Original Premium": 19.5, "Original Ideal Entry": "19.8–20.6",
            "Current Premium": 20.5, "Momentum Status": "WAITING FOR TRIGGER",
            "Journey Note": "Original preparation signal is locked.",
        }]).to_csv(live / "PRE_MOMENTUM.csv", index=False)
        pd.DataFrame([{
            "Generated At": "2026-07-08 09:55:00",
            "Strategy Name": "Buyers and Sellers", "Option Type": "PE",
            "Option": "NIFTY2671424400PE", "Status": "WAITING FOR BREAKOUT",
            "Current Premium": 43, "Zone": "45", "Entry": 45,
            "Stop Loss": 36, "Target 1": 54, "Target 2": 63,
            "Signal Time": "2026-07-08 09:55:00",
            "Reason": "Ready when premium crosses 45.",
        }]).to_csv(live / "strategies" / "strategy_history.csv", index=False)

        text_file, csv_file = write_predictor_report(live, now=NOW)
        text = text_file.read_text(encoding="utf-8")
        csv = pd.read_csv(csv_file)

        self.assertIn("FUTURE PREDICTOR", text)
        self.assertIn("BEARISH EXPANSION BUILDING", text)
        self.assertIn("SUNPHARMA26JUL1860PE", text)
        self.assertIn("NIFTY2671424400PE", text)
        self.assertIn("ENTER NOW", set(csv["Bucket"]))
        self.assertIn("READY / WAIT FOR TRIGGER", set(csv["Bucket"]))


if __name__ == "__main__":
    unittest.main()
