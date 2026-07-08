import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from intelligence.report import write_intelligence_report


NOW = datetime(2026, 7, 3, 12, 0, 0)


def option_row(**updates):
    row = {
        "Asset Type": "STOCK",
        "Stock": "RELIANCE",
        "Sector": "ENERGY",
        "Signal Stage": "CONFIRMED BUY",
        "Action": "BUY",
        "Stock Trend": "STRONG BULLISH",
        "Trade Status": "WAITING FOR ENTRY",
        "Current Setup Status": "FRESH TRADABLE",
        "Trade Quality": "GOOD",
        "Fresh Entry Allowed": True,
        "Entry Missed": False,
        "Reversal Warning": False,
        "Gap Up Old Trade": False,
        "Option Symbol": "RELIANCE100CE",
        "CE/PE": "CE",
        "LTP": 10,
        "Bid": 9.9,
        "Ask": 10,
        "Signal Score": 82,
        "Option SL": 8,
        "Option Target 1": 13,
        "premium_current": 10,
        "premium_ideal_entry_zone": "9.8–10.2",
        "premium_entry_status": "BUY NOW",
        "premium_entry_quality": "★★★★☆",
        "premium_entry_trigger": "EMA8",
        "premium_entry_note": "Premium is near EMA8.",
        "premium_candle_time": "2026-07-03 11:55:00",
        "premium_signal_time": "2026-07-03 11:30:00",
        "premium_entry_time": "2026-07-03 11:55:00",
        "Signal Created Time": "2026-07-03 11:30:00",
        "Last Updated Time": "2026-07-03 11:58:00",
        "rr_ideal": "1:2.0",
    }
    row.update(updates)
    return row


