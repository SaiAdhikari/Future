"""Persist, confirm, and evaluate deterministic index movement outlooks."""

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from intelligence.movement_config import (
    CONFIRMATION_MAX_GAP_MINUTES,
    FORECAST_HORIZONS_MINUTES,
    FORECAST_MAX_TIME,
    FORECAST_MIN_TIME,
    INDEX_CONFIG,
)
from intelligence.movement_engine import (
    INDEX_OPTIONS_FILE,
    MOVEMENT_COLUMNS,
    calculate_movement,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = PROJECT_ROOT / "intelligence" / "state"
LATEST_FILE = STATE_DIR / "movement_latest.csv"
HISTORY_FILE = STATE_DIR / "movement_history.csv"
FORECASTS_FILE = STATE_DIR / "movement_forecasts.csv"

DIRECTIONAL_OUTLOOKS = {"BULLISH", "BEARISH"}
FORECAST_COLUMNS = (
    "Forecast ID", "Index", "Origin Time", "Origin Spot", "Outlook",
    "Horizon Minutes", "Target Time", "Target Spot", "Actual Move %",
    "Actual Direction", "Status", "Result", "Evaluated Time",
)


def _read_csv(path, columns=None):
    try:
        frame = pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError):
        frame = pd.DataFrame(columns=list(columns or ()))
    return frame


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    parsed = pd.Timestamp(parsed)
    if parsed.tzinfo is not None:
        parsed = parsed.tz_localize(None)
    return parsed


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _time_in_forecast_session(timestamp):
    lower = datetime.strptime(FORECAST_MIN_TIME, "%H:%M").time()
    upper = datetime.strptime(FORECAST_MAX_TIME, "%H:%M").time()
    return timestamp.weekday() < 5 and lower <= timestamp.time() <= upper


def _confirmation_for(row, history):
    outlook = str(row.get("Outlook", "")).upper()
    if outlook == "DATA INSUFFICIENT":
        return "UNAVAILABLE"
    if outlook not in DIRECTIONAL_OUTLOOKS:
        return "NOT DIRECTIONAL"

    current_time = _timestamp(row.get("Data Time"))
    if current_time is None or history.empty:
        return "DEVELOPING"

    prior = history[history.get("Index", pd.Series(dtype=str)).astype(str).eq(row.get("Index"))].copy()
    if prior.empty:
        return "DEVELOPING"
    prior["_time"] = pd.to_datetime(prior.get("Data Time"), errors="coerce")
    same = prior[prior["_time"].eq(current_time)]
    if not same.empty:
        return str(same.iloc[-1].get("Confirmation", "DEVELOPING"))

    prior = prior[prior["_time"].lt(current_time)].sort_values("_time")
    if prior.empty:
        return "DEVELOPING"
    previous = prior.iloc[-1]
    previous_time = _timestamp(previous.get("Data Time"))
    gap = (current_time - previous_time).total_seconds() / 60 if previous_time is not None else 999
    if (
        str(previous.get("Outlook", "")).upper() == outlook
        and 0 < gap <= CONFIRMATION_MAX_GAP_MINUTES
    ):
        return "CONFIRMED"
    return "DEVELOPING"


def _update_history(movement, history, run_time):
    if movement.empty:
        return movement, history
    movement = movement.copy()
    movement["Run Time"] = run_time.strftime("%Y-%m-%d %H:%M:%S")
    confirmations = []
    for _, row in movement.iterrows():
        confirmations.append(_confirmation_for(row, history))
    movement["Confirmation"] = confirmations

    combined = history.copy()
    for _, row in movement.iterrows():
        data_time = str(row.get("Data Time", ""))
        index_name = str(row.get("Index", ""))
        if combined.empty:
            duplicate = pd.Series(dtype=bool)
        else:
            duplicate = (
                combined.get("Index", pd.Series("", index=combined.index)).astype(str).eq(index_name)
                & combined.get("Data Time", pd.Series("", index=combined.index)).astype(str).eq(data_time)
            )
        record = pd.DataFrame([row.to_dict()])
        if not combined.empty and duplicate.any():
            combined = combined.loc[~duplicate]
        combined = pd.concat([combined, record], ignore_index=True, sort=False)
    if not combined.empty:
        combined = combined.sort_values(["Data Time", "Index"], na_position="last")
    return movement, combined


def _actual_direction(index_name, move_percent):
    threshold = INDEX_CONFIG[index_name]["actual_move_threshold_percent"]
    if move_percent >= threshold:
        return "BULLISH"
    if move_percent <= -threshold:
        return "BEARISH"
    return "NO MOVE"


