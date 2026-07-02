"""Turn scanner and option evidence into plain-language trade context."""

import math


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def build_trade_thesis(scanner_row, snapshot, analysis, confluence):
    action = str(scanner_row["Action"]).upper()
    asset_label = (
        "index"
        if str(scanner_row.get("Asset Type", "")).upper() == "INDEX"
        else "stock"
    )
    trend = str(scanner_row.get("Trend", "")).upper()
    setup = str(scanner_row.get("Setup", "")).upper()
    strength = _number(scanner_row.get("Strength"))
    relative_strength = _number(scanner_row.get("Relative Strength"))
    stock_volume_ratio = _number(scanner_row.get("Volume Ratio"))
    vwap = _number(scanner_row.get("VWAP"))
    spot = _number(scanner_row.get("Close"))

    positives = []
    cautions = []

    if trend:
        positives.append(f"{asset_label} trend is {trend.lower()}")
    if "BREAKOUT" in setup:
        positives.append("scanner identified a breakout setup")
    elif "BREAKDOWN" in setup:
        positives.append("scanner identified a breakdown setup")

    if strength is not None:
        aligned = strength > 0 if action == "BUY" else strength < 0
        (positives if aligned else cautions).append(
            f"{asset_label} strength is {strength:g}"
        )
    if relative_strength is not None:
        aligned = relative_strength > 0 if action == "BUY" else relative_strength < 0
        (positives if aligned else cautions).append(
            f"relative strength is {relative_strength:g}"
        )
    if stock_volume_ratio is not None:
        if stock_volume_ratio >= 1.5:
            positives.append(f"{asset_label} volume is {stock_volume_ratio:.2f}x average")
        elif stock_volume_ratio < 1:
            cautions.append(f"{asset_label} volume is only {stock_volume_ratio:.2f}x average")

    if vwap is not None and spot is not None:
        if spot > vwap:
            positives.append("spot is above VWAP")
        elif spot < vwap:
            cautions.append("spot is below VWAP")

    if confluence.put_writing and action == "BUY":
        positives.append("put writing is confirmed by rising OI and falling put premium")
    if confluence.call_writing and action == "SELL":
        positives.append("call writing is confirmed by rising OI and falling call premium")
    if confluence.premium_breakout:
        positives.append(
            f"option premium broke resistance {confluence.premium_resistance}"
        )
    else:
        cautions.append("option premium has not broken resistance")
    if confluence.spot_confirmation:
        positives.append("underlying price confirms the scanner setup")
    else:
        cautions.append("underlying breakout/breakdown is not confirmed")

    if analysis["oi_analysis"] in ("LONG BUILD-UP", "SHORT COVERING"):
        positives.append(f"option OI shows {analysis['oi_analysis'].lower()}")
    else:
        cautions.append(f"option OI shows {analysis['oi_analysis'].lower()}")
    positives.append(analysis["premium_momentum"].lower())
    positives.append(f"option volume is {snapshot.volume_ratio:.2f}x recent average")

    if confluence.ratio_signal == "NEUTRAL / SIDEWAYS":
        cautions.append("call/put OI ratio indicates a sideways structure")
    elif "LEAN" in confluence.ratio_signal:
        cautions.append(f"OI ratio is only a {confluence.ratio_signal.lower()}")
    elif confluence.ratio_signal != "UNAVAILABLE":
        positives.append(confluence.ratio_signal.lower())

    if confluence.classification == "OI CONTRADICTS STOCK SIGNAL":
        cautions.append("option-chain OI contradicts the stock signal")

    why = "; ".join(positives) if positives else "No strong confirmation"
    caution = "; ".join(cautions) if cautions else "No major rule-based caution"
    return why, caution


def build_trade_trigger(confluence, entry):
    if confluence.premium_resistance is not None:
        return (
            f"Consider only if premium holds above {confluence.premium_resistance} "
            f"and trades near/above planned entry {entry}"
        )
    return f"Wait for premium breakout confirmation near planned entry {entry}"
