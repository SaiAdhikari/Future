"""Paths and column contracts for Option Engine V1."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCANNER_FILE = PROJECT_ROOT / "output" / "live" / "scanner.csv"
INDEX_FILE = PROJECT_ROOT / "output" / "live" / "index_summary.csv"

OPTIONS_LIVE_DIR = PROJECT_ROOT / "output" / "live" / "options"
EQUITY_OPTIONS_DIR = OPTIONS_LIVE_DIR / "equity"
INDEX_OPTIONS_DIR = OPTIONS_LIVE_DIR / "index"

OPTION_SIGNALS_CSV = EQUITY_OPTIONS_DIR / "signals.csv"
OPTION_SIGNALS_TEXT = EQUITY_OPTIONS_DIR / "signals.txt"
OPTION_WATCHLIST_TEXT = EQUITY_OPTIONS_DIR / "watchlist.txt"
OPTION_DASHBOARD_TEXT = EQUITY_OPTIONS_DIR / "dashboard.txt"

INDEX_OPTION_SIGNALS_CSV = INDEX_OPTIONS_DIR / "signals.csv"
INDEX_OPTION_SIGNALS_TEXT = INDEX_OPTIONS_DIR / "signals.txt"
INDEX_OPTION_WATCHLIST_TEXT = INDEX_OPTIONS_DIR / "watchlist.txt"
INDEX_OPTION_DASHBOARD_TEXT = INDEX_OPTIONS_DIR / "dashboard.txt"
OPTION_OVERVIEW_TEXT = OPTIONS_LIVE_DIR / "overview.txt"
OPTION_ROOT_WATCHLIST_TEXT = OPTIONS_LIVE_DIR / "watchlist.txt"
MOMENTUM_SUMMARY_TEXT = OPTIONS_LIVE_DIR / "momentum_summary.txt"
OPTION_HISTORY_DIR = PROJECT_ROOT / "output" / "history" / "options"
OPTION_CACHE_DIR = Path(__file__).resolve().parent / "cache"
OPTION_STATE_DIR = Path(__file__).resolve().parent / "state"
NFO_INSTRUMENT_CACHE = OPTION_CACHE_DIR / "nfo_instruments.csv"
OPTION_LOG_FILE = OPTION_CACHE_DIR / "option_engine_v2.log"
TRADE_STATE_FILE = OPTION_STATE_DIR / "trades.csv"
TRADE_JOURNAL_FILE = OPTION_STATE_DIR / "trade_journal.csv"
SIGNAL_STATE_FILE = OPTION_STATE_DIR / "signals.csv"
SIGNAL_TIMELINE_FILE = OPTION_STATE_DIR / "signal_timeline.csv"
OPTION_OBSERVATION_FILE = OPTION_STATE_DIR / "option_observations.csv"

REQUIRED_SCANNER_COLUMNS = (
    "Stock",
    "Sector",
    "Trend",
    "Status",
    "Action",
    "Close",
    "Day High",
    "Day Low",
    "Opportunity Score",
    "Confidence",
    "Reason",
    "Signal Stage",
    "Trade Status",
    "Option Bias",
    "Timing Score",
    "Signal Created Time",
    "Last Updated Time",
    "Signal Age",
    "Is Late Entry",
    "Is Confirmed",
    "Is Momentum",
    "Is Watchlist",
)

OPTION_SIGNAL_COLUMNS = (
    "Asset Type",
    "Stock",
    "Sector",
    "Signal Stage",
    "Action",
    "Trade Status",
    "Option Bias",
    "Stock Action",
    "Stock Trend",
    "Stock Close",
    "Suggested Option",
    "Option Type",
    "ATM Strike",
    "Option Signal Score",
    "Trade Quality",
    "Signal Confidence",
    "Underlying Entry",
    "Underlying Target",
    "Underlying Stop Loss",
    "Risk %",
    "Reward %",
    "Risk Reward",
    "Reason",
)

# V1.1 uses the underlying session range for risk placement. Extremely small
# or wide ranges are constrained to keep the model stable across stocks.
MIN_RISK_PERCENT = 0.50
MAX_RISK_PERCENT = 1.50
TARGET_RISK_REWARD = 2.0

REQUIRED_INDEX_COLUMNS = (
    "Index",
    "Trend",
    "Change",
    "Close",
    "Day High",
    "Day Low",
)

INDEX_STRIKE_INTERVALS = {
    "NIFTY": 50,
    "BANKNIFTY": 100,
}

# Option Engine V2 settings
CHAIN_STRIKES_EACH_SIDE = 1
HISTORICAL_LOOKBACK_DAYS = 14
AVERAGE_VOLUME_DAYS = 5
HISTORICAL_REQUEST_DELAY = 0.35
MIN_ACTIVE_SCORE = 70
MAX_BID_ASK_SPREAD_PERCENT = 8.0
MIN_OPTION_VOLUME = 500
LATE_OPTION_ENTRY_PERCENT = 35.0
# Presentation/lifecycle threshold only. It does not change option scoring.
FRESH_ENTRY_MAX_PREMIUM_MOVE_PERCENT = 10.0
PREMIUM_MIN_RISK_PERCENT = 20.0
PREMIUM_MAX_RISK_PERCENT = 25.0
PREMIUM_TARGET_1_RR = 1.5
PREMIUM_TARGET_2_RR = 2.5
PREMIUM_TARGET_1_MIN_PERCENT = 30.0
PREMIUM_TARGET_1_MAX_PERCENT = 40.0
PREMIUM_TARGET_2_MIN_PERCENT = 50.0
PREMIUM_TARGET_2_MAX_PERCENT = 60.0

# Presentation-only late-entry thresholds. They do not change scanner scoring,
# option ranking, OI logic, risk levels, or the engine's Active decision.
LATE_ENTRY_STOCK_MOVE_PERCENT = 0.75
LATE_ENTRY_INDEX_MOVE_POINTS = {
    "NIFTY": 50,
    "BANKNIFTY": 120,
}