def _evaluate_forecasts(forecasts, index_frames, run_time):
    if forecasts.empty:
        return forecasts
    forecasts = forecasts.copy()
    for column in ("Actual Direction", "Status", "Result", "Evaluated Time"):
        if column not in forecasts.columns:
            forecasts[column] = ""
        forecasts[column] = forecasts[column].astype(object)
    for position, row in forecasts.iterrows():
        if str(row.get("Status", "")).upper() != "PENDING":
            continue
        index_name = str(row.get("Index", "")).upper()
        frame = index_frames.get(index_name, pd.DataFrame())
        target_time = _timestamp(row.get("Target Time"))
        if frame.empty or target_time is None:
            continue
        frame = frame.copy()
        frame.index = pd.to_datetime(frame.index, errors="coerce")
        if getattr(frame.index, "tz", None) is not None:
            frame.index = frame.index.tz_localize(None)
        matches = frame[frame.index >= target_time]
        if matches.empty:
            continue
        actual_time = pd.Timestamp(matches.index[0])
        if actual_time > target_time + timedelta(minutes=10):
            continue
        target_spot = _number(matches.iloc[0].get("Close"), default=0)
        origin_spot = _number(row.get("Origin Spot"), default=0)
        if target_spot <= 0 or origin_spot <= 0:
            continue
        move_percent = ((target_spot / origin_spot) - 1) * 100
        actual = _actual_direction(index_name, move_percent)
        expected = str(row.get("Outlook", "")).upper()
        result = "CORRECT" if actual == expected else "NO MOVE" if actual == "NO MOVE" else "WRONG"
        forecasts.at[position, "Target Spot"] = round(target_spot, 2)
        forecasts.at[position, "Actual Move %"] = round(move_percent, 3)
        forecasts.at[position, "Actual Direction"] = actual
        forecasts.at[position, "Status"] = "EVALUATED"
        forecasts.at[position, "Result"] = result
        forecasts.at[position, "Evaluated Time"] = run_time.strftime("%Y-%m-%d %H:%M:%S")
    return forecasts


def _create_forecasts(movement, forecasts):
    records = []
    existing_ids = set(forecasts.get("Forecast ID", pd.Series(dtype=str)).astype(str))
    for _, row in movement.iterrows():
        outlook = str(row.get("Outlook", "")).upper()
        if outlook not in DIRECTIONAL_OUTLOOKS or str(row.get("Confirmation", "")).upper() != "CONFIRMED":
            continue
        origin_time = _timestamp(row.get("Data Time"))
        origin_spot = _number(row.get("Current Spot"), default=0)
        if origin_time is None or origin_spot <= 0 or not _time_in_forecast_session(origin_time):
            continue
        for horizon in FORECAST_HORIZONS_MINUTES:
            forecast_id = f"{row.get('Index')}_{origin_time.strftime('%Y%m%d_%H%M')}_{horizon}M"
            if forecast_id in existing_ids:
                continue
            target_time = origin_time + timedelta(minutes=horizon)
            records.append({
                "Forecast ID": forecast_id,
                "Index": row.get("Index"),
                "Origin Time": origin_time.strftime("%Y-%m-%d %H:%M:%S"),
                "Origin Spot": round(origin_spot, 2),
                "Outlook": outlook,
                "Horizon Minutes": horizon,
                "Target Time": target_time.strftime("%Y-%m-%d %H:%M:%S"),
                "Target Spot": "",
                "Actual Move %": "",
                "Actual Direction": "",
                "Status": "PENDING",
                "Result": "PENDING",
                "Evaluated Time": "",
            })
            existing_ids.add(forecast_id)
    if records:
        records_frame = pd.DataFrame(records)
        forecasts = (
            records_frame
            if forecasts.empty
            else pd.concat([forecasts, records_frame], ignore_index=True, sort=False)
        )
    return forecasts


def _track_record(index_name, forecasts):
    if forecasts.empty:
        return "No completed checks"
    evaluated = forecasts[
        forecasts.get("Index", pd.Series("", index=forecasts.index)).astype(str).eq(index_name)
        & forecasts.get("Status", pd.Series("", index=forecasts.index)).astype(str).str.upper().eq("EVALUATED")
    ]
    if evaluated.empty:
        return "No completed checks"
    correct = int(evaluated.get("Result", pd.Series(dtype=str)).astype(str).str.upper().eq("CORRECT").sum())
    total = len(evaluated)
    label = f"{correct}/{total} correct"
    return f"{label} (early sample)" if total < 10 else label


def refresh_movement_state(
    provider=None,
    now=None,
    state_dir=STATE_DIR,
    index_options_path=INDEX_OPTIONS_FILE,
):
    """Calculate movement evidence, persist snapshots, and evaluate forecasts."""

    run_time = (now or datetime.now()).replace(tzinfo=None)
    state_dir = Path(state_dir)
    latest_file = state_dir / LATEST_FILE.name
    history_file = state_dir / HISTORY_FILE.name
    forecasts_file = state_dir / FORECASTS_FILE.name
    state_dir.mkdir(parents=True, exist_ok=True)

    movement, index_frames, errors = calculate_movement(
        provider=provider,
        index_options_path=index_options_path,
    )
    history = _read_csv(history_file)
    forecasts = _read_csv(forecasts_file, FORECAST_COLUMNS)
    movement, history = _update_history(movement, history, run_time)
    forecasts = _evaluate_forecasts(forecasts, index_frames, run_time)
    forecasts = _create_forecasts(movement, forecasts)
    movement["Track Record"] = [
        _track_record(str(row.get("Index", "")), forecasts)
        for _, row in movement.iterrows()
    ]
    movement["Forecasts"] = [
        str(int((
            forecasts.get("Index", pd.Series("", index=forecasts.index)).astype(str).eq(row.get("Index"))
            & forecasts.get("Status", pd.Series("", index=forecasts.index)).astype(str).str.upper().eq("PENDING")
        ).sum())) + " pending"
        for _, row in movement.iterrows()
    ]

    latest_columns = list(MOVEMENT_COLUMNS) + ["Run Time", "Track Record", "Forecasts"]
    movement.reindex(columns=latest_columns).to_csv(latest_file, index=False)
    history.to_csv(history_file, index=False)
    forecasts.reindex(columns=list(FORECAST_COLUMNS)).to_csv(forecasts_file, index=False)
    return movement, forecasts, errors


def load_latest_movement(state_dir=STATE_DIR):
    return _read_csv(Path(state_dir) / LATEST_FILE.name)
