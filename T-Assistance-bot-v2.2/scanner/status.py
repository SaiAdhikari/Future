# ==========================================
# STATUS ENGINE
# ==========================================


def calculate_status(stock):

    trend = stock["trend"]
    rank = stock["rank_score"]
    vol = stock["volume_ratio"]
    rs = stock["relative_strength"]

    distance_high = stock["distance_high"]
    distance_low = stock["distance_low"]

    # --------------------------------------
    # READY
    # --------------------------------------

    if (
        trend == "STRONG BULLISH"
        and rank >= 80
        and rs > 1
        and vol > 1
        and distance_high <= 0.50
    ):

        return "🟢 READY"

    if (
        trend == "STRONG BEARISH"
        and rank <= -80
        and rs < -1
        and vol > 1
        and distance_low <= 0.50
    ):

        return "🟢 READY"

    # --------------------------------------

    if trend in [

        "STRONG BULLISH",

        "BULLISH"

    ]:

        return "🟡 WATCHING"

    if trend in [

        "STRONG BEARISH",

        "BEARISH"

    ]:

        return "🔵 BUILDING"

    return "⚪ SIDEWAYS"