"""Premium-zone breakout, retest, capacity, and risk helpers."""

import math

from strategy_engine.candle_utils import ema8_state, volume_ratio


def nearest_resistance(current, zones):
    ordered = sorted(float(zone) for zone in zones)
    above = [zone for zone in ordered if zone >= float(current)]
    return above[0] if above else (ordered[-1] if ordered else None)


def nearest_support(current, zones):
    ordered = sorted(float(zone) for zone in zones)
    below = [zone for zone in ordered if zone <= float(current)]
    return below[-1] if below else (ordered[0] if ordered else None)


def preferred_sideways_support(zones):
    """Return the deeper buyer support zone used for sideways option buying."""
    ordered = sorted(float(zone) for zone in zones)
    if not ordered:
        return None
    # User zones are often entered as first buyer, second buyer.  The deeper
    # support is the safer sideways entry zone for option buyers.
    return ordered[0]


def allowed_breakout_zones(option_type, resistance_zones, oi_regime):
    zones = sorted(float(zone) for zone in resistance_zones)
    if not zones:
        return []
    if oi_regime == "SIDEWAYS":
        return [zones[0]]
    if oi_regime == "TRENDING BULLISH" and option_type == "CE":
        return zones
    if oi_regime == "TRENDING BEARISH" and option_type == "PE":
        return zones
    if oi_regime == "DATA UNAVAILABLE":
        return zones
    return []


def is_breakout(candle, zone, buffer_pct):
    return float(candle["Close"]) > float(zone) * (1 + float(buffer_pct) / 100)


def is_failed_retest(candle, zone, buffer_pct):
    return float(candle["Close"]) < float(zone) * (1 - float(buffer_pct) / 100)


def is_valid_retest(candle, zone, tolerance_pct, buffer_pct):
    zone = float(zone)
    lower = zone * (1 - float(tolerance_pct) / 100)
    upper = zone * (1 + float(tolerance_pct) / 100)
    touched = float(candle["Low"]) <= upper and float(candle["High"]) >= lower
    held = float(candle["Close"]) >= zone * (1 - float(buffer_pct) / 100)
    bullish = float(candle["Close"]) > float(candle["Open"])
    body = abs(float(candle["Close"]) - float(candle["Open"]))
    lower_wick = min(float(candle["Open"]), float(candle["Close"])) - float(candle["Low"])
    wick_rejection = lower_wick >= max(body * 0.5, 0.01)
    return touched and held and (bullish or wick_rejection)


def is_valid_support_bounce(candle, zone, tolerance_pct, buffer_pct):
    zone = float(zone)
    lower = zone * (1 - float(buffer_pct) / 100)
    upper = zone * (1 + float(tolerance_pct) / 100)
    touched = float(candle["Low"]) <= upper and float(candle["High"]) >= lower
    held = float(candle["Close"]) >= lower
    bullish = float(candle["Close"]) > float(candle["Open"])
    body = abs(float(candle["Close"]) - float(candle["Open"]))
    lower_wick = min(float(candle["Open"]), float(candle["Close"])) - float(candle["Low"])
    wick_rejection = lower_wick >= max(body * 0.5, 0.01)
    return touched and held and (bullish or wick_rejection)


def find_latest_breakout(frame, zones, buffer_pct, after_time=None):
    if frame.empty:
        return None, None
    candidates = frame
    if after_time:
        candidates = candidates[candidates.index > after_time]
    found = None
    for timestamp, candle in candidates.iterrows():
        for zone in zones:
            if is_breakout(candle, zone, buffer_pct):
                prior = frame[frame.index < timestamp]
                if prior.empty or float(prior.iloc[-1]["Close"]) <= zone * (1 + buffer_pct / 100):
                    found = (timestamp, float(zone))
    return found if found else (None, None)


