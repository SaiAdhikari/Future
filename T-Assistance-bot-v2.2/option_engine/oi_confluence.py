"""OI-ratio, writing confirmation, and premium breakout confluence."""

from dataclasses import dataclass
from typing import Optional

from option_engine.oi_analysis import classify_oi


@dataclass(frozen=True)
class ConfluenceResult:
    call_oi: int
    put_oi: int
    oi_ratio: Optional[float]
    ratio_signal: str
    put_writing: bool
    call_writing: bool
    premium_support: Optional[float]
    premium_resistance: Optional[float]
    premium_breakout: bool
    spot_confirmation: bool
    classification: str
    score_adjustment: float


def _weighted_premium_change(snapshots, option_type):
    items = [item for item in snapshots if item.contract.option_type == option_type]
    weight = sum(max(item.oi, 1) for item in items)
    if not items or weight <= 0:
        return 0.0
    return sum(item.premium_change_percent * max(item.oi, 1) for item in items) / weight


def _ratio_signal(ratio):
    if ratio is None:
        return "UNAVAILABLE"
    if ratio >= 2.0:
        return "STRONG BULLISH RATIO"
    if ratio >= 1.5:
        return "BULLISH LEAN"
    if ratio <= 0.50:
        return "STRONG BEARISH RATIO"
    if ratio <= 0.67:
        return "BEARISH LEAN"
    return "NEUTRAL / SIDEWAYS"


def premium_support_resistance(candles, ltp, lookback=20):
    if not candles:
        return None, None, False

    dated = [candle for candle in candles if candle.get("date")]
    if not dated:
        return None, None, False

    latest_date = max(candle["date"].date() for candle in dated)
    session = [candle for candle in dated if candle["date"].date() == latest_date]
    reference = session[:-1][-lookback:] if len(session) > 1 else session[-lookback:]
    if not reference:
        return None, None, False

    support = min(float(candle.get("low", 0) or 0) for candle in reference)
    resistance = max(float(candle.get("high", 0) or 0) for candle in reference)
    breakout = resistance > 0 and float(ltp) >= resistance * 1.001
    return round(support, 2), round(resistance, 2), breakout


def analyze_confluence(scanner_row, snapshots, selected, candles):
    call_items = [item for item in snapshots if item.contract.option_type == "CE"]
    put_items = [item for item in snapshots if item.contract.option_type == "PE"]
    call_oi = sum(item.oi for item in call_items)
    put_oi = sum(item.oi for item in put_items)
    ratio = (put_oi / call_oi) if call_oi > 0 else None
    ratio_signal = _ratio_signal(ratio)

    put_oi_change = sum(item.oi_change for item in put_items)
    call_oi_change = sum(item.oi_change for item in call_items)
    put_writing = put_oi_change > 0 and _weighted_premium_change(snapshots, "PE") < -0.5
    call_writing = call_oi_change > 0 and _weighted_premium_change(snapshots, "CE") < -0.5

    support, resistance, premium_breakout = premium_support_resistance(
        candles,
        selected.ltp,
    )
    action = str(scanner_row["Action"]).upper()
    spot = float(scanner_row["Close"])
    day_high = float(scanner_row.get("Day High", spot) or spot)
    day_low = float(scanner_row.get("Day Low", spot) or spot)
    setup = str(scanner_row.get("Setup", "")).upper()

    if action == "BUY":
        spot_confirmation = (
            "BREAKOUT" in setup
            or (day_high > 0 and spot >= day_high * 0.998)
        )
        directional_oi = classify_oi(
            selected.premium_change_percent,
            selected.oi_change,
        ) in ("LONG BUILD-UP", "SHORT COVERING")
        strong = bool(
            ratio is not None
            and ratio >= 2
            and put_writing
            and premium_breakout
            and spot_confirmation
            and directional_oi
        )
        contradictory = ratio is not None and ratio <= 0.67 and call_writing
    else:
        spot_confirmation = (
            "BREAKDOWN" in setup
            or (day_low > 0 and spot <= day_low * 1.002)
        )
        directional_oi = classify_oi(
            selected.premium_change_percent,
            selected.oi_change,
        ) in ("LONG BUILD-UP", "SHORT COVERING")
        strong = bool(
            ratio is not None
            and ratio <= 0.5
            and call_writing
            and premium_breakout
            and spot_confirmation
            and directional_oi
        )
        contradictory = ratio is not None and ratio >= 1.5 and put_writing

    if strong:
        classification = "CONFIRMED DIRECTIONAL BREAKOUT"
        adjustment = 15
    elif contradictory:
        classification = "OI CONTRADICTS STOCK SIGNAL"
        adjustment = -15
    elif ratio_signal == "NEUTRAL / SIDEWAYS":
        classification = "SIDEWAYS OI STRUCTURE"
        adjustment = -7
    elif premium_breakout and spot_confirmation:
        classification = "BREAKOUT - OI NOT FULLY CONFIRMED"
        adjustment = 5
    else:
        classification = "DIRECTIONAL LEAN - WAIT FOR BREAKOUT"
        adjustment = 0

    return ConfluenceResult(
        call_oi=call_oi,
        put_oi=put_oi,
        oi_ratio=ratio,
        ratio_signal=ratio_signal,
        put_writing=put_writing,
        call_writing=call_writing,
        premium_support=support,
        premium_resistance=resistance,
        premium_breakout=premium_breakout,
        spot_confirmation=spot_confirmation,
        classification=classification,
        score_adjustment=adjustment,
    )
