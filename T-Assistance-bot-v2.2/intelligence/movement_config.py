"""Versioned, deterministic configuration for index movement analysis."""

# NSE Indices factsheets dated April 30, 2026. Only published top-constituent
# weights are used; unknown weights are never guessed.
NIFTY_WEIGHTS = {
    "HDFCBANK": 10.73,
    "RELIANCE": 8.78,
    "ICICIBANK": 8.21,
    "BHARTIARTL": 5.26,
    "LT": 4.28,
    "SBIN": 4.03,
    "INFY": 3.76,
    "AXISBANK": 3.31,
    "ITC": 2.76,
    "KOTAKBANK": 2.56,
}

BANKNIFTY_WEIGHTS = {
    "HDFCBANK": 18.37,
    "ICICIBANK": 13.55,
    "AXISBANK": 10.02,
    "SBIN": 9.93,
    "KOTAKBANK": 9.67,
    "FEDERALBNK": 6.27,
    "INDUSINDBK": 5.35,
    "AUBANK": 4.97,
    "BANKBARODA": 4.34,
    "IDFCFIRSTB": 4.12,
}

INDEX_CONFIG = {
    "NIFTY": {
        "spot_symbol": "NIFTY 50",
        "weights": NIFTY_WEIGHTS,
        "direction_threshold": 30,
        "actual_move_threshold_percent": 0.08,
    },
    "BANKNIFTY": {
        "spot_symbol": "NIFTY BANK",
        "weights": BANKNIFTY_WEIGHTS,
        "direction_threshold": 30,
        "actual_move_threshold_percent": 0.12,
    },
}

MIN_WEIGHT_COVERAGE_RATIO = 0.75
CONFIRMATION_MAX_GAP_MINUTES = 15
FORECAST_HORIZONS_MINUTES = (20, 30)
FORECAST_MIN_TIME = "09:30"
FORECAST_MAX_TIME = "15:00"

