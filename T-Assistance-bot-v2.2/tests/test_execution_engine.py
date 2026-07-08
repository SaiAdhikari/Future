import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from execution_engine import config
from execution_engine.run import run_execution
from execution_engine.trade_state import read_json


def option_signal(stock="HCLTECH", option="HCLTECH26JUL1080CE", premium=100):
    return {
        "Stock": stock,
        "Option Symbol": option,
        "CE/PE": "CE",
        "Signal Stage": "CONFIRMED BUY",
        "Action": "BUY",
        "premium_final_decision": "BUY NOW",
        "premium_entry_status": "BUY NOW",
        "premium_current": premium,
        "Option Entry": premium,
        "Option SL": premium * 0.90,
        "Option Target 1": premium * 1.05,
        "Option Target 2": premium * 1.10,
        "Fresh Entry Allowed": "YES",
        "Signal Created Time": "2026-07-08 10:00:00",
        "Last Updated Time": "2026-07-08 10:00:00",
        "Signal Score": 95,
        "Reason": "Test confirmed signal",
    }


class ExecutionEngineTests(unittest.TestCase):
    def _root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        live = root / "output" / "live"
        (live / "options" / "equity").mkdir(parents=True)
        state = root / "execution_engine" / "state"
        output = live / "execution"
        old_values = {}
        for name, value in {
            "LIVE_DIR": live,
            "STATE_DIR": state,
            "OUTPUT_DIR": output,
            "EXECUTION_QUEUE_STATE": state / "execution_queue.json",
            "ACTIVE_POSITIONS_STATE": state / "active_positions.json",
            "PAPER_PORTFOLIO_STATE": state / "paper_portfolio.json",
            "PAPER_TRADES_STATE": state / "paper_trades.csv",
            "TRADE_JOURNAL_STATE": state / "trade_journal.csv",
            "CAPITAL_CURVE_STATE": state / "capital_curve.csv",
            "EXECUTION_QUEUE_TXT": output / "execution_queue.txt",
            "EXECUTION_QUEUE_JSON": output / "execution_queue.json",
            "PAPER_DASHBOARD_TXT": output / "paper_dashboard.txt",
            "OPEN_TRADES_TXT": output / "open_trades.txt",
            "CLOSED_TRADES_TXT": output / "closed_trades.txt",
            "MISSED_TRADES_TXT": output / "missed_trades.txt",
            "REJECTED_SIGNALS_TXT": output / "rejected_signals.txt",
            "PERFORMANCE_SUMMARY_TXT": output / "performance_summary.txt",
            "CAPITAL_CURVE_OUTPUT": output / "capital_curve.csv",
        }.items():
            old_values[name] = getattr(config, name)
            setattr(config, name, value)
        self.addCleanup(lambda: [setattr(config, name, value) for name, value in old_values.items()])
        self.addCleanup(temp.cleanup)
        return root, live

    def test_signal_waits_then_enters_paper_trade_and_updates_target(self):
        _, live = self._root()
        signals = live / "options" / "equity" / "signals.csv"
        pd.DataFrame([option_signal(premium=100)]).to_csv(signals, index=False)

        paths, records, portfolio = run_execution(live, now=datetime(2026, 7, 8, 10, 0, 0))

        self.assertTrue(paths["dashboard"].exists())
        self.assertEqual(records[0]["queue_status"], "WAITING_TRIGGER")
        self.assertEqual(read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"], [])

        pd.DataFrame([option_signal(premium=100)]).to_csv(signals, index=False)
        _, records, portfolio = run_execution(live, now=datetime(2026, 7, 8, 10, 1, 5))

        self.assertEqual(records[0]["queue_status"], "EXECUTED_PAPER")
        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["status"], "ACTIVE")

        row = option_signal(premium=106)
        row["Last Updated Time"] = "2026-07-08 10:02:00"
        pd.DataFrame([row]).to_csv(signals, index=False)
        run_execution(live, now=datetime(2026, 7, 8, 10, 2, 5))

        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(positions[0]["status"], "TARGET_1_HIT")
        self.assertGreater(float(positions[0]["realized_pnl"]), 0)

    def test_one_active_trade_rejects_new_signal(self):
        _, live = self._root()
        signals = live / "options" / "equity" / "signals.csv"
        pd.DataFrame([option_signal(premium=100)]).to_csv(signals, index=False)
        run_execution(live, now=datetime(2026, 7, 8, 10, 0, 0))
        run_execution(live, now=datetime(2026, 7, 8, 10, 1, 5))

        new_row = option_signal(stock="INFY", option="INFY26JUL1500CE", premium=50)
        new_row["Last Updated Time"] = "2026-07-08 10:02:00"
        pd.DataFrame([option_signal(premium=100), new_row]).to_csv(signals, index=False)
        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 2, 5))

        infy = [row for row in records if row["underlying"] == "INFY"][0]
        self.assertEqual(infy["queue_status"], "ALREADY_ACTIVE")
        self.assertIn("active trade", infy["rejection_reason"].lower())


if __name__ == "__main__":
    unittest.main()
