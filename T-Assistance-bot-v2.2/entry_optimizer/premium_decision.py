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
)

CLOSED_STATUSES = {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}
EARLY_SIGNAL_MIN_SCORE = 60.0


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

    return {
        "premium_final_decision": decision,
        "premium_decision_reason": reason,
        "premium_data_status": data_status,
        "premium_data_age": data_age,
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
