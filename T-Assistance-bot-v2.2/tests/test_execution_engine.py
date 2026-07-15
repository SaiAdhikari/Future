import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from execution_engine import config
from execution_engine.candlestick_patterns import analyse_option_premium_candles
from execution_engine.run import run_execution
from execution_engine.trade_state import read_json, write_csv, write_json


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
        (live / "strategies").mkdir(parents=True)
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
            "STARTING_CAPITAL": 50000,
            "MAX_ACTIVE_TRADES": 2,
            "MAX_TRADES_PER_DAY": 6,
            "CAPITAL_PER_TRADE": 25000,
            "MAX_DAILY_REALIZED_LOSS": 5000,
            "MAX_SINGLE_TRADE_RISK": 1400,
            "MAX_SIGNAL_DATA_AGE_SECONDS": 420,
            "MAX_FRESH_SIGNAL_AGE_SECONDS": 600,
            "MOMENTUM_SCALP_TARGET_PCT_MIN": 6,
            "MOMENTUM_SCALP_TARGET_PCT_MAX": 7,
            "TARGET_1_R_MULTIPLE": 1.0,
            "TARGET_2_R_MULTIPLE": 1.5,
            "QUICK_SCALP_TARGET_PCT": 6.0,
            "FULL_EXIT_AT_TARGET_1": True,
            "DISABLE_TARGET_2": True,
            "MIN_OPTION_PREMIUM_FOR_EXECUTION": 15.0,
            "REQUIRE_PATTERN_CONFIRMATION_FOR_ENTRY": False,
            "BLOCK_SAME_SYMBOL_AFTER_SL_TODAY": True,
            "ALLOW_STRATEGY_SIGNALS": True,
            "ALLOWED_STRATEGY_NAMES_FOR_PAPER": {"TRADING VIEW SYSTEM"},
            "TRADING_VIEW_OBSERVATION_SOURCE": "TRADING_VIEW_SYSTEM",
            "TRADING_VIEW_COUNTS_TOWARD_DAILY_LIMIT": True,
            "TRADING_VIEW_COUNTS_TOWARD_SYSTEM_RISK": True,
            "MAX_ACTIVE_TRADING_VIEW_TRADES": 2,
            "CROSS_SOURCE_DUPLICATE_BLOCK": True,
            "CROSS_SOURCE_SAME_SYMBOL_SL_BLOCK": True,
            "TRACK_ACTIVE_OPTION_WITH_MARKET_DATA": False,
            "COMBINED_EXECUTION_POOL": True,
            "TRADING_VIEW_NO_NEW_ENTRY_AFTER": "13:00",
            "SYSTEM_NO_NEW_ENTRY_AFTER": "15:00",
            "SYSTEM_MAX_SIGNAL_DELAY_SECONDS": 0,
            "SYSTEM_MIN_OPTION_PREMIUM_FOR_ENTRY": 0.0,
            "SYSTEM_REJECT_MISSING_ENTRY_ZONE": False,
            "EXECUTION_QUALITY_FILTERS_ENABLED": False,
            "EARLY_DANGER_EXIT_ENABLED": False,
            "PATTERN_CONFIRMATION_ENABLED": False,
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
        self.assertEqual(records[0]["queue_status"], "WAITING")
        self.assertEqual(read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"], [])

        pd.DataFrame([option_signal(premium=100)]).to_csv(signals, index=False)
        _, records, portfolio = run_execution(live, now=datetime(2026, 7, 8, 10, 1, 5))

        self.assertEqual(records[0]["queue_status"], "EXECUTED_PAPER")
        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["status"], "ACTIVE")
        self.assertEqual(float(positions[0]["entry_price"]), 100.5)
        self.assertEqual(float(positions[0]["target_1"]), 106.53)
        self.assertEqual(float(positions[0]["target_2"]), 0.0)
        paper_risk = (
            float(positions[0]["entry_price"]) - float(positions[0]["stop_loss"])
        ) * int(positions[0]["quantity"])
        self.assertLessEqual(paper_risk, config.MAX_SINGLE_TRADE_RISK)

        row = option_signal(premium=111)
        row["Last Updated Time"] = "2026-07-08 10:02:00"
        pd.DataFrame([row]).to_csv(signals, index=False)
        run_execution(live, now=datetime(2026, 7, 8, 10, 2, 5))

        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(positions, [])
        trades = pd.read_csv(config.PAPER_TRADES_STATE)
        self.assertEqual(str(trades.iloc[-1]["status"]), "TARGET_HIT")
        self.assertGreater(float(trades.iloc[-1]["realized_pnl"]), 0)

    def test_two_active_trades_are_allowed_and_third_is_rejected(self):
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
        self.assertEqual(infy["queue_status"], "WAITING")

        pd.DataFrame([option_signal(premium=100), new_row]).to_csv(signals, index=False)
        run_execution(live, now=datetime(2026, 7, 8, 10, 3, 10))
        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(len(positions), 2)

        third = option_signal(stock="TCS", option="TCS26JUL3200CE", premium=40)
        third["Last Updated Time"] = "2026-07-08 10:04:00"
        pd.DataFrame([option_signal(premium=100), new_row, third]).to_csv(signals, index=False)
        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 4, 5))

        tcs = [row for row in records if row["underlying"] == "TCS"][0]
        self.assertEqual(tcs["queue_status"], "ALREADY_ACTIVE")
        self.assertIn("active", tcs["rejection_reason"].lower())

    def test_duplicate_underlying_and_daily_loss_are_rejected(self):
        _, live = self._root()
        signals = live / "options" / "equity" / "signals.csv"
        pd.DataFrame([option_signal(stock="INFY", option="INFY26JUL1500CE", premium=100)]).to_csv(signals, index=False)
        run_execution(live, now=datetime(2026, 7, 8, 10, 0, 0))
        run_execution(live, now=datetime(2026, 7, 8, 10, 1, 5))

        duplicate = option_signal(stock="INFY", option="INFY26JUL1500PE", premium=50)
        duplicate["CE/PE"] = "PE"
        duplicate["Last Updated Time"] = "2026-07-08 10:02:00"
        pd.DataFrame([duplicate]).to_csv(signals, index=False)
        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 2, 5))

        self.assertEqual(records[0]["queue_status"], "ALREADY_ACTIVE")
        self.assertIn("Duplicate Instrument", records[0]["rejection_reason"])

        write_json(
            config.ACTIVE_POSITIONS_STATE,
            {"positions": []},
        )
        write_json(
            config.PAPER_PORTFOLIO_STATE,
            {
                "mode": "paper",
                "trade_date": "2026-07-08",
                "starting_capital": 50000.0,
                "current_capital": 45000.0,
                "available_capital": 45000.0,
                "blocked_capital": 0.0,
                "realized_pnl": -5000.0,
                "unrealized_pnl": 0.0,
                "daily_pnl": -5000.0,
                "daily_return_pct": -10.0,
                "trades_today": 1,
                "updated_at": "2026-07-08 10:03:00",
            },
        )
        fresh = option_signal(stock="TCS", option="TCS26JUL3200CE", premium=80)
        fresh["Last Updated Time"] = "2026-07-08 10:03:00"
        pd.DataFrame([fresh]).to_csv(signals, index=False)
        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 3, 5))
        self.assertIn("DAILY LOSS LIMIT REACHED", records[0]["rejection_reason"])

    def test_same_symbol_reentry_after_sl_is_rejected(self):
        _, live = self._root()
        signals = live / "options" / "equity" / "signals.csv"
        write_csv(
            config.PAPER_TRADES_STATE,
            pd.DataFrame([
                {
                    "execution_id": "old",
                    "signal_id": "old",
                    "source": "PREDICTOR",
                    "strategy_name": "PREDICTOR",
                    "underlying": "M&M",
                    "option_symbol": "MM26JUL3150CE",
                    "option_type": "CE",
                    "signal_time": "2026-07-08 12:30:00",
                    "entry_time": "2026-07-08 12:42:00",
                    "exit_time": "2026-07-08 13:30:00",
                    "entry_price": 73.16,
                    "exit_price": 65.52,
                    "stop_loss": 65.52,
                    "target_1": 80.80,
                    "target_2": 84.62,
                    "quantity": 300,
                    "remaining_quantity": 0,
                    "realized_pnl": -2292.0,
                    "status": "SL_HIT",
                }
            ]),
        )
        fresh = option_signal(stock="M&M", option="MM26JUL3150CE", premium=70)
        fresh["Signal Created Time"] = "2026-07-08 13:35:00"
        fresh["Last Updated Time"] = "2026-07-08 13:35:00"
        pd.DataFrame([fresh]).to_csv(signals, index=False)

        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 13, 35, 30))

        mm = [row for row in records if row["underlying"] == "M&M"][0]
        self.assertEqual(mm["queue_status"], "REJECTED")
        self.assertIn("already hit SL today", mm["rejection_reason"])

    def test_intelligence_ema8_trigger_uses_final_decision_for_execution(self):
        _, live = self._root()
        signals = live / "INTELLIGENCE.csv"
        pd.DataFrame([
            {
                "Section": "TOP 5 ACTIONABLE IDEAS",
                "Stock/Index": "HDFCBANK",
                "Signal Stage": "MOMENTUM BUY",
                "Action": "BUY",
                "Option": "HDFCBANK26JUL825CE",
                "Premium": 15.6,
                "Ideal Entry": "15.04–15.65",
                "Stop Loss": 12.52,
                "Target 1": 20.34,
                "Final Decision": "BUY NOW",
                "Trigger": "EMA8",
                "Signal Time": "2026-07-08 10:00:00",
            }
        ]).to_csv(signals, index=False)

        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 0, 30))

        hdfc = [row for row in records if row["underlying"] == "HDFCBANK"][0]
        self.assertEqual(hdfc["premium_entry_status"], "BUY NOW")
        self.assertEqual(hdfc["queue_status"], "WAITING")

    def test_predictor_signal_survives_five_minute_cycle_plus_entry_delay(self):
        _, live = self._root()
        signals = live / "PREDICTOR.csv"
        pd.DataFrame([
            {
                "Source": "OPTION SIGNAL",
                "Name": "BHARTIARTL",
                "Side": "PE / BEARISH",
                "Decision": "BUY NOW",
                "Bucket": "ENTER NOW",
                "Option": "BHARTIARTL26JUL1920PE",
                "Premium": 41.75,
                "Trigger": "BUY NOW",
                "Entry": "41.23–42.92",
                "SL": 31.16,
                "T1": 57.13,
                "T2": 66.48,
                "Signal Time": "2026-07-08 10:00:00",
                "Status": "NOT ACTIVE",
            }
        ]).to_csv(signals, index=False)

        run_execution(live, now=datetime(2026, 7, 8, 10, 0, 30))
        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 6, 30))

        airtel = [row for row in records if row["underlying"] == "BHARTIARTL"][0]
        self.assertEqual(airtel["queue_status"], "EXECUTED_PAPER")
        raw_entry = 41.75
        expected_entry = round(raw_entry * 1.005, 2)
        expected_stop = round(raw_entry * (1 - 5.5 / 100), 2)
        self.assertAlmostEqual(float(airtel["entry_price"]), expected_entry)
        self.assertAlmostEqual(float(airtel["target_1"]), round(expected_entry * 1.06, 2))
        self.assertAlmostEqual(float(airtel["target_2"]), 0.0)

    def test_option_premium_candlestick_patterns_are_deterministic(self):
        hammer = analyse_option_premium_candles([
            {"open": 100, "high": 101, "low": 95, "close": 96},
            {"open": 96, "high": 98, "low": 90, "close": 97},
        ])
        self.assertEqual(hammer["pattern"], "HAMMER")
        self.assertEqual(hammer["filter"], "CONFIRM")

        shooting_star = analyse_option_premium_candles([
            {"open": 100, "high": 104, "low": 99, "close": 103},
            {"open": 103, "high": 112, "low": 101, "close": 102},
        ])
        self.assertEqual(shooting_star["pattern"], "SHOOTING STAR")
        self.assertEqual(shooting_star["filter"], "BLOCK")

        morning_star = analyse_option_premium_candles([
            {"open": 100, "high": 102, "low": 90, "close": 92},
            {"open": 91, "high": 94, "low": 89, "close": 92},
            {"open": 93, "high": 101, "low": 92, "close": 99},
        ])
        self.assertEqual(morning_star["pattern"], "MORNING STAR")
        self.assertEqual(morning_star["filter"], "CONFIRM")

        evening_star = analyse_option_premium_candles([
            {"open": 90, "high": 101, "low": 89, "close": 100},
            {"open": 101, "high": 104, "low": 99, "close": 101},
            {"open": 100, "high": 101, "low": 91, "close": 94},
        ])
        self.assertEqual(evening_star["pattern"], "EVENING STAR")
        self.assertEqual(evening_star["filter"], "BLOCK")

    def test_trading_view_strategy_is_separated_for_paper_execution(self):
        _, live = self._root()
        signals = live / "strategies" / "strategy_signals.csv"
        pd.DataFrame([
            {
                "Strategy Name": "Trading View System",
                "Strategy Key": "TV_HCLTECH_20260708_1000",
                "Underlying": "HCLTECH",
                "Option Type": "CE",
                "Option": "HCLTECH26JUL1080CE",
                "Signal Stage": "TRADING_VIEW_BUY",
                "Status": "WAITING FOR ENTRY",
                "Action": "BUY",
                "Signal Time": "2026-07-08 10:00:00",
                "Last Updated Time": "2026-07-08 10:00:00",
                "Current Premium": 50,
                "Entry": 50,
                "Stop Loss": 45,
                "Target 1": 55,
                "Target 2": 57.5,
                "Strategy Quality": 90,
                "Reason": "TradingView confluence test",
            },
            {
                "Strategy Name": "Bank Nifty 3C's",
                "Strategy Key": "BN_20260708_1000",
                "Underlying": "BANKNIFTY",
                "Option Type": "CE",
                "Option": "BANKNIFTY26JUL58000CE",
                "Signal Stage": "TRIGGERED",
                "Status": "WAITING FOR ENTRY",
                "Action": "BUY",
                "Signal Time": "2026-07-08 10:00:00",
                "Last Updated Time": "2026-07-08 10:00:00",
                "Current Premium": 200,
                "Entry": 200,
                "Stop Loss": 180,
                "Target 1": 220,
                "Target 2": 230,
                "Strategy Quality": 90,
                "Reason": "Non-TradingView strategy should be gated",
            },
        ]).to_csv(signals, index=False)

        _, records, _ = run_execution(live, now=datetime(2026, 7, 8, 10, 0, 30))

        tv = [row for row in records if row["underlying"] == "HCLTECH"][0]
        bank = [row for row in records if row["underlying"] == "BANKNIFTY"][0]
        self.assertEqual(tv["source"], "TRADING_VIEW_SYSTEM")
        self.assertEqual(tv["queue_status"], "WAITING")
        self.assertEqual(bank["source"], "STRATEGY")
        self.assertIn("not enabled for paper execution", bank["rejection_reason"])

    def test_trading_view_observation_does_not_consume_system_trade_count(self):
        _, live = self._root()
        strategy_signals = live / "strategies" / "strategy_signals.csv"
        option_signals = live / "options" / "equity" / "signals.csv"
        tv_row = {
            "Strategy Name": "Trading View System",
            "Strategy Key": "TV_HCLTECH_20260708_1000",
            "Underlying": "HCLTECH",
            "Option Type": "CE",
            "Option": "HCLTECH26JUL1080CE",
            "Signal Stage": "TRADING_VIEW_BUY",
            "Status": "WAITING FOR ENTRY",
            "Action": "BUY",
            "Signal Time": "2026-07-08 10:00:00",
            "Last Updated Time": "2026-07-08 10:00:00",
            "Current Premium": 50,
            "Entry": 50,
            "Stop Loss": 45,
            "Target 1": 55,
            "Target 2": 57.5,
            "Strategy Quality": 90,
            "Reason": "TradingView confluence test",
        }
        pd.DataFrame([tv_row]).to_csv(strategy_signals, index=False)
        system_row = option_signal(stock="INFY", option="INFY26JUL1500CE", premium=100)
        pd.DataFrame([system_row]).to_csv(option_signals, index=False)

        run_execution(live, now=datetime(2026, 7, 8, 10, 0, 0))
        _, records, portfolio = run_execution(live, now=datetime(2026, 7, 8, 10, 1, 5))

        positions = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})["positions"]
        self.assertEqual(len(positions), 2)
        self.assertEqual(int(portfolio.get("trades_today", 0)), 2)
        self.assertEqual(int(portfolio.get("trading_view_trades_today", 0)), 1)
        self.assertEqual(
            sorted(position["source"] for position in positions),
            ["OPTION_ENGINE", "TRADING_VIEW_SYSTEM"],
        )


if __name__ == "__main__":
    unittest.main()
