"""Independent 0-100 scoring model for live option contracts."""

from option_engine.oi_analysis import classify_oi
from option_engine.premium_analysis import classify_premium_momentum


def moneyness(snapshot, atm_strike):
    strike = snapshot.contract.strike
    if strike == atm_strike:
        return "ATM"
    if snapshot.contract.option_type == "CE":
        return "ITM" if strike < atm_strike else "OTM"
    return "ITM" if strike > atm_strike else "OTM"


def _volume_score(ratio, volume):
    if ratio >= 2:
        return 15
    if ratio >= 1.2:
        return 12
    if ratio >= 0.8:
        return 8
    return 5 if volume > 0 else 0


def _oi_score(classification):
    return {
        "LONG BUILD-UP": 15,
        "SHORT COVERING": 12,
        "SHORT BUILD-UP": 4,
        "LONG UNWINDING": 2,
    }[classification]


def _momentum_score(classification):
    return {
        "PREMIUM BREAKOUT": 15,
        "PREMIUM RISING": 12,
        "PREMIUM CONSOLIDATING": 6,
        "PREMIUM FALLING": 0,
    }[classification]


def _confidence_score(confidence):
    return min(str(confidence).count("★") * 2, 10)


def score_contract(scanner_row, snapshot, atm_strike):
    action = str(scanner_row["Action"]).upper()
    direction = 1 if action == "BUY" else -1
    strength = float(scanner_row.get("Strength", 0) or 0) * direction
    relative_strength = float(scanner_row.get("Relative Strength", 0) or 0) * direction
    trend = str(scanner_row.get("Trend", "")).upper()

    strength_points = min(max(strength, 0) / 100 * 15, 15)
    rs_points = min(max(relative_strength, 0) / 3 * 10, 10)
    volume_points = _volume_score(snapshot.volume_ratio, snapshot.volume)

    oi_classification = classify_oi(
        snapshot.premium_change_percent,
        snapshot.oi_change,
    )
    oi_points = _oi_score(oi_classification)

    momentum = classify_premium_momentum(snapshot)
    momentum_points = _momentum_score(momentum)

    position = moneyness(snapshot, atm_strike)
    distance_points = 10 if position == "ATM" else 7

    aligned = (
        snapshot.contract.option_type == "CE"
        and trend in ("BULLISH", "STRONG BULLISH")
    ) or (
        snapshot.contract.option_type == "PE"
        and trend in ("BEARISH", "STRONG BEARISH")
    )
    trend_points = 10 if aligned and trend.startswith("STRONG") else 8 if aligned else 0
    confidence_points = _confidence_score(scanner_row.get("Confidence", ""))

    score = sum(
        (
            strength_points,
            rs_points,
            volume_points,
            oi_points,
            momentum_points,
            distance_points,
            trend_points,
            confidence_points,
        )
    )

    if snapshot.bid > 0 and snapshot.ask > 0:
        midpoint = (snapshot.bid + snapshot.ask) / 2
        spread_percent = ((snapshot.ask - snapshot.bid) / midpoint) * 100
        if spread_percent > 8:
            score -= 10

    return {
        "score": round(max(0, min(score, 100)), 2),
        "moneyness": position,
        "oi_analysis": oi_classification,
        "premium_momentum": momentum,
    }


def confidence_stars(score):
    if score >= 90:
        return "★★★★★"
    if score >= 80:
        return "★★★★☆"
    if score >= 70:
        return "★★★☆☆"
    if score >= 60:
        return "★★☆☆☆"
    return "★☆☆☆☆"


def trade_quality(score):
    if score >= 90:
        return "EXCELLENT"
    if score >= 80:
        return "STRONG"
    if score >= 70:
        return "GOOD"
    if score >= 60:
        return "WATCH"
    return "AVOID"
