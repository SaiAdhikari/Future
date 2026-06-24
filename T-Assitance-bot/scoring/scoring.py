# ==================================================
# STRENGTH CALCULATION
# ==================================================

def calculate_strength(df):

    latest = df.iloc[-1]
    previous = df.iloc[-2]

    score = 0

    # ==========================================
    # EMA20
    # ==========================================

    if latest["Close"] > latest["EMA20"]:
        score += 20
    else:
        score -= 20

    # ==========================================
    # EMA50
    # ==========================================

    if latest["Close"] > latest["EMA50"]:
        score += 20
    else:
        score -= 20

    # ==========================================
    # VWAP
    # ==========================================

    if latest["Close"] > latest["VWAP"]:
        score += 20
    else:
        score -= 20

    # ==========================================
    # VOLUME
    # ==========================================

    if latest["VOL_RATIO"] > 1.5:
        score += 20

    elif latest["VOL_RATIO"] < 0.8:
        score -= 20

    # ==========================================
    # MOMENTUM
    # ==========================================

    if latest["Close"] > previous["Close"]:
        score += 20
    else:
        score -= 20

    return score