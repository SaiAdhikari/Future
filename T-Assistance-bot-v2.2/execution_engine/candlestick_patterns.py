"""Deterministic candlestick pattern checks for option-premium candles.

This is intentionally an execution-quality layer, not a standalone strategy.
The scanner/intelligence engines decide *what* to trade.  These helpers only
answer whether the selected option premium is showing confirmation, rejection,
or neutral price action.
"""

import pandas as pd


def _num(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _candle_parts(candle):
    open_ = _num(candle.get("open"), 0)
    high = _num(candle.get("high"), 0)
    low = _num(candle.get("low"), 0)
    close = _num(candle.get("close"), 0)
    candle_range = max(high - low, 0)
    body = abs(close - open_)
    upper_wick = max(high - max(open_, close), 0)
    lower_wick = max(min(open_, close) - low, 0)
    body_pct = (body / candle_range) if candle_range > 0 else 0
    close_position = ((close - low) / candle_range) if candle_range > 0 else 0.5
    return {
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "range": candle_range,
        "body": body,
        "upper_wick": upper_wick,
        "lower_wick": lower_wick,
        "body_pct": body_pct,
        "close_position": close_position,
        "green": close > open_,
        "red": close < open_,
    }


def _previous_trend(candles):
    if len(candles) < 3:
        return "UNKNOWN"
    closes = [_num(candle.get("close"), 0) for candle in candles[-4:-1]]
    closes = [value for value in closes if value > 0]
    if len(closes) < 2:
        return "UNKNOWN"
    if closes[-1] > closes[0]:
        return "UP"
    if closes[-1] < closes[0]:
        return "DOWN"
    return "SIDEWAYS"


def _higher_closes(parts):
    return all(parts[index]["close"] > parts[index - 1]["close"] for index in range(1, len(parts)))


def _lower_closes(parts):
    return all(parts[index]["close"] < parts[index - 1]["close"] for index in range(1, len(parts)))


def _near(value_a, value_b, tolerance_pct=0.35):
    reference = max(abs(value_a), abs(value_b), 1)
    return abs(value_a - value_b) <= reference * tolerance_pct / 100


def analyse_option_premium_candles(candles):
    """Return pattern context for long option-premium execution.

    Since the system buys both CE and PE options, bullish premium action is
    favourable for both.  Bearish/rejection premium action is unfavourable.
    """
    cleaned = [
        candle for candle in (candles or [])
        if _num(candle.get("open"), 0) > 0
        and _num(candle.get("high"), 0) > 0
        and _num(candle.get("low"), 0) > 0
        and _num(candle.get("close"), 0) > 0
    ]
    if not cleaned:
        return {
            "pattern": "DATA UNAVAILABLE",
            "bias": "UNKNOWN",
            "filter": "CAUTION",
            "confidence": "LOW",
            "note": "Pattern data unavailable; fresh paper entry should wait.",
        }

    latest = _candle_parts(cleaned[-1])
    previous = _candle_parts(cleaned[-2]) if len(cleaned) >= 2 else None
    third_previous = _candle_parts(cleaned[-3]) if len(cleaned) >= 3 else None
    trend = _previous_trend(cleaned)

    if latest["range"] <= 0:
        return {
            "pattern": "FLAT CANDLE",
            "bias": "NEUTRAL",
            "filter": "ALLOW",
            "confidence": "LOW",
            "note": "Latest option candle is flat.",
        }

    hammer = (
        latest["lower_wick"] >= max(latest["body"] * 2, latest["range"] * 0.35)
        and latest["upper_wick"] <= max(latest["body"] * 1.2, latest["range"] * 0.25)
        and latest["close_position"] >= 0.55
    )
    shooting_star = (
        latest["upper_wick"] >= max(latest["body"] * 2, latest["range"] * 0.35)
        and latest["lower_wick"] <= max(latest["body"] * 1.2, latest["range"] * 0.25)
        and latest["close_position"] <= 0.45
    )
    strong_bullish = latest["green"] and latest["body_pct"] >= 0.55 and latest["close_position"] >= 0.70
    strong_bearish = latest["red"] and latest["body_pct"] >= 0.55 and latest["close_position"] <= 0.30
    doji = latest["body_pct"] <= 0.12

    bullish_engulfing = False
    bearish_engulfing = False
    piercing_line = False
    dark_cloud = False
    tweezer_bottom = False
    tweezer_top = False
    if previous:
        previous_mid = (previous["open"] + previous["close"]) / 2
        bullish_engulfing = (
            previous["red"]
            and latest["green"]
            and latest["close"] >= previous["open"]
            and latest["open"] <= previous["close"]
        )
        bearish_engulfing = (
            previous["green"]
            and latest["red"]
            and latest["open"] >= previous["close"]
            and latest["close"] <= previous["open"]
        )
        piercing_line = (
            previous["red"]
            and latest["green"]
            and latest["open"] <= previous["close"]
            and previous_mid < latest["close"] < previous["open"]
        )
        dark_cloud = (
            previous["green"]
            and latest["red"]
            and latest["open"] >= previous["close"]
            and previous_mid > latest["close"] > previous["open"]
        )
        tweezer_bottom = (
            previous["red"]
            and latest["green"]
            and _near(previous["low"], latest["low"], tolerance_pct=0.50)
            and latest["close_position"] >= 0.55
        )
        tweezer_top = (
            previous["green"]
            and latest["red"]
            and _near(previous["high"], latest["high"], tolerance_pct=0.50)
            and latest["close_position"] <= 0.45
        )

    morning_star = False
    evening_star = False
    three_white_soldiers = False
    three_black_crows = False
    if third_previous and previous:
        first_mid = (third_previous["open"] + third_previous["close"]) / 2
        small_middle = previous["body_pct"] <= 0.35
        morning_star = (
            third_previous["red"]
            and third_previous["body_pct"] >= 0.45
            and small_middle
            and latest["green"]
            and latest["close"] > first_mid
        )
        evening_star = (
            third_previous["green"]
            and third_previous["body_pct"] >= 0.45
            and small_middle
            and latest["red"]
            and latest["close"] < first_mid
        )
        recent_three = [third_previous, previous, latest]
        three_white_soldiers = (
            all(part["green"] and part["body_pct"] >= 0.40 for part in recent_three)
            and _higher_closes(recent_three)
            and latest["close_position"] >= 0.65
        )
        three_black_crows = (
            all(part["red"] and part["body_pct"] >= 0.40 for part in recent_three)
            and _lower_closes(recent_three)
            and latest["close_position"] <= 0.35
        )

    if morning_star:
        return {
            "pattern": "MORNING STAR",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "HIGH",
            "note": "Three-candle premium reversal; buyers regained control after a pullback.",
        }
    if evening_star:
        return {
            "pattern": "EVENING STAR",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "HIGH",
            "note": "Three-candle premium rejection; avoid fresh option buy.",
        }
    if three_white_soldiers:
        return {
            "pattern": "THREE WHITE SOLDIERS",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "MEDIUM",
            "note": "Three consecutive bullish premium candles confirm active momentum.",
        }
    if three_black_crows:
        return {
            "pattern": "THREE BLACK CROWS",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "HIGH",
            "note": "Three consecutive bearish premium candles show option buyers losing control.",
        }
    if bullish_engulfing:
        return {
            "pattern": "BULLISH ENGULFING",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "HIGH",
            "note": "Option premium engulfed the previous red candle; momentum buyers are active.",
        }
    if piercing_line:
        return {
            "pattern": "PIERCING LINE",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "MEDIUM",
            "note": "Option premium recovered more than half of the previous red candle.",
        }
    if tweezer_bottom:
        return {
            "pattern": "TWEEZER BOTTOM",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "MEDIUM",
            "note": "Option premium held the same low twice and bounced; entry quality improves.",
        }
    if hammer and trend in {"DOWN", "SIDEWAYS", "UNKNOWN"}:
        return {
            "pattern": "HAMMER",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "MEDIUM",
            "note": "Option premium rejected lower levels; entry confirmation improves.",
        }
    if strong_bullish:
        return {
            "pattern": "STRONG BULLISH CANDLE",
            "bias": "BULLISH",
            "filter": "CONFIRM",
            "confidence": "MEDIUM",
            "note": "Option premium closed near candle high; quick momentum is active.",
        }
    if bearish_engulfing:
        return {
            "pattern": "BEARISH ENGULFING",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "HIGH",
            "note": "Option premium bearish engulfing; avoid fresh option buy.",
        }
    if dark_cloud:
        return {
            "pattern": "DARK CLOUD COVER",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "MEDIUM",
            "note": "Option premium failed after opening strong; fresh entry is risky.",
        }
    if tweezer_top:
        return {
            "pattern": "TWEEZER TOP",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "MEDIUM",
            "note": "Option premium rejected the same high twice; avoid chasing.",
        }
    if shooting_star:
        return {
            "pattern": "SHOOTING STAR",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "MEDIUM",
            "note": "Option premium rejected higher levels; fresh entry can be chasing.",
        }
    if strong_bearish:
        return {
            "pattern": "STRONG BEARISH CANDLE",
            "bias": "BEARISH",
            "filter": "BLOCK",
            "confidence": "MEDIUM",
            "note": "Option premium closed near candle low; buyers are losing control.",
        }
    if doji:
        return {
            "pattern": "DOJI",
            "bias": "NEUTRAL",
            "filter": "CAUTION",
            "confidence": "LOW",
            "note": "Option premium is indecisive; allow only if main signal is strong.",
        }

    return {
        "pattern": "NO CLEAR PATTERN",
        "bias": "NEUTRAL",
        "filter": "CAUTION",
        "confidence": "LOW",
        "note": "No clear option-premium confirmation; wait for a better candle.",
    }