class IntelligenceReportTests(unittest.TestCase):
    def _files(self, root, row=None):
        live = root / "output" / "live"
        equity = live / "options" / "equity"
        index = live / "options" / "index"
        movement_state = root / "intelligence" / "state"
        equity.mkdir(parents=True)
        index.mkdir(parents=True)
        movement_state.mkdir(parents=True)

        pd.DataFrame(
            [{
                "Stock": "RELIANCE", "Sector": "ENERGY",
                "Trend": "STRONG BULLISH", "Action": "BUY",
                "Signal Stage": "CONFIRMED BUY", "Reason": "Trend strong",
                "Opportunity Score": 85, "Signal Created Time": "2026-07-03 11:30:00",
                "Is Late Entry": False,
            }]
        ).to_csv(live / "scanner.csv", index=False)
        pd.DataFrame(
            [
                {"Index": "NIFTY", "Trend": "BULLISH", "Change": 0.4},
                {"Index": "BANKNIFTY", "Trend": "SIDEWAYS", "Change": 0.1},
            ]
        ).to_csv(live / "index_summary.csv", index=False)
        (live / "market_summary.txt").write_text(
            "Overall Market Bias: BULLISH\n", encoding="utf-8"
        )
        (live / "sector_summary.txt").write_text(
            "SECTOR SUMMARY\n"
            "==============================================================================\n\n"
            "SECTOR  AVG RANK  AVG STRENGTH  BULLISH  BEARISH\n"
            "------  --------  ------------  -------  -------\n"
            "ENERGY  80.0      75.0          1        0\n",
            encoding="utf-8",
        )
        equity_frame = pd.DataFrame([row or option_row()])
        equity_frame.to_csv(equity / "signals.csv", index=False)
        pd.DataFrame(columns=equity_frame.columns).to_csv(
            index / "signals.csv", index=False
        )
        pd.DataFrame(
            [
                {
                    "Index": "NIFTY", "Data Time": "2026-07-03 11:55:00",
                    "Outlook": "BULLISH", "Movement Score": 65,
                    "Evidence": "HIGH", "Confirmation": "CONFIRMED",
                    "Weighted 15m %": 0.24, "Breadth Up": 8,
                    "Breadth Down": 1, "Breadth Flat": 1,
                    "Spot 15m %": 0.2, "OI View": "PUT WRITING",
                    "Weight Coverage %": 53.68,
                    "Track Record": "2/3 correct (early sample)",
                },
                {
                    "Index": "BANKNIFTY", "Data Time": "2026-07-03 11:55:00",
                    "Outlook": "SIDEWAYS", "Movement Score": 5,
                    "Evidence": "LOW", "Confirmation": "NOT DIRECTIONAL",
                    "Weighted 15m %": 0.01, "Breadth Up": 2,
                    "Breadth Down": 2, "Breadth Flat": 6,
                    "Spot 15m %": 0.01, "OI View": "NEUTRAL",
                    "Weight Coverage %": 86.59,
                    "Track Record": "No completed checks",
                },
            ]
        ).to_csv(movement_state / "movement_latest.csv", index=False)

        times = {
            live / "scanner.csv": datetime(2026, 7, 3, 11, 58).timestamp(),
            live / "index_summary.csv": datetime(2026, 7, 3, 11, 58).timestamp(),
            live / "market_summary.txt": datetime(2026, 7, 3, 11, 58).timestamp(),
            live / "sector_summary.txt": datetime(2026, 7, 3, 11, 58).timestamp(),
            equity / "signals.csv": datetime(2026, 7, 3, 11, 59).timestamp(),
            index / "signals.csv": datetime(2026, 7, 3, 11, 59).timestamp(),
            movement_state / "movement_latest.csv": datetime(2026, 7, 3, 11, 59).timestamp(),
        }
        for path, timestamp in times.items():
            os.utime(path, (timestamp, timestamp))
        return live, equity, index

    def test_valid_sources_generate_actionable_report_and_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            live, _, _ = self._files(Path(temp))
            text_file, csv_file = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")
            csv = pd.read_csv(csv_file)

        self.assertIn("Data Status: VALID", text)
        for section in (
            "1. TOP 5 ACTIONABLE IDEAS", "2. ACTIVE TRACKED TRADES",
            "3. CLOSED / EXPIRED SIGNALS", "4. MARKET SNAPSHOT",
            "5. SECTOR STRENGTH", "6. NEAR-TERM INDEX GUIDE",
            "7. INDEX OPTION OUTLOOK", "8. STOCK TRADE INTELLIGENCE",
            "9. WAITLIST", "10. AVOID / LATE ENTRIES", "11. DATA FRESHNESS",
        ):
            self.assertIn(section, text)
        self.assertNotIn("PHASE", text)
        self.assertIn("SUPPORTS TRADE", text)
        self.assertIn("RELIANCE100CE", text)
        self.assertIn("BUY NOW", text)
        self.assertEqual(csv.iloc[0]["Section"], "TOP 5 ACTIONABLE IDEAS")

    def test_closed_trade_has_one_clear_no_entry_instruction(self):
        closed = option_row(
            **{
                "Trade Status": "CLOSED", "Current Setup Status": "CLOSED",
                "Fresh Entry Allowed": False, "premium_entry_status": "BUY NOW",
            }
        )
        with tempfile.TemporaryDirectory() as temp:
            live, _, _ = self._files(Path(temp), row=closed)
            text_file, _ = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")
        stock_section = text.split("8. STOCK TRADE INTELLIGENCE", 1)[1].split(
            "9. WAITLIST", 1
        )[0]
        self.assertIn("CLOSED", stock_section)
        self.assertIn("NO NEW ENTRY", stock_section)

    def test_stale_option_files_are_rejected_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            live, equity, index = self._files(Path(temp))
            stale = datetime(2026, 7, 3, 11, 0).timestamp()
            os.utime(equity / "signals.csv", (stale, stale))
            os.utime(index / "signals.csv", (stale, stale))
            text_file, csv_file = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")
            csv = pd.read_csv(csv_file)

        self.assertIn("REJECTED — NO FRESH TRADE DECISIONS", text)
        self.assertIn("Older than scanner.csv", text)
        self.assertNotIn("RELIANCE100CE", text)
        self.assertTrue(csv.empty)

    def test_invalid_entry_timestamp_is_avoided(self):
        invalid = option_row(premium_entry_time="2026-07-03 11:00:00")
        with tempfile.TemporaryDirectory() as temp:
            live, _, _ = self._files(Path(temp), row=invalid)
            text_file, csv_file = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")
            csv = pd.read_csv(csv_file)

        self.assertIn("Entry timestamp predates signal timestamp", text)
        self.assertIn("AVOID", text)
        self.assertTrue(csv.empty)

    def test_stale_movement_candles_are_not_used_for_alignment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            live, _, _ = self._files(root)
            movement_file = root / "intelligence" / "state" / "movement_latest.csv"
            movement = pd.read_csv(movement_file)
            movement["Data Time"] = "2026-07-02 15:25:00"
            movement.to_csv(movement_file, index=False)
            current = datetime(2026, 7, 3, 11, 59).timestamp()
            os.utime(movement_file, (current, current))
            text_file, csv_file = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")
            csv = pd.read_csv(csv_file)

        self.assertIn("Movement candles are stale or invalid", text)
        self.assertEqual(csv.iloc[0]["Movement Alignment"], "UNAVAILABLE")

    def test_developing_high_evidence_movement_is_shown_as_expansion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            live, _, _ = self._files(root)
            movement_file = root / "intelligence" / "state" / "movement_latest.csv"
            movement = pd.read_csv(movement_file)
            movement.loc[movement["Index"].eq("NIFTY"), "Outlook"] = "BEARISH"
            movement.loc[movement["Index"].eq("NIFTY"), "Movement Score"] = -96.9
            movement.loc[movement["Index"].eq("NIFTY"), "Evidence"] = "HIGH"
            movement.loc[movement["Index"].eq("NIFTY"), "Confirmation"] = "DEVELOPING"
            movement.loc[movement["Index"].eq("NIFTY"), "Breadth Up"] = 0
            movement.loc[movement["Index"].eq("NIFTY"), "Breadth Down"] = 10
            movement.loc[movement["Index"].eq("NIFTY"), "OI View"] = "CALL WRITING, PE LONG BUILD-UP"
            movement.to_csv(movement_file, index=False)
            current = datetime(2026, 7, 3, 11, 59).timestamp()
            os.utime(movement_file, (current, current))
            text_file, _ = write_intelligence_report(
                live_dir=live, now=NOW, announce=False
            )
            text = text_file.read_text(encoding="utf-8")

        self.assertIn("MARKET EXPANSION ALERT", text)
        self.assertIn("BEARISH EXPANSION BUILDING", text)
        self.assertIn("PE BUYING", text)
        self.assertIn("HIGH", text)


if __name__ == "__main__":
    unittest.main()
