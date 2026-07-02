"""Classify live option-premium momentum."""


def classify_premium_momentum(snapshot):
    change = snapshot.premium_change_percent

    if snapshot.high > 0 and snapshot.ltp >= snapshot.high * 0.995 and change >= 2:
        return "PREMIUM BREAKOUT"
    if change > 1:
        return "PREMIUM RISING"
    if change < -1:
        return "PREMIUM FALLING"
    return "PREMIUM CONSOLIDATING"
