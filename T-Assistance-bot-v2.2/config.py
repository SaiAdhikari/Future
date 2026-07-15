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
# Stocks (NIFTY 50-style liquid large-cap universe)
# -------------------------------------------------

STOCKS = [
    "ADANIENT",
    "ADANIPORTS",
    "APOLLOHOSP",
    "ASIANPAINT",
    "AXISBANK",
    "BAJAJ-AUTO",
    "BAJFINANCE",
    "BAJAJFINSV",
    "BEL",
    "BHARTIARTL",
    "CIPLA",
    "COALINDIA",
    "DRREDDY",
    "EICHERMOT",
    "ETERNAL",
    "GRASIM",
    "HCLTECH",
    "HDFCBANK",
    "HDFCLIFE",
    "HINDALCO",
    "HINDUNILVR",
    "ICICIBANK",
    "INDIGO",
    "INFY",
    "ITC",
    "JIOFIN",
    "JSWSTEEL",
    "KOTAKBANK",
    "LT",
    "M&M",
    "MARUTI",
    "MAXHEALTH",
    "NESTLEIND",
    "NTPC",
    "ONGC",
    "POWERGRID",
    "RELIANCE",
    "SBILIFE",
    "SHRIRAMFIN",
    "SBIN",
    "SUNPHARMA",
    "TCS",
    "TATACONSUM",
    "TMPV",
    "TATASTEEL",
    "TECHM",
    "TITAN",
    "TRENT",
    "ULTRACEMCO",
    "WIPRO",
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

    # Oil, Gas & Power
    "RELIANCE": "OIL & GAS",
    "ONGC": "OIL & GAS",
    "COALINDIA": "OIL & GAS",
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
    "BAJAJFINSV": "FINANCIAL SERVICES",
    "HDFCLIFE": "INSURANCE",
    "JIOFIN": "FINANCIAL SERVICES",
    "SBILIFE": "INSURANCE",
    "SHRIRAMFIN": "FINANCIAL SERVICES",

    # FMCG
    "HINDUNILVR": "FMCG",
    "ITC": "FMCG",
    "NESTLEIND": "FMCG",
    "TATACONSUM": "FMCG",

    # Pharma / Healthcare
    "APOLLOHOSP": "HEALTHCARE",
    "CIPLA": "PHARMA",
    "SUNPHARMA": "PHARMA",
    "DRREDDY": "PHARMA",
    "MAXHEALTH": "HEALTHCARE",

    # Auto
    "BAJAJ-AUTO": "AUTO",
    "EICHERMOT": "AUTO",
    "MARUTI": "AUTO",
    "M&M": "AUTO",
    "TMPV": "AUTO",

    # Infrastructure
    "LT": "INFRASTRUCTURE",
    "ADANIPORTS": "INFRASTRUCTURE",

    # Cement / Construction Materials
    "GRASIM": "CEMENT",
    "ULTRACEMCO": "CEMENT",

    # Metals
    "ADANIENT": "METALS",
    "HINDALCO": "METALS",
    "JSWSTEEL": "METALS",
    "TATASTEEL": "METALS",

    # Consumer / Retail
    "ASIANPAINT": "CONSUMER DURABLES",
    "ETERNAL": "CONSUMER SERVICES",
    "TITAN": "CONSUMER DURABLES",
    "TRENT": "RETAIL",

    # Telecom
    "BHARTIARTL": "TELECOM",

    # Capital Goods
    "BEL": "CAPITAL GOODS",

    # Aviation
    "INDIGO": "AVIATION",
}
