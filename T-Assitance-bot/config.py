# ==================================================
# STOCK UNIVERSE
# ==================================================

STOCKS = [
    "RELIANCE.NS",
    "INFY.NS",
    "SBIN.NS",
    "BEL.NS",
    "HDFCBANK.NS",
    "ICICIBANK.NS",
    "LT.NS",
    "TCS.NS",
    "ITC.NS",
    "BHARTIARTL.NS"
]

# ==================================================
# INDEXES
# ==================================================

INDEXES = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN"
}

# ==================================================
# OUTPUT FILES
# ==================================================

OUTPUT_TEXT_FILE = "output/scanner_output.txt"
OUTPUT_CSV_FILE = "output/scanner_output.csv"

# ==================================================
# SECTORS
# ==================================================

SECTOR_MAP = {

    "HDFCBANK.NS": "BANKING",
    "ICICIBANK.NS": "BANKING",
    "SBIN.NS": "BANKING",

    "INFY.NS": "IT",
    "TCS.NS": "IT",

    "RELIANCE.NS": "ENERGY",

    "ITC.NS": "FMCG",

    "BHARTIARTL.NS": "TELECOM",

    "LT.NS": "INFRA",

    "BEL.NS": "DEFENCE"
}