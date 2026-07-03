"""Choose one execution trigger without changing the scanner signal."""

from dataclasses import dataclass
import math

import pandas as pd

from entry_optimizer.entry_config import (
    BUY_NOW_DISTANCE_PERCENT,
    EMA8_EXTENDED_DISTANCE_PERCENT,
    LATE_ENTRY_DISTANCE_PERCENT,
    LEVEL_CLUSTER_TOLERANCE_PERCENT,
    MIN_ESTIMATED_RISK_PERCENT,
    QUALITY_DISTANCE_THRESHOLDS,
    STOP_BUFFER_CANDLE_RANGE_MULTIPLIER,
    STRONG_LEVEL_EXTRA_DISTANCE_PERCENT,
    TARGET_SESSION_RANGE_MULTIPLIER,
    ZONE_CANDLE_RANGE_MULTIPLIER,
    ZONE_MAX_TOLERANCE_PERCENT,
    ZONE_MIN_TOLERANCE_PERCENT,
)


ENTRY_FIELDS = (
    "entry_style",
    "ideal_entry_zone",
    "current_price",
    "entry_distance_pct",
    "entry_quality",
    "rr_now",
    "rr_after_pullback",
    "entry_status",
    "entry_trigger",
    "entry_reference",
    "entry_reason",
    "ideal_entry_low",
    "ideal_entry_high",
    "ema8",
)


@dataclass(frozen=True)
class EntryCandidate:
    price: float
    source: str
    strength: int
    distance_pct: float


SOURCE_STRENGTH = {
    "EMA8": 3,
    "VWAP": 3,
    "CURRENT DAY LOW": 2,
    "CURRENT DAY HIGH": 2,
    "PREVIOUS DAY LOW": 3,
    "PREVIOUS DAY HIGH": 3,
    "PREVIOUS 1H LOW": 2,
    "PREVIOUS 1H HIGH": 2,
}


def _number(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _direction(stock):
    action = str(stock.get("action", "")).upper()
    if action in ("BUY", "SELL"):
        return action
    if action == "AVOID":
        return ""
    trend = str(stock.get("trend", "")).upper()
    if "BULLISH" in trend:
        return "BUY"
    if "BEARISH" in trend:
        return "SELL"
    return ""


def _price_text(value):
    number = _number(value)
    if number is None:
        return "-"
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _quality(distance):
    for threshold, stars in QUALITY_DISTANCE_THRESHOLDS:
        if distance <= threshold:
            return stars
    return "★☆☆☆☆"


def _directional_level(price, current, direction):
    if price is None or price <= 0:
        return False
    return price <= current if direction == "BUY" else price >= current


def _session_frame(candles):
    if candles is None or candles.empty:
        return pd.DataFrame()
    latest_date = candles.index[-1].date()
    return candles[candles.index.date == latest_date]


def _previous_day_frame(candles):
    dates = sorted(set(candles.index.date))
    if len(dates) < 2:
        return pd.DataFrame()
    return candles[candles.index.date == dates[-2]]


def _previous_hour(candles):
    hourly = candles[["Open", "High", "Low", "Close"]].resample("1h").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    ).dropna()
    return None if len(hourly) < 2 else hourly.iloc[-2]


def _vwap(session):
    volume = pd.to_numeric(session["Volume"], errors="coerce").fillna(0)
    total_volume = float(volume.sum())
    if total_volume <= 0:
        return None
    typical = (
        pd.to_numeric(session["High"], errors="coerce")
        + pd.to_numeric(session["Low"], errors="coerce")
        + pd.to_numeric(session["Close"], errors="coerce")
    ) / 3
    return float((typical * volume).sum() / total_volume)


def _raw_levels(candles, direction, current):
    closes = pd.to_numeric(candles["Close"], errors="coerce")
    ema8 = _number(closes.ewm(span=8, adjust=False).mean().iloc[-1])
    session = _session_frame(candles)
    previous_day = _previous_day_frame(candles)
    previous_hour = _previous_hour(candles)
    session_vwap = _vwap(session) if not session.empty else None
    levels = []

    def add(price, source):
        price = _number(price)
        if _directional_level(price, current, direction):
            levels.append((price, source, SOURCE_STRENGTH[source]))

    if _directional_level(ema8, current, direction):
        add(ema8, "EMA8")
    if _directional_level(session_vwap, current, direction):
        add(session_vwap, "VWAP")
    if not session.empty:
        add(session["Low"].min() if direction == "BUY" else session["High"].max(),
            "CURRENT DAY LOW" if direction == "BUY" else "CURRENT DAY HIGH")
    if not previous_day.empty:
        add(previous_day["Low"].min(), "PREVIOUS DAY LOW")
        add(previous_day["High"].max(), "PREVIOUS DAY HIGH")
    if previous_hour is not None:
        add(previous_hour["Low"], "PREVIOUS 1H LOW")
        add(previous_hour["High"], "PREVIOUS 1H HIGH")

    return levels, ema8, session


