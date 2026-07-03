"""End-to-end stock scanner orchestration."""

import logging

from config import SECTORS, STOCKS
from indicators.indicators import add_indicators
from scanner.action import calculate_action
from scanner.confidence import calculate_confidence
from scanner.grade import calculate_grade
from scanner.opportunity import calculate_opportunity
from scanner.ranking import calculate_rank
from scanner.reason import calculate_reason
from scanner.signal_normalizer import normalize_results
from scanner.status import calculate_status
from scanner.trend import calculate_trend
from scoring.scoring import calculate_strength
from entry_optimizer import optimize_entry


logger = logging.getLogger(__name__)


def calculate_setup(trend, distance_high, distance_low):
    """Classify proximity to an intraday breakout or breakdown."""

    if trend in ("BULLISH", "STRONG BULLISH") and distance_high <= 1:
        return "BREAKOUT CANDIDATE"
    if trend in ("BEARISH", "STRONG BEARISH") and distance_low <= 1:
        return "BREAKDOWN CANDIDATE"
    return "NO SETUP"


def analyze_stock(symbol, nifty_change, historical_data_fn=None):
    """Download one stock once and run every calculation on that DataFrame."""

    if historical_data_fn is None:
        from data.market_data import get_historical_data
        historical_data_fn = get_historical_data

    df = historical_data_fn(symbol)
    df = add_indicators(df)
    if len(df) < 20:
        raise ValueError(f"Not enough candle data for {symbol}: {len(df)} rows")

    latest = df.iloc[-1]
    trading_date = df.index[-1].date()
    today_df = df[df.index.date == trading_date]
    day_open = float(today_df.iloc[0]["Open"])
    day_high = float(today_df["High"].max())
    day_low = float(today_df["Low"].min())
    close = float(latest["Close"])

    day_change = ((close - day_open) / day_open) * 100
    relative_strength = day_change - float(nifty_change)
    distance_high = ((day_high - close) / day_high) * 100
    distance_low = ((close - day_low) / day_low) * 100
    distance_breakout_points = max(day_high - close, 0)
    distance_breakdown_points = max(close - day_low, 0)
    volume_ratio = float(latest["VOL_RATIO"])
    strength = calculate_strength(df)

    rank_score = calculate_rank(
        strength,
        relative_strength,
        volume_ratio,
        distance_high,
        distance_low,
    )
    trend = calculate_trend(rank_score)
    setup_type = calculate_setup(trend, distance_high, distance_low)

    stock = {
        "symbol": symbol,
        "sector": SECTORS.get(symbol, "OTHER"),
        "close": round(close, 2),
        "ema20": round(float(latest["EMA20"]), 2),
        "ema50": round(float(latest["EMA50"]), 2),
        "vwap": round(float(latest["VWAP"]), 2),
        "volume_ratio": round(volume_ratio, 2),
        "day_change": round(day_change, 2),
        "relative_strength": round(relative_strength, 2),
        "day_high": round(day_high, 2),
        "day_low": round(day_low, 2),
        "breakout_level": round(day_high, 2),
        "breakdown_level": round(day_low, 2),
        "distance_breakout_points": round(distance_breakout_points, 2),
        "distance_breakdown_points": round(distance_breakdown_points, 2),
        "distance_high": round(distance_high, 2),
        "distance_low": round(distance_low, 2),
        "strength": strength,
        "rank_score": round(rank_score, 2),
        "trend": trend,
        "setup_type": setup_type,
    }

    stock["status"] = calculate_status(stock)
    stock["action"] = calculate_action(stock)
    stock["reason"] = calculate_reason(stock)
    stock["opportunity_score"] = calculate_opportunity(stock)
    stock["grade"] = calculate_grade(stock["opportunity_score"])
    stock["confidence"] = calculate_confidence(stock["opportunity_score"])
    # Additive execution guidance only; scanner classifications above are final.
    return optimize_entry(stock, df)


def run_scanner(stocks=None, nifty_change=0.0, historical_data_fn=None):
    """Scan configured stocks and return best opportunities first."""

    symbols = STOCKS if stocks is None else stocks
    results = []
    for symbol in symbols:
        try:
            results.append(analyze_stock(symbol, nifty_change, historical_data_fn))
        except Exception:
            logger.exception("Scanner failed for %s", symbol)
    results.sort(key=lambda stock: stock["opportunity_score"], reverse=True)
    return normalize_results(results)
