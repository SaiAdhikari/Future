"""
==================================================
Trading Assistant V2.2
Configuration
==================================================
"""

import os
try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv():
        """Allow offline tests before optional runtime dependencies are installed."""
        return False

load_dotenv()


# -------------------------------------------------
# Zerodha Credentials
# -------------------------------------------------

API_KEY = os.getenv("KITE_API_KEY")
API_SECRET = os.getenv("KITE_API_SECRET")
ACCESS_TOKEN = os.getenv("KITE_ACCESS_TOKEN")
REDIRECT_URL = os.getenv(
    "KITE_REDIRECT_URL",
    "http://127.0.0.1:8765/callback",
)


# -------------------------------------------------
# Trading Settings
# -------------------------------------------------

EXCHANGE = "NSE"

TIMEFRAME = "5minute"

LOOKBACK_DAYS = 30


# -------------------------------------------------
# Stocks
# -------------------------------------------------

STOCKS = [
    "RELIANCE",
    "HDFCBANK",
    "ICICIBANK",
    "SBIN",
    "TCS",
    "BAJFINANCE",
    "INFY",
    "HCLTECH",
    "TECHM",
    "LT",
    "BHARTIARTL",
    "HINDUNILVR",
    "SUNPHARMA",
    "AXISBANK",
    "KOTAKBANK"
]


# -------------------------------------------------
# Indexes
# -------------------------------------------------

INDEXES = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK"
}


# -------------------------------------------------
# Sector Mapping
# -------------------------------------------------

SECTORS = {
    "RELIANCE": "ENERGY",
    "HDFCBANK": "BANKING",
    "ICICIBANK": "BANKING",
    "SBIN": "BANKING",
    "TCS": "IT",
    "BAJFINANCE": "FINANCIAL SERVICES",
    "INFY": "IT",
    "HCLTECH": "IT",
    "TECHM": "IT",
    "LT": "INFRASTRUCTURE",
    "BHARTIARTL": "TELECOM",
    "HINDUNILVR": "FMCG",
    "SUNPHARMA": "PHARMA",
    "AXISBANK": "BANKING",
    "KOTAKBANK": "BANKING",
}
