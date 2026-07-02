"""
==================================================
Confidence Engine
==================================================
"""


def calculate_confidence(score):

    if score >= 90:
        return "★★★★★"

    elif score >= 80:
        return "★★★★☆"

    elif score >= 70:
        return "★★★☆☆"

    elif score >= 60:
        return "★★☆☆☆"

    return "★☆☆☆☆"