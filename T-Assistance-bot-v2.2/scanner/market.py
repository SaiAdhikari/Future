"""
==================================================
Trading Assistant V2.2
Market Summary
==================================================
"""

from data.market_data import get_historical_data
import logging


logger = logging.getLogger(__name__)


INDEXES = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK"
}


def calculate_index_trend(change):

    if change >= 1.5:
        return "STRONG BULLISH"

    elif change >= 0.30:
        return "BULLISH"

    elif change > -0.30:
        return "SIDEWAYS"

    elif change > -1.5:
        return "BEARISH"

    return "STRONG BEARISH"


def get_market_summary():

    results = {}

    for name, symbol in INDEXES.items():

        try:

            df = get_historical_data(symbol)

            df = df.dropna()

            if df.empty:
                continue

            latest = df.iloc[-1]

            today = df.index[-1].date()

            today_df = df[
                df.index.date == today
            ]

            if today_df.empty:
                continue

            today_open = today_df.iloc[0]["Open"]

            change = (
                (latest["Close"] - today_open)
                / today_open
            ) * 100

            results[name] = {

                "name": name,

                "change": round(
                    float(change),
                    2
                ),

                "trend": calculate_index_trend(
                    change
                ),

                "close": round(float(latest["Close"]), 2),

                "day_high": round(float(today_df["High"].max()), 2),

                "day_low": round(float(today_df["Low"].min()), 2),

            }

        except Exception:
            logger.exception("Market summary failed for %s", name)

    return results

def get_nifty_change(market=None):

    if market is None:
        market = get_market_summary()

    return market.get("NIFTY", {}).get("change", 0.0)
