"""Configurable Entry Optimizer thresholds.

These values affect entry recommendations only. They do not alter scanner
classification, opportunity scoring, signal timing, or option selection.
"""

EMA8_EXTENDED_DISTANCE_PERCENT = 0.60
BUY_NOW_DISTANCE_PERCENT = 0.60
LATE_ENTRY_DISTANCE_PERCENT = 1.50

ZONE_MIN_TOLERANCE_PERCENT = 0.15
ZONE_MAX_TOLERANCE_PERCENT = 0.35
ZONE_CANDLE_RANGE_MULTIPLIER = 0.50
LEVEL_CLUSTER_TOLERANCE_PERCENT = 0.25
STRONG_LEVEL_EXTRA_DISTANCE_PERCENT = 0.35

TARGET_SESSION_RANGE_MULTIPLIER = 0.25
STOP_BUFFER_CANDLE_RANGE_MULTIPLIER = 0.50
MIN_ESTIMATED_RISK_PERCENT = 0.75

QUALITY_DISTANCE_THRESHOLDS = (
    (0.25, "★★★★★"),
    (0.60, "★★★★☆"),
    (1.00, "★★★☆☆"),
    (1.50, "★★☆☆☆"),
)
