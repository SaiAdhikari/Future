"""Execution Engine configuration.

Paper mode only.  These settings intentionally sit outside scanner, option,
intelligence, and strategy logic.
"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = PROJECT_ROOT / "output" / "live"
STATE_DIR = PROJECT_ROOT / "execution_engine" / "state"
OUTPUT_DIR = LIVE_DIR / "execution"

EXECUTION_MODE = "paper"

STARTING_CAPITAL = 25000

MAX_ACTIVE_TRADES = 1
MAX_TRADES_PER_DAY = 5
MAX_DAILY_LOSS_PCT = 10
MAX_SINGLE_TRADE_LOSS_PCT = 10

TARGET_PROFIT_PCT_MIN = 5
TARGET_PROFIT_PCT_MAX = 10

ENTRY_DELAY_SECONDS = 60
NO_NEW_ENTRY_AFTER = "15:00"
FORCE_EXIT_TIME = "15:15"

ALLOW_STRATEGY_SIGNALS = True
ALLOW_INTELLIGENCE_SIGNALS = True
ALLOW_OPTION_ENGINE_SIGNALS = True
ALLOW_MOMENTUM_SIGNALS = False
ALLOW_PREPARE_SIGNALS = False
ALLOW_CONFIRMED_SIGNALS = True

PAPER_ORDER_TYPE = "MARKET"
SLIPPAGE_PCT = 0.5

EXECUTION_QUEUE_STATE = STATE_DIR / "execution_queue.json"
ACTIVE_POSITIONS_STATE = STATE_DIR / "active_positions.json"
PAPER_PORTFOLIO_STATE = STATE_DIR / "paper_portfolio.json"
PAPER_TRADES_STATE = STATE_DIR / "paper_trades.csv"
TRADE_JOURNAL_STATE = STATE_DIR / "trade_journal.csv"
CAPITAL_CURVE_STATE = STATE_DIR / "capital_curve.csv"

EXECUTION_QUEUE_TXT = OUTPUT_DIR / "execution_queue.txt"
EXECUTION_QUEUE_JSON = OUTPUT_DIR / "execution_queue.json"
PAPER_DASHBOARD_TXT = OUTPUT_DIR / "paper_dashboard.txt"
OPEN_TRADES_TXT = OUTPUT_DIR / "open_trades.txt"
CLOSED_TRADES_TXT = OUTPUT_DIR / "closed_trades.txt"
MISSED_TRADES_TXT = OUTPUT_DIR / "missed_trades.txt"
REJECTED_SIGNALS_TXT = OUTPUT_DIR / "rejected_signals.txt"
PERFORMANCE_SUMMARY_TXT = OUTPUT_DIR / "performance_summary.txt"
CAPITAL_CURVE_OUTPUT = OUTPUT_DIR / "capital_curve.csv"

