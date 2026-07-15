"""Presentation-only final decision gate for long CE/PE entries."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from entry_optimizer.premium_entry_config import (
    MARKET_CLOSE_TIME,
    MARKET_OPEN_TIME,
    PREMIUM_DATA_MAX_AGE_MINUTES,
)


PREMIUM_DECISION_FIELDS = (
    "premium_final_decision",
    "premium_decision_reason",
    "premium_data_status",
    "premium_data_age",
    "signal_lifecycle_stage",
    "signal_trade_quality",
    "signal_momentum_phase",
    "signal_expected_next_stage",
    "signal_lifecycle_reason",
)

CLOSED_STATUSES = {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}
EARLY_SIGNAL_MIN_SCORE = 60.0
MID_EXTENSION_PCT = 3.0
LATE_EXTENSION_PCT = 7.0
PULLBACK_LIKELY_EXTENSION_PCT = 2.0


def _text(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _upper(value):
    return _text(value).upper()


def _bool(value):
    if value is None or pd.isna(value):
        return False
    if isinstance(value, str):
        return value.strip().upper() in {"TRUE", "1", "YES"}
    return bool(value)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _zone(value):
    text = _text(value).replace("–", "-").replace("—", "-")
    if not text or text == "-":
        return None
    parts = [part.strip() for part in text.split("-") if part.strip()]
    if len(parts) != 2:
        return None
    low = _number(parts[0])
    high = _number(parts[1])
    if low is None or high is None:
        return None
    return min(low, high), max(low, high)


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime().replace(tzinfo=None)


def _clock(value):
    hour, minute = (int(part) for part in value.split(":"))
    return time(hour, minute)


def _now_ist(now=None):
    if now is None:
        return datetime.now(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)
    if now.tzinfo is not None:
        return now.astimezone(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)
    return now


def _market_open(now):
    return (
        now.weekday() < 5
        and _clock(MARKET_OPEN_TIME) <= now.time() <= _clock(MARKET_CLOSE_TIME)
    )


def _premium_extension(row):
    current = _number(row.get("premium_current"))
    if current is None or current <= 0:
        return 0.0

    extension_values = []
    zone = _zone(row.get("premium_ideal_entry_zone"))
    if zone:
        _, high = zone
        if current > high and high > 0:
            extension_values.append((current - high) / high * 100)
        elif zone[0] <= current <= high:
            extension_values.append(0.0)

    ema8 = _number(row.get("premium_ema8"))
    if ema8 and ema8 > 0 and current > ema8:
        extension_values.append((current - ema8) / ema8 * 100)

    support = _number(row.get("premium_support"))
    if support and support > 0 and current > support:
        extension_values.append((current - support) / support * 100)

    move_from_signal = _number(row.get("Option Move From Signal %"))
    if move_from_signal is not None:
        extension_values.append(max(0.0, move_from_signal))

    return max(extension_values) if extension_values else 0.0


def _momentum_phase(extension_pct):
    if extension_pct >= LATE_EXTENSION_PCT:
        return "LATE MOMENTUM"
    if extension_pct >= MID_EXTENSION_PCT:
        return "MID MOMENTUM"
    return "EARLY MOMENTUM"


def _lifecycle_from_decision(decision, row):
    decision = _upper(decision)
    extension_pct = _premium_extension(row)
    phase = _momentum_phase(extension_pct)

    if decision in CLOSED_STATUSES or decision in {"CLOSED", "EXIT / INVALIDATED"}:
        return "TARGET / SL / TIME EXIT", "LATE", phase, "NONE", "Trade lifecycle is already closed or invalidated."
    if decision in {"OLD TRADE / DO NOT FRESH ENTER", "LATE / MISSED"}:
        return "MOVE ALREADY EXTENDED", "LATE", "LATE MOMENTUM", "WAIT FOR NEXT PULLBACK", "Original entry is no longer fresh."
    if decision == "AVOID":
        return "WATCH", "LATE", phase, "NONE", "Option gate rejected this as a fresh trade."
    if decision in {"WAIT FOR PULLBACK", "WAIT FOR BREAKOUT"}:
        next_stage = "BUY_NOW after pullback" if decision == "WAIT FOR PULLBACK" else "BUY_NOW after breakout"
        quality = "GOOD" if extension_pct < LATE_EXTENSION_PCT else "LATE"
        stage = "PULLBACK_EXPECTED" if decision == "WAIT FOR PULLBACK" else "PREPARING"
        return stage, quality, phase, next_stage, "Momentum is visible, but entry trigger is not ideal yet."
    if decision == "BUY NOW":
        if extension_pct >= LATE_EXTENSION_PCT:
            return "MOVE ALREADY EXTENDED", "LATE", "LATE MOMENTUM", "WAIT FOR NEXT PULLBACK", "Premium already travelled beyond the quick RR zone."
        if extension_pct >= PULLBACK_LIKELY_EXTENSION_PCT:
            return "PULLBACK_EXPECTED", "GOOD", phase, "BUY_NOW after pullback", "Momentum is valid, but premium is extended; wait for a healthier pullback."
        return "BUY_NOW", "EARLY", phase, "ACTIVE after entry", "Premium is still near the planned entry zone."
    if "MOMENTUM" in _upper(row.get("Signal Stage")):
        return "MOMENTUM", "GOOD", phase, "PULLBACK_EXPECTED", "Momentum is confirmed; wait for premium structure."
    if _upper(row.get("Signal Stage")).startswith("PREPARE"):
        return "PREPARING", "EARLY", phase, "MOMENTUM", "Momentum is beginning to build."
    return "WATCH", "EARLY", phase, "PREPARING", "Potential opportunity only; no actionable entry yet."


def _downgrade_late_decision(decision, row, reason):
    decision = _upper(decision)
    extension_pct = _premium_extension(row)
    if decision != "BUY NOW":
        return decision, reason
    if extension_pct >= LATE_EXTENSION_PCT:
        return "LATE / MISSED", "Move already extended beyond quick RR; wait for next pullback."
    if extension_pct >= PULLBACK_LIKELY_EXTENSION_PCT:
        return "WAIT FOR PULLBACK", "Momentum is valid, but premium is extended; wait for pullback instead of chasing."
    return decision, reason


def _data_state(row, now):
    candle_time = _timestamp(row.get("premium_candle_time"))
    current = _number(row.get("premium_current"))
    if current is None or candle_time is None:
        return "UNAVAILABLE", "-", True

    age_minutes = max(0, int((now - candle_time).total_seconds() // 60))
    age = f"{age_minutes}m"
    if not _market_open(now):
        return "MARKET CLOSED", age, False
    stale = (
        candle_time.date() != now.date()
        or age_minutes > PREMIUM_DATA_MAX_AGE_MINUTES
    )
    return ("STALE" if stale else "CURRENT"), age, stale


def decide_premium_entry(row, now=None):
    """Return a final presentation decision without changing engine signals."""

    now = _now_ist(now)
    data_status, data_age, stale = _data_state(row, now)
    stage = _upper(row.get("Signal Stage", row.get("Signal Type")))
    trade_status = _upper(
        row.get("Trade Status", row.get("Lifecycle Status", row.get("Status")))
    )
    setup = _upper(row.get("Current Setup Status"))
    quality = _upper(row.get("Trade Quality"))
    premium_status = _upper(row.get("premium_entry_status"))
    eligibility = _upper(row.get("Option Eligibility Note"))

    if _bool(row.get("Reversal Warning")) or "INVALIDATED" in setup:
        decision = "EXIT / INVALIDATED"
        reason = "Current scanner direction conflicts with the tracked trade."
    elif trade_status in CLOSED_STATUSES or setup == "CLOSED" or stage in {"CLOSED", "EXPIRED"}:
        decision = "CLOSED"
        reason = "Trade lifecycle is closed; premium location cannot reopen it."
    elif setup == "ACTIVE OLD TRADE" or _bool(row.get("Gap Up Old Trade")):
        decision = "OLD TRADE / DO NOT FRESH ENTER"
        reason = "Existing tracked trade; original plan remains locked."
    elif (
        _bool(row.get("Entry Missed"))
        or stage == "LATE ENTRY"
        or setup == "MISSED / LATE ENTRY"
    ):
        decision = "LATE / MISSED"
        reason = "Original entry opportunity has already been missed."
    elif (
        setup == "NOT TRADABLE"
        or quality == "AVOID"
        or eligibility.startswith("AVOID")
        or (_number(row.get("Bid")) is not None and _number(row.get("Bid")) <= 0)
        or (_number(row.get("Ask")) is not None and _number(row.get("Ask")) <= 0)
    ):
        decision = "AVOID"
        reason = "Existing option eligibility or trade-quality gate rejected a fresh entry."
    elif not _market_open(now):
        decision = "MARKET CLOSED / REVIEW ONLY"
        reason = "Market is closed; this is analysis only, not a live entry."
    elif data_status == "UNAVAILABLE":
        decision = "DATA UNAVAILABLE"
        reason = "Current premium or premium-candle data is unavailable."
    elif stale:
        decision = "AVOID"
        reason = f"Premium data is stale ({data_age}); refresh before deciding."
    elif "MOMENTUM" in stage or stage.startswith("PREPARE"):
        score = _number(row.get("Signal Score")) or 0.0
        if score >= EARLY_SIGNAL_MIN_SCORE and premium_status == "BUY NOW":
            decision = "BUY NOW"
            reason = (
                "Early momentum/preparation setup with selected option premium "
                "inside its entry zone."
            )
        elif score >= EARLY_SIGNAL_MIN_SCORE and premium_status in {
            "WAIT FOR EMA8 PULLBACK", "WAIT NEAR PREMIUM SUPPORT",
        }:
            decision = "WAIT FOR PULLBACK"
            reason = (
                "Early setup is valid, but option premium should return to "
                "EMA8/support before entry."
            )
        elif score >= EARLY_SIGNAL_MIN_SCORE and premium_status == "WAIT FOR PREMIUM BREAKOUT":
            decision = "WAIT FOR BREAKOUT"
            reason = (
                "Early setup is valid, but wait for option premium breakout "
                "confirmation."
            )
        else:
            decision = "WATCH"
            reason = (
                "Momentum/preparation is visible, but option score or premium "
                "entry is not strong enough for an actionable call."
            )
    elif not stage.startswith("CONFIRMED"):
        decision = "WATCH"
        reason = "Scanner signal is not confirmed for a fresh option entry."
    elif not _bool(row.get("Fresh Entry Allowed")):
        decision = "WATCH"
        reason = "Trade tracker has not permitted a fresh entry."
    elif premium_status == "BUY NOW":
        decision = "BUY NOW"
        reason = "Fresh confirmed trade and selected premium is inside its entry zone."
    elif premium_status in {"WAIT FOR EMA8 PULLBACK", "WAIT NEAR PREMIUM SUPPORT"}:
        decision = "WAIT FOR PULLBACK"
        reason = "Signal remains valid, but premium should return to EMA8/support."
    elif premium_status == "WAIT FOR PREMIUM BREAKOUT":
        decision = "WAIT FOR BREAKOUT"
        reason = "Wait for the premium breakout trigger; do not enter below resistance."
    elif premium_status == "LATE / CHASING":
        decision = "LATE / MISSED"
        reason = "Premium is extended; do not chase."
    else:
        decision = "DATA UNAVAILABLE"
        reason = "Premium entry status is unavailable or unsupported."

    decision, reason = _downgrade_late_decision(decision, row, reason)
    lifecycle_stage, trade_quality, phase, expected, lifecycle_reason = _lifecycle_from_decision(
        decision, row
    )
    if lifecycle_reason and lifecycle_reason not in reason:
        reason = f"{reason} {lifecycle_reason}".strip()

    return {
        "premium_final_decision": decision,
        "premium_decision_reason": reason,
        "premium_data_status": data_status,
        "premium_data_age": data_age,
        "signal_lifecycle_stage": lifecycle_stage,
        "signal_trade_quality": trade_quality,
        "signal_momentum_phase": phase,
        "signal_expected_next_stage": expected,
        "signal_lifecycle_reason": lifecycle_reason,
    }


def apply_premium_decisions(frame, now=None):
    result = frame.copy() if frame is not None else pd.DataFrame()
    for field in PREMIUM_DECISION_FIELDS:
        if field not in result.columns:
            result[field] = ""
    if result.empty:
        return result
    decisions = result.apply(
        lambda row: pd.Series(decide_premium_entry(row, now=now)), axis=1
    )
    for field in PREMIUM_DECISION_FIELDS:
        result[field] = decisions[field]
    return result
