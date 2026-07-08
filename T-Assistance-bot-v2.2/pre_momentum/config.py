"""Configurable presentation thresholds for the pre-momentum radar."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = PROJECT_ROOT / "output" / "live"
HISTORY_DIR = PROJECT_ROOT / "output" / "history"

TEXT_FILE = LIVE_DIR / "PRE_MOMENTUM.txt"
CSV_FILE = LIVE_DIR / "PRE_MOMENTUM.csv"
STATE_DIR = PROJECT_ROOT / "pre_momentum" / "state"
LOCKED_MOMENTUM_FILE = STATE_DIR / "momentum_signals.csv"

# These are not scanner filters.  They only label how early/extended a setup
# looks in the new trader-facing radar.
READY_PRESSURE_SCORE = 62
FRESH_BREAKOUT_PRESSURE_SCORE = 72
CONTINUATION_PRESSURE_SCORE = 60
CONTINUATION_ENTRY_DISTANCE_PERCENT = 3.0
LATE_DISTANCE_PERCENT = 1.20
RETEST_DISTANCE_PERCENT = 0.55
BIG_CANDLE_VOLUME_RATIO = 1.50
HISTORY_LOOKBACK_RUNS = 5