def _candidates(levels, current):
    candidates = []
    for index, (price, source, base_strength) in enumerate(levels):
        confluence = sum(
            1 for other_index, (other_price, _, _) in enumerate(levels)
            if other_index != index
            and abs(other_price - price) / price * 100 <= LEVEL_CLUSTER_TOLERANCE_PERCENT
        )
        distance = abs(current - price) / current * 100
        candidates.append(
            EntryCandidate(
                price=price,
                source=source,
                strength=min(base_strength + confluence, 5),
                distance_pct=distance,
            )
        )
    return candidates


def _select_candidate(candidates):
    nearest = min(candidate.distance_pct for candidate in candidates)
    comparable = [
        candidate for candidate in candidates
        if candidate.distance_pct <= nearest + STRONG_LEVEL_EXTRA_DISTANCE_PERCENT
    ]
    return max(comparable, key=lambda item: (item.strength, -item.distance_pct))


def _recent_range(candles):
    ranges = (
        pd.to_numeric(candles["High"], errors="coerce")
        - pd.to_numeric(candles["Low"], errors="coerce")
    ).dropna().tail(12)
    value = _number(ranges.median()) if not ranges.empty else None
    return value if value is not None and value > 0 else 0.0


def _zone(level, candles):
    candle_range = _recent_range(candles)
    half_width = max(
        level * ZONE_MIN_TOLERANCE_PERCENT / 100,
        candle_range * ZONE_CANDLE_RANGE_MULTIPLIER,
    )
    half_width = min(half_width, level * ZONE_MAX_TOLERANCE_PERCENT / 100)
    return max(level - half_width, 0.05), level + half_width, half_width


def _distance_to_zone(current, low, high):
    if low <= current <= high:
        return 0.0
    nearest = low if current < low else high
    return abs(current - nearest) / current * 100


def _reference_target(stock, session, current, direction):
    target_keys = (
        "target", "target_1", "underlying_target", "Underlying Target",
    )
    for key in target_keys:
        target = _number(stock.get(key))
        if target is not None and (
            (direction == "BUY" and target > current)
            or (direction == "SELL" and target < current)
        ):
            return target

    day_high = _number(stock.get("day_high"))
    day_low = _number(stock.get("day_low"))
    if (day_high is None or day_low is None) and not session.empty:
        day_high = _number(session["High"].max())
        day_low = _number(session["Low"].min())
    session_range = max((day_high or current) - (day_low or current), current * 0.005)
    if direction == "BUY":
        return max(day_high or current, current) + session_range * TARGET_SESSION_RANGE_MULTIPLIER
    return min(day_low or current, current) - session_range * TARGET_SESSION_RANGE_MULTIPLIER


def _rr(entry, stop, target, direction):
    risk = entry - stop if direction == "BUY" else stop - entry
    reward = target - entry if direction == "BUY" else entry - target
    if risk <= 0 or reward <= 0:
        return "-"
    return f"1:{reward / risk:.1f}"


def _style(selected, direction, distance):
    if distance > LATE_ENTRY_DISTANCE_PERCENT:
        return "LATE ENTRY", "LATE ENTRY"
    if (
        distance <= BUY_NOW_DISTANCE_PERCENT
        or (selected.source == "EMA8" and distance <= EMA8_EXTENDED_DISTANCE_PERCENT)
    ):
        return "BUY NOW", "BUY NOW"
    if selected.source == "EMA8":
        return (
            ("WAIT FOR EMA8 PULLBACK", "WAIT FOR PULLBACK")
            if direction == "BUY"
            else ("WAIT FOR EMA8 RETEST", "WAIT FOR RETEST")
        )
    if selected.source == "VWAP":
        return "WAIT FOR VWAP RETEST", "WAIT FOR RETEST"
    if direction == "BUY":
        return "WAIT FOR SUPPORT", "WAIT FOR PULLBACK"
    return "WAIT FOR RESISTANCE RETEST", "WAIT FOR RETEST"


