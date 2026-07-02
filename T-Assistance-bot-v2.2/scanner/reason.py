# ==========================================
# REASON ENGINE
# ==========================================


def calculate_reason(stock):
    reasons = []

    if stock["trend"] == "STRONG BULLISH":
        reasons.append("Trend Strong")
    if stock["trend"] == "STRONG BEARISH":
        reasons.append("Strong Selling")

    if stock["relative_strength"] > 1:
        reasons.append("High RS")
    elif stock["relative_strength"] < -1:
        reasons.append("Weak RS")

    if stock["volume_ratio"] > 1.5:
        reasons.append("High Volume")

    if stock["distance_high"] < 0.50:
        reasons.append(
            "Near Breakout: resistance "
            f"{stock['breakout_level']}, "
            f"{stock['distance_breakout_points']} pts "
            f"({stock['distance_high']}%) away"
        )

    if stock["distance_low"] < 0.50:
        reasons.append(
            "Near Breakdown: support "
            f"{stock['breakdown_level']}, "
            f"{stock['distance_breakdown_points']} pts "
            f"({stock['distance_low']}%) away"
        )

    if not reasons:
        reasons.append("No Strong Setup")
    return ", ".join(reasons)
