# ==================================================
# OPPORTUNITY ENGINE V2
# ==================================================

def calculate_opportunity(stock):

    score = 0

    # ==========================================
    # TREND (40 Marks)
    # ==========================================

    trend = stock["trend"]

    if trend == "STRONG BULLISH":
        score += 40

    elif trend == "BULLISH":
        score += 30

    elif trend == "NEUTRAL":
        score += 15

    elif trend == "BEARISH":
        score += 5

    else:
        score += 0

    # ==========================================
    # RELATIVE STRENGTH (20 Marks)
    # ==========================================

    rs = stock["relative_strength"]

    if rs >= 2:
        score += 20

    elif rs >= 1:
        score += 15

    elif rs >= 0:
        score += 10

    elif rs >= -1:
        score += 5

    # ==========================================
    # VOLUME (15 Marks)
    # ==========================================

    vol = stock["volume_ratio"]

    if vol >= 2:
        score += 15

    elif vol >= 1.5:
        score += 10

    elif vol >= 1:
        score += 5

    # ==========================================
    # BREAKOUT / BREAKDOWN POSITION (15 Marks)
    # ==========================================

    if stock["distance_high"] <= 0.30:
        score += 15

    elif stock["distance_high"] <= 0.75:
        score += 10

    elif stock["distance_low"] <= 0.30:
        score += 8

    # ==========================================
    # MARKET ALIGNMENT (10 Marks)
    # ==========================================

    if stock["setup_type"] == "BREAKOUT CANDIDATE":

        if stock["trend"] in (
            "BULLISH",
            "STRONG BULLISH"
        ):
            score += 10

    elif stock["setup_type"] == "BREAKDOWN CANDIDATE":

        if stock["trend"] in (
            "BEARISH",
            "STRONG BEARISH"
        ):
            score += 10

    # ==========================================
    # FINAL SCORE
    # ==========================================

    score = max(
        min(score, 100),
        0
    )

    return round(score)