def breakout_capacity(frame, zone, oi_regime, option_type, settings):
    if frame.empty or zone is None:
        return 0, "UNAVAILABLE", "Premium candle data unavailable"
    current = float(frame.iloc[-1]["Close"])
    distance = ((float(zone) - current) / current) * 100 if current else 0
    score = 0
    reasons = []
    aligned = (
        (option_type == "CE" and oi_regime == "TRENDING BULLISH")
        or (option_type == "PE" and oi_regime == "TRENDING BEARISH")
    )
    opposite = (
        (option_type == "CE" and oi_regime == "TRENDING BEARISH")
        or (option_type == "PE" and oi_regime == "TRENDING BULLISH")
    )
    if aligned:
        score += 35
        reasons.append("OI regime supports this option side")
    elif oi_regime == "SIDEWAYS":
        score += 15
        reasons.append("Sideways OI permits only the lowest seller zone")
    elif opposite:
        score -= 20
        reasons.append("OI regime opposes this option side")
    elif oi_regime in {"BULLISH LEAN", "BEARISH LEAN", "DEVELOPING", "TRANSITIONAL"}:
        score += 5
        reasons.append("OI direction is not confirmed")

    ema_state, _ = ema8_state(frame)
    if ema_state == "ABOVE / RISING":
        score += 20
        reasons.append("premium is above a rising EMA8")
    tests = int((frame.tail(8)["High"] >= zone * 0.995).sum())
    if tests >= 2:
        score += 15
        reasons.append(f"seller zone tested {tests} times")
    vol_ratio = volume_ratio(frame)
    if vol_ratio >= 1.2:
        score += 15
        reasons.append(f"premium volume is {vol_ratio:.1f}x normal")
    watch_distance = float(settings["pre_breakout_watch_distance_pct"])
    if 0 <= distance <= watch_distance:
        score += 15
        reasons.append(f"premium is {distance:.2f}% below resistance")
    score = max(0, min(score, 100))
    if score >= 70:
        label = "HIGH"
    elif score >= 45:
        label = "MODERATE"
    else:
        label = "LOW"
    return score, label, "; ".join(reasons)


def seller_view(capacity_score):
    if capacity_score >= 70:
        return "SELLER WALL WEAKENING"
    if capacity_score < 35:
        return "SELLER WALL STRONG"
    return "BUYERS / SELLERS CONTESTED"


def _round_tick(value, tick):
    return round(round(float(value) / float(tick)) * float(tick), 2)


def trade_plan(entry, stop_loss, oi_regime, resistance_zones, tick=0.05):
    entry = _round_tick(entry, tick)
    stop_loss = _round_tick(stop_loss, tick)
    risk = entry - stop_loss
    if risk <= 0:
        raise ValueError("Entry must be above stop loss")
    one_r = _round_tick(entry + risk, tick)
    if oi_regime == "SIDEWAYS":
        return {
            "entry": entry, "stop_loss": stop_loss, "target_1": one_r,
            "target_2": None, "risk_reward": "1:1",
            "target_rule": "1:1 target because cumulative OI structure is sideways / balanced",
        }

    two_r = _round_tick(entry + 2 * risk, tick)
    future_zones = sorted(float(zone) for zone in resistance_zones if float(zone) > entry)
    blockers = [zone for zone in future_zones if zone < two_r]
    target_1 = one_r
    target_2 = two_r
    note = "1:2 target because cumulative OI structure is directionally aligned"
    if blockers:
        nearest = _round_tick(blockers[0], tick)
        if nearest < target_1:
            target_1 = nearest
        else:
            target_2 = nearest
        actual_rr = (target_2 - entry) / risk
        note = f"Directional 1:2 plan capped at the next premium seller zone {nearest:g}"
        rr = f"1:{actual_rr:.1f}"
    else:
        rr = "1:1 / 1:2"
    return {
        "entry": entry, "stop_loss": stop_loss, "target_1": target_1,
        "target_2": target_2, "risk_reward": rr, "target_rule": note,
    }


def sideways_support_plan(entry, support_zone, settings):
    tick = float(settings["premium_tick_size"])
    entry = _round_tick(entry, tick)
    stop_loss = _round_tick(
        float(support_zone) * (1 - float(settings["retest_tolerance_pct"]) / 100) - tick,
        tick,
    )
    if stop_loss >= entry:
        stop_loss = _round_tick(entry * 0.95, tick)
    risk = entry - stop_loss
    target_1 = _round_tick(entry + risk, tick)
    return {
        "entry": entry, "stop_loss": stop_loss, "target_1": target_1,
        "target_2": None, "risk_reward": "1:1",
        "target_rule": (
            f"1:1 target because market/OI is sideways; entry is planned near "
            f"the deeper buyer support zone {float(support_zone):g}"
        ),
    }


def provisional_plan(current, zone, support_zones, oi_regime, resistance_zones, settings):
    tick = float(settings["premium_tick_size"])
    entry = float(zone) * (1 + float(settings["zone_close_buffer_pct"]) / 100) + tick
    support = nearest_support(current, support_zones)
    zone_stop = float(zone) * (1 - float(settings["retest_tolerance_pct"]) / 100)
    stop = max(float(support or 0), zone_stop) if support else zone_stop
    if stop >= entry:
        stop = entry * 0.95
    plan = trade_plan(entry, stop, oi_regime if oi_regime == "SIDEWAYS" else "TRENDING", resistance_zones, tick)
    plan["provisional"] = True
    return plan
