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
# Stocks (Top 30)
# -------------------------------------------------

STOCKS = [
    "RELIANCE",
    "HDFCBANK",
    "ICICIBANK",
    "SBIN",
    "AXISBANK",
    "KOTAKBANK",

    "TCS",
    "INFY",
    "HCLTECH",
    "TECHM",
    "WIPRO",

    "LT",
    "BHARTIARTL",

    "BAJFINANCE",
    "LICI",
    "CDSL",

    "HINDUNILVR",
    "ITC",
    "NESTLEIND",

    "SUNPHARMA",
    "DRREDDY",

    "MARUTI",
    "M&M",
    "TATAMOTORS",

    "ULTRACEMCO",
    "ASIANPAINT",

    "ADANIPORTS",
    "POWERGRID",
    "NTPC",

    "TITAN"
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

    # Energy
    "RELIANCE": "ENERGY",
    "NTPC": "POWER",
    "POWERGRID": "POWER",

    # Banking
    "HDFCBANK": "BANKING",
    "ICICIBANK": "BANKING",
    "SBIN": "BANKING",
    "AXISBANK": "BANKING",
    "KOTAKBANK": "BANKING",

    # IT
    "TCS": "IT",
    "INFY": "IT",
    "HCLTECH": "IT",
    "TECHM": "IT",
    "WIPRO": "IT",

    # Financial Services
    "BAJFINANCE": "FINANCIAL SERVICES",
    "LICI": "FINANCIAL SERVICES",
    "CDSL": "CAPITAL MARKETS",

    # FMCG
    "HINDUNILVR": "FMCG",
    "ITC": "FMCG",
    "NESTLEIND": "FMCG",

    # Pharma
    "SUNPHARMA": "PHARMA",
    "DRREDDY": "PHARMA",

    # Auto
    "MARUTI": "AUTO",
    "M&M": "AUTO",
    "TATAMOTORS": "AUTO",

    # Infrastructure
    "LT": "INFRASTRUCTURE",
    "ADANIPORTS": "INFRASTRUCTURE",

    # Cement
    "ULTRACEMCO": "CEMENT",

    # Paints
    "ASIANPAINT": "PAINTS",

    # Telecom
    "BHARTIARTL": "TELECOM",

    # Consumer
    "TITAN": "CONSUMER"
}