def _avoid(stock, reason):
    current = _number(stock.get("close"), 0.0)
    return {
        "entry_style": "AVOID",
        "ideal_entry_zone": "-",
        "current_price": current,
        "entry_distance_pct": 0.0,
        "entry_quality": "★☆☆☆☆",
        "rr_now": "-",
        "rr_after_pullback": "-",
        "entry_status": "AVOID",
        "entry_trigger": "NONE",
        "entry_reference": "-",
        "entry_reason": reason,
        "ideal_entry_low": None,
        "ideal_entry_high": None,
        "ema8": None,
    }


def optimize_entry(stock, candles):
    """Return the unchanged scanner record plus an additive entry recommendation."""

    optimized = dict(stock)
    direction = _direction(stock)
    current = _number(stock.get("close"))
    if not direction or current is None or current <= 0:
        optimized.update(_avoid(stock, "No directional scanner signal; scanner decision unchanged"))
        return optimized

    try:
        required = {"Open", "High", "Low", "Close", "Volume"}
        if candles is None or candles.empty or not required.issubset(candles.columns):
            raise ValueError("candle data unavailable")
        levels, ema8, session = _raw_levels(candles, direction, current)
        candidates = _candidates(levels, current)
        if not candidates:
            raise ValueError("no valid directional level")
        selected = _select_candidate(candidates)
        zone_low, zone_high, half_width = _zone(selected.price, candles)
        zone_distance = _distance_to_zone(current, zone_low, zone_high)
        style, status = _style(selected, direction, selected.distance_pct)
        target = _reference_target(stock, session, current, direction)
        stop_buffer = max(
            half_width,
            _recent_range(candles) * STOP_BUFFER_CANDLE_RANGE_MULTIPLIER,
        )
        stop = zone_low - stop_buffer if direction == "BUY" else zone_high + stop_buffer
        pullback_entry = (zone_low + zone_high) / 2
        minimum_risk = pullback_entry * MIN_ESTIMATED_RISK_PERCENT / 100
        if direction == "BUY":
            stop = min(stop, pullback_entry - minimum_risk)
        else:
            stop = max(stop, pullback_entry + minimum_risk)
        rr_now = _rr(current, stop, target, direction)
        rr_pullback = _rr(pullback_entry, stop, target, direction)
        wait_word = "pullback" if direction == "BUY" else "retest"
        if style == "BUY NOW":
            reason = (
                f"Current price is within {selected.distance_pct:.2f}% of "
                f"{selected.source}; immediate entry zone is acceptable"
            )
        elif style == "LATE ENTRY":
            reason = (
                f"Move is {selected.distance_pct:.2f}% from {selected.source}; "
                f"wait for a {wait_word} instead of chasing"
            )
        else:
            reason = (
                f"{selected.source} is the nearest strong single trigger "
                f"({selected.distance_pct:.2f}% away, strength {selected.strength}/5)"
            )
        optimized.update(
            {
                "entry_style": style,
                "ideal_entry_zone": f"{_price_text(zone_low)}–{_price_text(zone_high)}",
                "current_price": round(current, 2),
                "entry_distance_pct": round(zone_distance, 2),
                "entry_quality": _quality(zone_distance),
                "rr_now": rr_now,
                "rr_after_pullback": rr_pullback,
                "entry_status": status,
                "entry_trigger": selected.source,
                "entry_reference": _price_text(selected.price),
                "entry_reason": reason,
                "ideal_entry_low": round(zone_low, 2),
                "ideal_entry_high": round(zone_high, 2),
                "ema8": round(ema8, 2) if ema8 is not None else None,
            }
        )
    except Exception as error:
        fallback = _avoid(
            stock,
            f"Entry recommendation unavailable ({error}); scanner signal unchanged",
        )
        fallback.update(
            {
                "entry_style": "WAIT FOR SUPPORT" if direction == "BUY" else "WAIT FOR RESISTANCE RETEST",
                "entry_status": "WAIT",
                "entry_quality": "★★☆☆☆",
            }
        )
        optimized.update(fallback)
    return optimized
