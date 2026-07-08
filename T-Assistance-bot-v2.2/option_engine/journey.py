"""Presentation-only trade journey enrichment.

The trade tracker owns the locked entry/SL/targets.  This module only explains
where the current premium is on that fixed journey, so reports can say
"near entry", "in progress", "running well", "target hit", etc.
"""

import pandas as pd


JOURNEY_COLUMNS = (
    "Journey Status",
    "Fresh Entry Possible",
    "Distance From Entry %",
    "Distance To T1 %",
    "Distance To SL %",
    "Journey Note",
)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _value(row, *names):
    for name in names:
        value = row.get(name, "")
        if value is not None and not pd.isna(value) and str(value).strip() not in (
            "", "nan", "<NA>", "None",
        ):
            return value
    return ""


def _pct(numerator, denominator):
    if denominator is None or denominator == 0 or numerator is None:
        return ""
    return round((numerator / denominator) * 100, 2)


def _status(row):
    status = str(_value(row, "Status", "Trade Status", "Lifecycle Status")).upper()
    if status in {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}:
        return status
    entry = _number(_value(row, "Entry", "Option Entry"))
    current = _number(_value(row, "Current LTP", "LTP", "premium_current"))
    sl = _number(_value(row, "SL", "Option SL"))
    t1 = _number(_value(row, "Target", "Option Target 1"))
    t2 = _number(_value(row, "Target 2", "Option Target 2"))
    if entry is None or current is None:
        return "DATA UNAVAILABLE"
    if sl is not None and current <= sl:
        return "SL HIT"
    if t2 is not None and current >= t2:
        return "TARGET 2 HIT"
    if t1 is not None and current >= t1:
        return "TARGET 1 HIT"
    from_entry = ((current - entry) / entry) * 100 if entry else 0
    if abs(from_entry) <= 3:
        return "NEAR ENTRY"
    if from_entry > 0:
        if t1 and t1 > entry:
            progress = (current - entry) / (t1 - entry)
            if progress >= 0.65:
                return "RUNNING WELL"
            if progress >= 0.25:
                return "IN PROGRESS"
        return "IN PROGRESS"
    if from_entry <= -10:
        return "NO FOLLOW THROUGH"
    return "IN PROGRESS"


def _fresh_entry_possible(journey_status, row):
    setup = str(_value(row, "Current Setup Status")).upper()
    status = str(_value(row, "Status", "Trade Status", "Lifecycle Status")).upper()
    if journey_status in {"NEAR ENTRY", "WAITING FOR ENTRY"} and status not in {
        "SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED",
    }:
        return "REVIEW" if setup == "ACTIVE OLD TRADE" else "YES"
    if journey_status in {"IN PROGRESS", "RUNNING WELL"}:
        return "NO — ALREADY MOVING"
    return "NO"


def _note(journey_status, row):
    if journey_status == "NEAR ENTRY":
        return "Still close to original entry; review premium entry before fresh buy."
    if journey_status == "IN PROGRESS":
        return "Trade is travelling from entry toward target/SL."
    if journey_status == "RUNNING WELL":
        return "Trade has moved well from entry; avoid chasing late."
    if journey_status == "NO FOLLOW THROUGH":
        return "Premium is below entry; wait for recovery or respect SL."
    if journey_status == "TARGET 1 HIT":
        return "Target 1 reached; plan is partially achieved."
    if journey_status == "TARGET 2 HIT":
        return "Final target reached; trade journey completed."
    if journey_status == "SL HIT":
        return "Stop loss hit; trade journey closed."
    if journey_status == "INVALIDATED":
        return "Current scanner direction conflicts with original trade."
    if journey_status == "DATA UNAVAILABLE":
        return "Current premium missing; cannot update journey."
    return "Track against the fixed original plan."


def journey_for(row):
    entry = _number(_value(row, "Entry", "Option Entry"))
    current = _number(_value(row, "Current LTP", "LTP", "premium_current"))
    sl = _number(_value(row, "SL", "Option SL"))
    t1 = _number(_value(row, "Target", "Option Target 1"))
    journey_status = _status(row)
    from_entry = _pct((current - entry) if current is not None and entry is not None else None, entry)
    to_t1 = _pct((t1 - current) if current is not None and t1 is not None else None, current)
    to_sl = _pct((current - sl) if current is not None and sl is not None else None, current)
    return {
        "Journey Status": journey_status,
        "Fresh Entry Possible": _fresh_entry_possible(journey_status, row),
        "Distance From Entry %": from_entry,
        "Distance To T1 %": to_t1,
        "Distance To SL %": to_sl,
        "Journey Note": _note(journey_status, row),
    }


def enrich_journey(frame):
    """Return a copy with journey columns; safe for empty/missing-column frames."""

    if frame is None:
        frame = pd.DataFrame()
    result = frame.copy()
    for column in JOURNEY_COLUMNS:
        if column not in result.columns:
            result[column] = ""
    if result.empty:
        return result
    for index, row in result.iterrows():
        fields = journey_for(row)
        for column, value in fields.items():
            result.at[index, column] = value
    return result
