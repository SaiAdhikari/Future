"""Option-premium entry thresholds; presentation/execution guidance only."""

PREMIUM_EMA8_ZONE_PERCENT = 2.0
PREMIUM_SUPPORT_ZONE_PERCENT = 3.0
PREMIUM_RESISTANCE_NEAR_PERCENT = 2.0
PREMIUM_BREAKOUT_ZONE_PERCENT = 2.0
PREMIUM_LATE_EXTENSION_PERCENT = 12.0
PREMIUM_SUPPORT_RESISTANCE_LOOKBACK = 20

PREMIUM_QUALITY_THRESHOLDS = (
    (1.0, "★★★★★"),
    (2.0, "★★★★☆"),
    (5.0, "★★★☆☆"),
    (8.0, "★★☆☆☆"),
)
