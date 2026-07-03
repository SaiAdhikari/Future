"""Persistent premium timing calibration for option candidates."""

from datetime import datetime

import pandas as pd

from option_engine.option_config import (
    LATE_OPTION_ENTRY_PERCENT,
    OPTION_OBSERVATION_FILE,
)


COLUMNS = (
    "Signal Cycle",
    "Stock",
    "Option Symbol",
    "First Seen Time",
    "First Premium",
    "Last Seen Time",
    "Current Premium",
    "Move From Signal %",
)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if pd.isna(number) else number


def _load():
    if not OPTION_OBSERVATION_FILE.exists():
        return pd.DataFrame(columns=list(COLUMNS))
    try:
        frame = pd.read_csv(OPTION_OBSERVATION_FILE)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=list(COLUMNS))
    for column in COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    return frame.loc[:, list(COLUMNS)].astype(object)


def calibrate_option_timing(
    stock,
    option_symbol,
    signal_created_time,
    current_premium,
    pre_signal_move_percent=0,
    timestamp=None,
):
    """Return late flag, move %, and note while preserving first premium."""

    now = timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    premium = _number(current_premium)
    cycle = f"{str(stock).upper()}|{signal_created_time}|{str(option_symbol).upper()}"
    frame = _load()
    matches = frame["Signal Cycle"].astype(str).eq(cycle)
    if matches.any():
        index = frame[matches].index[-1]
        first = _number(frame.at[index, "First Premium"])
    else:
        first = premium
        record = {
            "Signal Cycle": cycle,
            "Stock": str(stock).upper(),
            "Option Symbol": option_symbol,
            "First Seen Time": now,
            "First Premium": premium,
            "Last Seen Time": now,
            "Current Premium": premium,
            "Move From Signal %": 0,
        }
        frame = pd.concat(
            [frame, pd.DataFrame([record], columns=list(COLUMNS)).astype(object)],
            ignore_index=True,
        )
        index = frame.index[-1]

    move = ((premium - first) / first) * 100 if first > 0 and premium > 0 else 0
    effective_move = max(move, _number(pre_signal_move_percent))
    late = effective_move > LATE_OPTION_ENTRY_PERCENT
    frame.at[index, "Last Seen Time"] = now
    frame.at[index, "Current Premium"] = premium
    frame.at[index, "Move From Signal %"] = round(move, 2)
    OPTION_OBSERVATION_FILE.parent.mkdir(parents=True, exist_ok=True)
    frame.loc[:, list(COLUMNS)].to_csv(OPTION_OBSERVATION_FILE, index=False)
    note = (
        f"LATE OPTION ENTRY: premium already moved {effective_move:.1f}%"
        if late else f"Premium move from first signal: {move:.1f}%"
    )
    return late, round(move, 2), note
