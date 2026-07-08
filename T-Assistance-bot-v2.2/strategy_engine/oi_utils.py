"""OI aggregation and persistent-regime classification."""

import math

import pandas as pd


def safe_ratio(numerator, denominator):
    numerator = float(numerator or 0)
    denominator = float(denominator or 0)
    if denominator > 0:
        return numerator / denominator
    if numerator > 0:
        return math.inf
    return None


def ratio_label(ratio, settings):
    if ratio is None or (isinstance(ratio, float) and math.isnan(ratio)):
        return "UNAVAILABLE"
    if ratio <= settings["oi_trending_bearish"]:
        return "TRENDING BEARISH"
    if ratio < settings["oi_sideways_lower"]:
        return "BEARISH LEAN"
    if ratio <= settings["oi_sideways_upper"]:
        return "SIDEWAYS"
    if ratio < settings["oi_trending_bullish"]:
        return "BULLISH LEAN"
    return "TRENDING BULLISH"


def _weighted_premium_change(current_rows, previous_by_symbol, option_type):
    changes = []
    weights = []
    for row in current_rows:
        if row["option_type"] != option_type:
            continue
        previous = previous_by_symbol.get(row["tradingsymbol"])
        if not previous or float(previous.get("ltp", 0) or 0) <= 0:
            continue
        change = ((row["ltp"] / previous["ltp"]) - 1) * 100
        weight = max(float(row.get("oi", 0) or 0), 1.0)
        changes.append(change * weight)
        weights.append(weight)
    return sum(changes) / sum(weights) if weights else 0.0


def build_state(oi_change, premium_change_pct):
    if oi_change > 0 and premium_change_pct < -0.2:
        return "SHORT BUILD-UP"
    if oi_change > 0 and premium_change_pct > 0.2:
        return "LONG BUILD-UP"
    if oi_change < 0 and premium_change_pct > 0.2:
        return "SHORT COVERING"
    if oi_change < 0 and premium_change_pct < -0.2:
        return "LONG UNWINDING"
    return "MIXED / QUIET"


def aggregate_snapshot(current_rows, baseline_rows, previous_rows, spot, timestamp, settings):
    baseline = {row["tradingsymbol"]: row for row in baseline_rows}
    previous = {row["tradingsymbol"]: row for row in previous_rows}
    totals = {"CE": 0.0, "PE": 0.0}
    cumulative = {"CE": 0.0, "PE": 0.0}
    recent = {"CE": 0.0, "PE": 0.0}
    for row in current_rows:
        side = row["option_type"]
        symbol = row["tradingsymbol"]
        totals[side] += float(row.get("oi", 0) or 0)
        if symbol in baseline:
            cumulative[side] += float(row.get("oi", 0) or 0) - float(baseline[symbol].get("oi", 0) or 0)
        if symbol in previous:
            recent[side] += float(row.get("oi", 0) or 0) - float(previous[symbol].get("oi", 0) or 0)

    structural = safe_ratio(totals["PE"], totals["CE"])
    cumulative_ratio = safe_ratio(cumulative["PE"], cumulative["CE"])
    recent_ratio = safe_ratio(recent["PE"], recent["CE"])
    call_premium = _weighted_premium_change(current_rows, previous, "CE")
    put_premium = _weighted_premium_change(current_rows, previous, "PE")
    return {
        "Timestamp": str(timestamp), "Spot": round(float(spot), 2),
        "Total CE OI": int(totals["CE"]), "Total PE OI": int(totals["PE"]),
        "Structural PCR": structural,
        "Cumulative CE Change": int(cumulative["CE"]),
        "Cumulative PE Change": int(cumulative["PE"]),
        "Cumulative Flow Ratio": cumulative_ratio,
        "Recent CE Change": int(recent["CE"]),
        "Recent PE Change": int(recent["PE"]),
        "Recent Flow Ratio": recent_ratio,
        "Structural Label": ratio_label(structural, settings),
        "Flow Label": ratio_label(cumulative_ratio, settings),
        "Recent Label": ratio_label(recent_ratio, settings),
        "Call Premium Change %": round(call_premium, 3),
        "Put Premium Change %": round(put_premium, 3),
        "Call Build State": build_state(recent["CE"], call_premium),
        "Put Build State": build_state(recent["PE"], put_premium),
    }


def classify_regime(history, settings):
    minimum = int(settings["minimum_oi_snapshots"])
    if history is None or len(history) < minimum:
        count = 0 if history is None else len(history)
        return "DEVELOPING", f"{count}/{minimum} OI snapshots collected"

    recent = history.tail(3).copy()
    labels = recent["Flow Label"].astype(str).tolist()
    latest = labels[-1]
    persistent = labels[-2:] == [latest, latest]
    latest_row = recent.iloc[-1]
    if latest in {"TRENDING BULLISH", "TRENDING BEARISH", "SIDEWAYS"} and persistent:
        if latest == "TRENDING BULLISH" and latest_row.get("Put Build State") != "SHORT BUILD-UP":
            return latest, "Cumulative OI is bullish; put-writing confirmation is still developing"
        if latest == "TRENDING BEARISH" and latest_row.get("Call Build State") != "SHORT BUILD-UP":
            return latest, "Cumulative OI is bearish; call-writing confirmation is still developing"
        return latest, f"{latest} OI persisted across consecutive snapshots"
    if latest in {"BULLISH LEAN", "BEARISH LEAN"}:
        return latest, "OI has a directional lean but has not reached the trending threshold"
    return "TRANSITIONAL", "OI structure is changing; wait for consecutive aligned snapshots"


def finite_round(value, digits=2):
    if value is None or not math.isfinite(float(value)):
        return None
    return round(float(value), digits)

