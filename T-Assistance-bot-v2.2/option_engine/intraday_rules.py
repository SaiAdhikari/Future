"""Intraday-specific planning and momentum rules for the option layer."""

import math


INDEX_RISK_RULES = {
    "NIFTY": {
        "min_risk": 30,
        "max_risk": 50,
        "min_target_1": 45,
        "max_target_1": 75,
        "min_target_2": 75,
        "max_target_2": 110,
    },
    "BANKNIFTY": {
        "min_risk": 80,
        "max_risk": 120,
        "min_target_1": 120,
        "max_target_1": 180,
        "min_target_2": 200,
        "max_target_2": 300,
    },
}

STOCK_MIN_RISK_PERCENT = 0.50
STOCK_MAX_RISK_PERCENT = 1.25
STOCK_REWARD_RATIO = 1.8
STOCK_TARGET_2_RATIO = 2.5


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _clamp(value, minimum, maximum):
    return min(max(value, minimum), maximum)


def _base_risk(action, close, day_high, day_low):
    if action == "BUY":
        return close - day_low
    return day_high - close


def build_intraday_underlying_plan(
    asset_type,
    symbol,
    action,
    close,
    day_high,
    day_low,
):
    """Create practical intraday underlying levels.

    Index levels are capped in points because day-high/day-low based risk can
    become too wide for intraday option buying. Stock levels remain percentage
    based, but with a tighter cap than the old generic formula.
    """

    asset_type = str(asset_type).strip().upper()
    symbol = str(symbol).strip().upper()
    action = str(action).strip().upper()
    close = _number(close)
    day_high = _number(day_high)
    day_low = _number(day_low)

    if close <= 0 or day_high <= 0 or day_low <= 0:
        raise ValueError("Close, day high and day low must be positive numbers")
    if day_low > day_high:
        raise ValueError("Day low cannot be greater than day high")
    if action not in ("BUY", "SELL"):
        raise ValueError("Risk levels require BUY or SELL action")

    structural_risk = _base_risk(action, close, day_high, day_low)
    if structural_risk <= 0:
        structural_risk = close * 0.005

    if asset_type == "INDEX" and symbol in INDEX_RISK_RULES:
        rule = INDEX_RISK_RULES[symbol]
        risk = _clamp(
            structural_risk,
            rule["min_risk"],
            rule["max_risk"],
        )
        target_1_distance = _clamp(
            risk * 1.5,
            rule["min_target_1"],
            rule["max_target_1"],
        )
        target_2_distance = _clamp(
            risk * 2.5,
            rule["min_target_2"],
            rule["max_target_2"],
        )
        note = (
            f"{symbol} intraday calibration: SL {rule['min_risk']}-"
            f"{rule['max_risk']} points; T1 {rule['min_target_1']}-"
            f"{rule['max_target_1']}; T2 {rule['min_target_2']}-"
            f"{rule['max_target_2']}"
        )
    else:
        minimum_risk = close * (STOCK_MIN_RISK_PERCENT / 100)
        maximum_risk = close * (STOCK_MAX_RISK_PERCENT / 100)
        risk = _clamp(structural_risk, minimum_risk, maximum_risk)
        target_1_distance = risk * STOCK_REWARD_RATIO
        target_2_distance = risk * STOCK_TARGET_2_RATIO
        note = "Stock intraday risk uses a capped session range"

    if action == "BUY":
        stop_loss = close - risk
        target_1 = close + target_1_distance
        target_2 = close + target_2_distance
    else:
        stop_loss = close + risk
        target_1 = close - target_1_distance
        target_2 = close - target_2_distance

    return {
        "entry": round(close, 2),
        "target": round(target_1, 2),
        "target_1": round(target_1, 2),
        "target_2": round(target_2, 2),
        "stop_loss": round(stop_loss, 2),
        "risk_percent": round((risk / close) * 100, 2),
        "reward_percent": round((target_1_distance / close) * 100, 2),
        "risk_reward": (
            f"1:{target_1_distance / risk:g} / "
            f"1:{target_2_distance / risk:g}"
        ),
        "note": note,
    }


def detect_stock_momentum(row):
    """Return an early momentum action for aligned PREPARE/OBSERVE rows.

    Scanner output does not contain the session open or previous close, so
    strong price momentum is measured conservatively using session range and
    where the latest close sits inside that range.
    """

    original_action = str(row.get("Action", "")).strip().upper()
    if original_action in ("BUY", "SELL", "AVOID"):
        return "", ""

    trend = str(row.get("Trend", "")).strip().upper()
    score = _number(row.get("Opportunity Score"))
    relative_strength = _number(row.get("Relative Strength"))
    volume_ratio = _number(row.get("Volume Ratio"))
    close = _number(row.get("Close"))
    day_high = _number(row.get("Day High"))
    day_low = _number(row.get("Day Low"))

    bullish = trend in ("BULLISH", "STRONG BULLISH")
    bearish = trend in ("BEARISH", "STRONG BEARISH")
    session_range = max(day_high - day_low, 0)
    session_range_percent = (
        (session_range / close) * 100 if close > 0 and session_range > 0 else 0
    )
    close_location = (
        (close - day_low) / session_range if session_range > 0 else 0.5
    )

    bullish_rs = relative_strength > 0
    bearish_rs = relative_strength < 0
    strong_bullish_price = session_range_percent >= 1.0 and close_location >= 0.70
    strong_bearish_price = session_range_percent >= 1.0 and close_location <= 0.30
    preferred_volume = volume_ratio >= 1.0

    if (
        bullish
        and bullish_rs
        and (
            (score >= 60 and preferred_volume)
            or strong_bullish_price
        )
    ):
        return "BUY", (
            f"MOMENTUM BUY: score {score:g}, RS {relative_strength:+.2f}, "
            f"volume {volume_ratio:.2f}x, close at {close_location:.0%} of "
            f"session range ({session_range_percent:.2f}%)"
        )

    if (
        bearish
        and bearish_rs
        and (
            (score >= 60 and preferred_volume)
            or strong_bearish_price
        )
    ):
        return "SELL", (
            f"MOMENTUM SELL: score {score:g}, RS {relative_strength:+.2f}, "
            f"volume {volume_ratio:.2f}x, close at {close_location:.0%} of "
            f"session range ({session_range_percent:.2f}%)"
        )

    return "", ""
