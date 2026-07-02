"""
==================================================
Trend Engine
==================================================
"""


def calculate_trend(rank_score):

    if rank_score >= 80:
        return "STRONG BULLISH"

    elif rank_score >= 40:
        return "BULLISH"

    elif rank_score > -40:
        return "NEUTRAL"

    elif rank_score > -80:
        return "BEARISH"

    return "STRONG BEARISH"