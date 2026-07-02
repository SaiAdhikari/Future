"""
==================================================
Ranking Engine
==================================================
"""


def calculate_rank(
    strength,
    relative_strength,
    volume_ratio,
    distance_high,
    distance_low
):

    rank = strength

    # Relative Strength

    if relative_strength > 1.5:
        rank += 30

    elif relative_strength > 0.5:
        rank += 15

    elif relative_strength < -1.5:
        rank -= 30

    elif relative_strength < -0.5:
        rank -= 15

    # Volume

    if volume_ratio > 2:
        rank += 20

    elif volume_ratio > 1.5:
        rank += 10

    # Near Day High

    if distance_high < 0.5:
        rank += 20

    elif distance_high < 1:
        rank += 10

    # Near Day Low

    if distance_low < 0.5:
        rank -= 20

    elif distance_low < 1:
        rank -= 10

    return rank