"""Build a clean pre-momentum radar from existing generated data.

Scanner decides WHAT may move.  Option/premium reports decide the option and
entry status.  This module only combines those facts into a beginner-friendly
"before momentum / fresh breakout / wait" view.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from pre_momentum.config import (
    BIG_CANDLE_VOLUME_RATIO,
    CONTINUATION_ENTRY_DISTANCE_PERCENT,
    CONTINUATION_PRESSURE_SCORE,
    CSV_FILE,
    FRESH_BREAKOUT_PRESSURE_SCORE,
    HISTORY_DIR,
    HISTORY_LOOKBACK_RUNS,
    LATE_MOMENTUM_EXTENSION_PERCENT,
    LATE_DISTANCE_PERCENT,
    LIVE_DIR,
    LOCKED_MOMENTUM_FILE,
    MID_MOMENTUM_EXTENSION_PERCENT,
    PULLBACK_LIKELY_EXTENSION_PERCENT,
    QUICK_SCALP_TARGET_1_PERCENT,
    QUICK_SCALP_TARGET_2_PERCENT,
    READY_PRESSURE_SCORE,
    RETEST_DISTANCE_PERCENT,
    TEXT_FILE,
)
from reports.table_formatter import short_text, write_table


CSV_COLUMNS = (
    "Stock", "Sector", "Direction", "Radar Status", "Final Action",
    "Signal Stage", "Option", "Premium", "Ideal Entry", "Pressure Score",
    "Evidence", "Trigger Level", "Distance %", "Signal Time",
    "Last Updated Time", "Current Stage", "Momentum Phase", "Trade Quality",
    "Expected Next Stage", "Lifecycle Reason", "Quick T1", "Quick T2",
    "Trader Note",
)
LOCKED_COLUMNS = (
    "Momentum ID", "Stock", "Sector", "Direction",
    "Original Radar Status", "Original Final Action", "Original Signal Stage",
    "Original Option", "Original Premium", "Original Ideal Entry",
    "Momentum Created Time", "Trigger Level", "Original Distance %",
    "Original Pressure Score", "Original Evidence", "Original Trader Note",
    "Original Current Stage", "Original Momentum Phase",
    "Original Trade Quality", "Original Expected Next Stage",
    "Original Lifecycle Reason", "Original Quick T1", "Original Quick T2",
    "Current Radar Status", "Current Final Action", "Current Signal Stage",
    "Current Option", "Current Premium", "Current Ideal Entry",
    "Current Pressure Score", "Current Distance %", "Current Stage",
    "Current Momentum Phase", "Current Trade Quality",
    "Current Expected Next Stage", "Current Lifecycle Reason",
    "Current Quick T1", "Current Quick T2", "Momentum Status", "Journey Note",
    "Last Updated Time",
)

ACTIONABLE_PREMIUM = {"BUY NOW", "WAIT FOR PULLBACK", "WAIT FOR BREAKOUT"}
LATE_PREMIUM = {"LATE / MISSED", "OLD TRADE / DO NOT FRESH ENTER", "CLOSED"}
LOCKABLE_RADAR = {
    "BUY NOW", "FRESH BREAKOUT", "READY TO BREAKOUT", "READY TO TRIGGER",
    "WAIT FOR RETEST", "BUILDING", "CONTINUATION BUY", "CONTINUATION SELL",
}
TERMINAL_RADAR = {"LATE / CHASING", "BLOCKED BY OPTION GATE"}


def _read_csv(path):
    try:
        return pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError, UnicodeError):
        return pd.DataFrame()


def _value(row, *names, default="-"):
    for name in names:
        value = row.get(name, "")
        if value is not None and not pd.isna(value) and str(value).strip() not in (
            "", "nan", "<NA>", "None",
        ):
            return value
    return default


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _zone(value):
    text = str(value or "").strip().replace("–", "-").replace("—", "-")
    if not text or text == "-":
        return None
    parts = [part.strip() for part in text.split("-") if part.strip()]
    if len(parts) != 2:
        return None
    low = _number(parts[0], None)
    high = _number(parts[1], None)
    if low is None or high is None:
        return None
    return min(low, high), max(low, high)


def _upper(value):
    return str(value or "").strip().upper()


def _yes(value):
    return _upper(value) in {"YES", "TRUE", "1", "Y"}


def _today_key_time(value):
    text = str(value or "").strip()
    if not text or text in {"-", "nan", "None"}:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return text


def _direction(row):
    action = _upper(_value(row, "Action", default=""))
    trend = _upper(_value(row, "Trend", default=""))
    stage = _upper(_value(row, "Signal Stage", default=""))
    if action == "BUY" or "BULLISH" in trend or "BUY" in stage:
        return "BUY"
    if action == "SELL" or "BEARISH" in trend or "SELL" in stage:
        return "SELL"
    return "WATCH"


def _history_files(history_dir):
    history_dir = Path(history_dir)
    if not history_dir.exists():
        return []
    candidates = []
    for path in history_dir.glob("scanner_*.csv"):
        try:
            candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return [path for _, path in sorted(candidates)[-HISTORY_LOOKBACK_RUNS:]]


def _history_for_stock(stock, history_dir):
    rows = []
    for path in _history_files(history_dir):
        frame = _read_csv(path)
        if frame.empty or "Stock" not in frame.columns:
            continue
        match = frame[frame["Stock"].astype(str).str.upper().eq(stock)]
        if match.empty:
            continue
        row = match.iloc[-1].to_dict()
        row["_history_time"] = datetime.fromtimestamp(path.stat().st_mtime)
        rows.append(row)
    return rows


def _distance(row, direction):
    close = _number(_value(row, "Close", "Stock Close", default=0))
    if close <= 0:
        return 99.0, "-"
    if direction == "BUY":
        level = _number(_value(row, "Day High", default=0))
        if level <= 0:
            return 99.0, "-"
        return max((level - close) / close * 100, 0.0), level
    if direction == "SELL":
        level = _number(_value(row, "Day Low", default=0))
        if level <= 0:
            return 99.0, "-"
        return max((close - level) / close * 100, 0.0), level
    return 99.0, "-"


def _slope(rows, field):
    values = [_number(row.get(field), None) for row in rows if row.get(field) not in ("", None)]
    values = [value for value in values if value is not None]
    if len(values) < 2:
        return 0.0
    return values[-1] - values[0]


def _pressure(row, history):
    direction = _direction(row)
    score = _number(_value(row, "Opportunity Score", default=0))
    rs = _number(_value(row, "Relative Strength", default=0))
    volume = _number(_value(row, "Volume Ratio", default=0))
    distance, _ = _distance(row, direction)
    trend = _upper(_value(row, "Trend", default=""))
    stage = _upper(_value(row, "Signal Stage", default=""))
    close_slope = _slope(history, "Close")
    score_slope = _slope(history, "Opportunity Score")

    pressure = 0
    pressure += min(max(score, 0), 100) * 0.38
    pressure += 18 if ("BULLISH" in trend and direction == "BUY") or ("BEARISH" in trend and direction == "SELL") else 0
    pressure += 12 if rs >= 1.0 and direction == "BUY" else 0
    pressure += 12 if rs <= -1.0 and direction == "SELL" else 0
    pressure += 10 if volume >= 1.0 else 0
    pressure += 8 if volume >= BIG_CANDLE_VOLUME_RATIO else 0
    pressure += 10 if distance <= RETEST_DISTANCE_PERCENT else 0
    pressure += 8 if score_slope > 0 else 0
    pressure += 6 if (close_slope > 0 and direction == "BUY") or (close_slope < 0 and direction == "SELL") else 0
    pressure += 10 if "MOMENTUM" in stage or "PREPARE" in stage else 0
    pressure += 14 if "CONFIRMED" in stage else 0
    return round(min(100, pressure), 1)


def _option_lookup(live_dir):
    frames = []
    for path in (
        Path(live_dir) / "options" / "equity" / "signals.csv",
        Path(live_dir) / "options" / "index" / "signals.csv",
    ):
        frame = _read_csv(path)
        if not frame.empty:
            frames.append(frame)
    if not frames:
        return {}
    combined = pd.concat(frames, ignore_index=True, sort=False)
    lookup = {}
    for _, row in combined.iterrows():
        stock = _upper(_value(row, "Stock", default=""))
        if stock and stock not in lookup:
            lookup[stock] = row.to_dict()
    return lookup


def _final_action(option_row, radar_status):
    if str(radar_status).upper().startswith("CONTINUATION"):
        return radar_status
    if option_row:
        decision = _upper(_value(option_row, "premium_final_decision", default=""))
        if decision:
            return decision
        entry = _upper(_value(option_row, "premium_entry_status", default=""))
        if entry:
            return entry
    if radar_status in {"FRESH BREAKOUT", "READY TO TRIGGER"}:
        return "WAIT FOR PREMIUM CONFIRMATION"
    if radar_status == "WAIT FOR RETEST":
        return "WAIT FOR RETEST"
    if radar_status == "LATE / CHASING":
        return "LATE / CHASING"
    return "WATCH"


def _quick_targets(premium):
    premium = _number(premium, 0)
    if premium <= 0:
        return "-", "-"
    return (
        round(premium * (1 + QUICK_SCALP_TARGET_1_PERCENT / 100), 2),
        round(premium * (1 + QUICK_SCALP_TARGET_2_PERCENT / 100), 2),
    )


def _premium_extension(option_row, premium, ideal):
    current = _number(premium, 0)
    if current <= 0:
        return 0.0
    extensions = []
    zone = _zone(ideal)
    if zone:
        _, high = zone
        if current > high and high > 0:
            extensions.append((current - high) / high * 100)
        elif zone[0] <= current <= high:
            extensions.append(0.0)
    ema8 = _number(_value(option_row or {}, "premium_ema8", default=0), 0)
    if ema8 > 0 and current > ema8:
        extensions.append((current - ema8) / ema8 * 100)
    support = _number(_value(option_row or {}, "premium_support", default=0), 0)
    if support > 0 and current > support:
        extensions.append((current - support) / support * 100)
    move = _number(_value(option_row or {}, "Option Move From Signal %", default=0), 0)
    if move > 0:
        extensions.append(move)
    return max(extensions) if extensions else 0.0


def _momentum_phase(extension):
    if extension >= LATE_MOMENTUM_EXTENSION_PERCENT:
        return "LATE MOMENTUM"
    if extension >= MID_MOMENTUM_EXTENSION_PERCENT:
        return "MID MOMENTUM"
    return "EARLY MOMENTUM"


def _lifecycle(status, final_action, option_row, premium, ideal):
    action = _upper(final_action)
    radar = _upper(status)
    extension = _premium_extension(option_row, premium, ideal)
    phase = _momentum_phase(extension)

    if action in {"CLOSED", "SL HIT", "TARGET 1 HIT", "TARGET 2 HIT"}:
        return "TARGET / SL / TIME EXIT", "LATE", phase, "NONE", "Trade is already terminal."
    if action in LATE_PREMIUM or radar == "LATE / CHASING":
        return "MOVE ALREADY EXTENDED", "LATE", "LATE MOMENTUM", "WAIT FOR NEXT PULLBACK", "Entry is no longer fresh."
    if action == "AVOID" or radar == "BLOCKED BY OPTION GATE":
        return "WATCH", "LATE", phase, "NONE", "Option gate blocks fresh entry."
    if action == "BUY NOW":
        if extension >= LATE_MOMENTUM_EXTENSION_PERCENT:
            return "MOVE ALREADY EXTENDED", "LATE", "LATE MOMENTUM", "WAIT FOR NEXT PULLBACK", "Premium already travelled beyond the 6–7% scalp zone."
        if extension >= PULLBACK_LIKELY_EXTENSION_PERCENT:
            return "PULLBACK_EXPECTED", "GOOD", phase, "BUY_NOW after pullback", "Momentum is valid, but premium is extended; avoid chasing."
        return "BUY_NOW", "EARLY", phase, "ACTIVE after entry", "Premium is near the planned entry area."
    if action in {"WAIT FOR PULLBACK", "WAIT FOR RETEST"} or "PULLBACK" in action:
        return "PULLBACK_EXPECTED", "GOOD", phase, "PULLBACK_ACTIVE", "Wait for premium to retrace into the ideal entry zone."
    if action == "WAIT FOR BREAKOUT":
        return "PREPARING", "GOOD", phase, "BUY_NOW after breakout", "Wait for premium to break resistance/trigger."
    if radar in {"READY TO BREAKOUT", "READY TO TRIGGER"}:
        return "PREPARING", "EARLY", phase, "MOMENTUM", "Momentum is building; final entry is not mature yet."
    if radar == "BUILDING":
        return "PREPARING", "EARLY", phase, "MOMENTUM", "Potential move is forming."
    if "MOMENTUM" in radar:
        return "MOMENTUM", "GOOD", phase, "PULLBACK_EXPECTED", "Move has started; wait for entry structure."
    return "WATCH", "EARLY", phase, "PREPARING", "No actionable entry yet."


def _timing_adjusted_action(final_action, lifecycle_stage):
    action = _upper(final_action)
    stage = _upper(lifecycle_stage)
    if action == "BUY NOW" and stage == "PULLBACK_EXPECTED":
        return "WAIT FOR PULLBACK"
    if action == "BUY NOW" and stage == "MOVE ALREADY EXTENDED":
        return "MOVE ALREADY EXTENDED"
    if action.startswith("CONTINUATION") and stage == "MOVE ALREADY EXTENDED":
        return "MOVE ALREADY EXTENDED"
    if action.startswith("CONTINUATION") and stage == "PULLBACK_EXPECTED":
        return "WAIT FOR PULLBACK"
    return final_action


def _near_premium_entry(option_row):
    if not option_row:
        return False
    if _yes(_value(option_row, "Fresh Entry Possible", default="")):
        return True
    distance = abs(_number(_value(option_row, "Distance From Entry %", default=99), 99))
    if distance <= CONTINUATION_ENTRY_DISTANCE_PERCENT:
        return True
    premium_status = _upper(_value(option_row, "premium_entry_status", default=""))
    if premium_status in {"BUY NOW", "WAIT FOR BREAKOUT"}:
        return True
    note = _upper(_value(option_row, "Journey Note", "premium_decision_reason", default=""))
    return "STILL CLOSE" in note or "NEAR ENTRY" in note


def _continuation_status(direction):
    return "CONTINUATION BUY" if direction == "BUY" else "CONTINUATION SELL"


def _radar_status(row, option_row, pressure, distance):
    direction = _direction(row)
    stage = _upper(_value(row, "Signal Stage", default=""))
    premium_decision = _upper(_value(option_row or {}, "premium_final_decision", default=""))
    premium_status = _upper(_value(option_row or {}, "premium_entry_status", default=""))
    setup_status = _upper(_value(option_row or {}, "Current Setup Status", default=""))

    if (
        ("OLD TRADE" in setup_status or premium_decision == "OLD TRADE / DO NOT FRESH ENTER")
        and pressure >= CONTINUATION_PRESSURE_SCORE
        and _near_premium_entry(option_row)
    ):
        return _continuation_status(direction)
    if "OLD TRADE" in setup_status or premium_decision == "OLD TRADE / DO NOT FRESH ENTER":
        return "LATE / CHASING"
    if (
        premium_decision in LATE_PREMIUM
        and pressure >= CONTINUATION_PRESSURE_SCORE
        and _near_premium_entry(option_row)
    ):
        return _continuation_status(direction)
    if premium_decision in LATE_PREMIUM:
        return "LATE / CHASING"
    if premium_decision == "AVOID":
        return "BLOCKED BY OPTION GATE"
    if premium_decision == "BUY NOW":
        return "BUY NOW"
    if premium_decision == "WAIT FOR BREAKOUT":
        return "READY TO BREAKOUT"
    if premium_decision == "WAIT FOR PULLBACK" or "PULLBACK" in premium_status:
        return "WAIT FOR RETEST"
    if distance > LATE_DISTANCE_PERCENT and pressure >= FRESH_BREAKOUT_PRESSURE_SCORE:
        return "WAIT FOR RETEST"
    if "CONFIRMED" in stage and pressure >= FRESH_BREAKOUT_PRESSURE_SCORE:
        return "FRESH BREAKOUT"
    if pressure >= READY_PRESSURE_SCORE:
        return "READY TO TRIGGER"
    if "MOMENTUM" in stage or "PREPARE" in stage:
        return "BUILDING"
    return "WATCH"


def _evidence(row, history, direction, distance):
    parts = []
    trend = _value(row, "Trend", default="-")
    score = _value(row, "Opportunity Score", default="-")
    volume = _number(_value(row, "Volume Ratio", default=0))
    rs = _number(_value(row, "Relative Strength", default=0))
    score_slope = _slope(history, "Opportunity Score")
    close_slope = _slope(history, "Close")
    parts.append(f"{trend}; score {score}")
    if score_slope > 0:
        parts.append("score improving")
    if (close_slope > 0 and direction == "BUY") or (close_slope < 0 and direction == "SELL"):
        parts.append("price moving in direction")
    if volume >= 1:
        parts.append(f"volume {volume:.1f}x")
    if (rs >= 1 and direction == "BUY") or (rs <= -1 and direction == "SELL"):
        parts.append("relative strength aligned")
    if distance <= RETEST_DISTANCE_PERCENT:
        parts.append("near trigger level")
    return "; ".join(parts)


def _record(row, history, option_row):
    stock = _upper(_value(row, "Stock", default=""))
    direction = _direction(row)
    distance, trigger = _distance(row, direction)
    pressure = _pressure(row, history)
    status = _radar_status(row, option_row, pressure, distance)
    final_action = _final_action(option_row, status)
    option = _value(option_row or {}, "Option Symbol", "Suggested Option", default="-")
    premium = _value(option_row or {}, "premium_current", "LTP", default="-")
    ideal = _value(option_row or {}, "premium_ideal_entry_zone", default="-")
    lifecycle_stage, trade_quality, phase, next_stage, lifecycle_reason = _lifecycle(
        status, final_action, option_row, premium, ideal
    )
    final_action = _timing_adjusted_action(final_action, lifecycle_stage)
    quick_t1, quick_t2 = _quick_targets(premium)
    note = _value(option_row or {}, "premium_decision_reason", default="")
    if final_action == "MOVE ALREADY EXTENDED":
        note = "Move already covered the quick 6–7% zone. Wait for next pullback/re-entry."
    elif final_action == "WAIT FOR PULLBACK" and lifecycle_stage == "PULLBACK_EXPECTED":
        note = "Momentum exists, but premium is extended. Wait for pullback before entry."
    if status.startswith("CONTINUATION") and final_action not in {
        "MOVE ALREADY EXTENDED", "WAIT FOR PULLBACK",
    }:
        note = (
            "Ideal first entry was missed, but pressure is still strong and "
            "premium remains near a valid continuation zone. Treat as active "
            "only while premium holds the shown zone."
        )
    elif not note or note == "-":
        if status in {"READY TO TRIGGER", "READY TO BREAKOUT"}:
            note = "Pressure is building before full momentum; wait for premium trigger."
        elif status == "FRESH BREAKOUT":
            note = "Fresh breakout setup; valid only if premium is near entry zone."
        elif status == "WAIT FOR RETEST":
            note = "Move is extended; wait for premium pullback/retest."
        else:
            note = "No clean early edge yet."
    return {
        "Stock": stock,
        "Sector": _value(row, "Sector"),
        "Direction": direction,
        "Radar Status": status,
        "Final Action": final_action,
        "Signal Stage": _value(row, "Signal Stage"),
        "Option": option,
        "Premium": premium,
        "Ideal Entry": ideal,
        "Pressure Score": pressure,
        "Evidence": _evidence(row, history, direction, distance),
        "Trigger Level": trigger,
        "Distance %": round(distance, 2) if distance != 99.0 else "-",
        "Signal Time": _value(row, "Signal Created Time"),
        "Last Updated Time": _value(row, "Last Updated Time"),
        "Current Stage": lifecycle_stage,
        "Momentum Phase": phase,
        "Trade Quality": trade_quality,
        "Expected Next Stage": next_stage,
        "Lifecycle Reason": lifecycle_reason,
        "Quick T1": quick_t1,
        "Quick T2": quick_t2,
        "Trader Note": note,
    }


def _momentum_id(row):
    stock = _upper(_value(row, "Stock", default=""))
    direction = _upper(_value(row, "Direction", default=""))
    option = _upper(_value(row, "Option", default=""))
    if not option or option == "-":
        option = "NO_OPTION"
    created = str(_today_key_time(_value(row, "Signal Time", default=""))).replace(" ", "_")
    return f"MOM_{stock}_{direction}_{option}_{created}"


def _load_locked(path=LOCKED_MOMENTUM_FILE):
    frame = _read_csv(path)
    if frame.empty:
        return pd.DataFrame(columns=list(LOCKED_COLUMNS))
    for column in LOCKED_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    return frame[list(LOCKED_COLUMNS)].copy()


def _locked_path_for_live_dir(live_dir):
    live_dir = Path(live_dir)
    try:
        project_root = live_dir.parents[1]
    except IndexError:
        project_root = Path.cwd()
    return project_root / "pre_momentum" / "state" / LOCKED_MOMENTUM_FILE.name


def _journey_status(current_radar, current_action, original_radar):
    radar = _upper(current_radar)
    action = _upper(current_action)
    original = _upper(original_radar)
    if action in {"CLOSED", "SL HIT", "TARGET 1 HIT", "TARGET 2 HIT"}:
        return action
    if action == "MOVE ALREADY EXTENDED":
        return "LATE / MISSED"
    if action in LATE_PREMIUM or radar == "LATE / CHASING":
        return "LATE / MISSED"
    if original.startswith("CONTINUATION") or original in {"BUY NOW", "FRESH BREAKOUT"}:
        return "IN PROGRESS"
    if radar in TERMINAL_RADAR:
        return "BLOCKED NOW"
    if original in {"READY TO BREAKOUT", "READY TO TRIGGER", "WAIT FOR RETEST"}:
        return "WAITING FOR TRIGGER"
    if original == "BUILDING":
        return "BUILDING"
    return "WATCH"


def _journey_note(current_radar, current_action, original_action):
    status = _journey_status(current_radar, current_action, original_action)
    if status == "LATE / MISSED":
        return "Original opportunity is no longer fresh; wait for next pullback/re-entry."
    if _upper(original_action).startswith("CONTINUATION"):
        return "Continuation momentum is locked; monitor option premium to target/SL, not fresh scanner relabels."
    if status == "IN PROGRESS":
        return "Original momentum signal is locked; monitor option premium journey."
    if status == "WAITING FOR TRIGGER":
        return "Original preparation signal is locked; wait for premium trigger."
    if status == "BLOCKED NOW":
        return "Momentum existed, but current option gate is blocking fresh entry."
    return "Momentum event is locked; current row only updates status."


def _locked_from_row(row):
    return {
        "Momentum ID": _momentum_id(row),
        "Stock": _value(row, "Stock"),
        "Sector": _value(row, "Sector"),
        "Direction": _value(row, "Direction"),
        "Original Radar Status": _value(row, "Radar Status"),
        "Original Final Action": _value(row, "Final Action"),
        "Original Signal Stage": _value(row, "Signal Stage"),
        "Original Option": _value(row, "Option"),
        "Original Premium": _value(row, "Premium"),
        "Original Ideal Entry": _value(row, "Ideal Entry"),
        "Momentum Created Time": _today_key_time(_value(row, "Signal Time")),
        "Trigger Level": _value(row, "Trigger Level"),
        "Original Distance %": _value(row, "Distance %"),
        "Original Pressure Score": _value(row, "Pressure Score"),
        "Original Evidence": _value(row, "Evidence"),
        "Original Trader Note": _value(row, "Trader Note"),
        "Original Current Stage": _value(row, "Current Stage"),
        "Original Momentum Phase": _value(row, "Momentum Phase"),
        "Original Trade Quality": _value(row, "Trade Quality"),
        "Original Expected Next Stage": _value(row, "Expected Next Stage"),
        "Original Lifecycle Reason": _value(row, "Lifecycle Reason"),
        "Original Quick T1": _value(row, "Quick T1"),
        "Original Quick T2": _value(row, "Quick T2"),
        "Current Radar Status": _value(row, "Radar Status"),
        "Current Final Action": _value(row, "Final Action"),
        "Current Signal Stage": _value(row, "Signal Stage"),
        "Current Option": _value(row, "Option"),
        "Current Premium": _value(row, "Premium"),
        "Current Ideal Entry": _value(row, "Ideal Entry"),
        "Current Pressure Score": _value(row, "Pressure Score"),
        "Current Distance %": _value(row, "Distance %"),
        "Current Stage": _value(row, "Current Stage"),
        "Current Momentum Phase": _value(row, "Momentum Phase"),
        "Current Trade Quality": _value(row, "Trade Quality"),
        "Current Expected Next Stage": _value(row, "Expected Next Stage"),
        "Current Lifecycle Reason": _value(row, "Lifecycle Reason"),
        "Current Quick T1": _value(row, "Quick T1"),
        "Current Quick T2": _value(row, "Quick T2"),
        "Momentum Status": _journey_status(
            _value(row, "Radar Status"), _value(row, "Final Action"),
            _value(row, "Radar Status"),
        ),
        "Journey Note": _journey_note(
            _value(row, "Radar Status"), _value(row, "Final Action"),
            _value(row, "Radar Status"),
        ),
        "Last Updated Time": _today_key_time(_value(row, "Last Updated Time")),
    }


def _update_locked_record(locked_row, current_row):
    locked = locked_row.copy()
    locked["Current Radar Status"] = _value(current_row, "Radar Status")
    locked["Current Final Action"] = _value(current_row, "Final Action")
    locked["Current Signal Stage"] = _value(current_row, "Signal Stage")
    locked["Current Option"] = _value(current_row, "Option")
    locked["Current Premium"] = _value(current_row, "Premium")
    locked["Current Ideal Entry"] = _value(current_row, "Ideal Entry")
    locked["Current Pressure Score"] = _value(current_row, "Pressure Score")
    locked["Current Distance %"] = _value(current_row, "Distance %")
    locked["Current Stage"] = _value(current_row, "Current Stage")
    locked["Current Momentum Phase"] = _value(current_row, "Momentum Phase")
    locked["Current Trade Quality"] = _value(current_row, "Trade Quality")
    locked["Current Expected Next Stage"] = _value(current_row, "Expected Next Stage")
    locked["Current Lifecycle Reason"] = _value(current_row, "Lifecycle Reason")
    locked["Current Quick T1"] = _value(current_row, "Quick T1")
    locked["Current Quick T2"] = _value(current_row, "Quick T2")
    locked["Momentum Status"] = _journey_status(
        locked["Current Radar Status"],
        locked["Current Final Action"],
        locked.get("Original Radar Status", ""),
    )
    locked["Journey Note"] = _journey_note(
        locked["Current Radar Status"],
        locked["Current Final Action"],
        locked.get("Original Final Action", ""),
    )
    locked["Last Updated Time"] = _today_key_time(_value(current_row, "Last Updated Time"))
    return locked


def _apply_locked_state(frame, path=LOCKED_MOMENTUM_FILE):
    locked = _load_locked(path)
    if frame.empty:
        return locked, frame

    locked_by_id = {
        str(row.get("Momentum ID", "")): row.to_dict()
        for _, row in locked.iterrows()
        if str(row.get("Momentum ID", "")).strip()
    }

    output_rows = []
    for _, row in frame.iterrows():
        row_dict = row.to_dict()
        radar = _upper(_value(row_dict, "Radar Status", default=""))
        if radar not in LOCKABLE_RADAR and _momentum_id(row_dict) not in locked_by_id:
            output_rows.append(row_dict)
            continue
        momentum_id = _momentum_id(row_dict)
        if momentum_id in locked_by_id:
            locked_row = _update_locked_record(locked_by_id[momentum_id], row_dict)
        else:
            locked_row = _locked_from_row(row_dict)
        locked_by_id[momentum_id] = locked_row
        output_rows.append({**row_dict, **locked_row})

    locked_frame = pd.DataFrame(locked_by_id.values(), columns=list(LOCKED_COLUMNS))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    locked_frame.to_csv(path, index=False)

    output = pd.DataFrame(output_rows)
    for column in LOCKED_COLUMNS:
        if column not in output.columns:
            output[column] = ""
    return locked_frame, output


def build_pre_momentum(live_dir=LIVE_DIR, history_dir=HISTORY_DIR):
    live_dir = Path(live_dir)
    scanner = _read_csv(live_dir / "scanner.csv")
    if scanner.empty or "Stock" not in scanner.columns:
        return pd.DataFrame(columns=list(CSV_COLUMNS) + list(LOCKED_COLUMNS))
    options = _option_lookup(live_dir)
    records = []
    for _, row in scanner.iterrows():
        stock = _upper(_value(row, "Stock", default=""))
        if not stock:
            continue
        stage = _upper(_value(row, "Signal Stage", default=""))
        action = _upper(_value(row, "Action", default=""))
        if stage == "AVOID" and action == "AVOID":
            continue
        history = _history_for_stock(stock, history_dir)
        records.append(_record(row.to_dict(), history, options.get(stock)))
    frame = pd.DataFrame(records, columns=list(CSV_COLUMNS))
    if frame.empty:
        return frame
    priority = {
        "BUY NOW": 6,
        "CONTINUATION BUY": 5,
        "CONTINUATION SELL": 5,
        "FRESH BREAKOUT": 5,
        "READY TO BREAKOUT": 4,
        "READY TO TRIGGER": 3,
        "WAIT FOR RETEST": 2,
        "BUILDING": 1,
        "WATCH": 0,
        "LATE / CHASING": -1,
        "BLOCKED BY OPTION GATE": -2,
    }
    frame["_priority"] = frame["Radar Status"].map(priority).fillna(0)
    frame = frame.sort_values(
        ["_priority", "Pressure Score"], ascending=False
    ).drop(columns=["_priority"])
    _, frame = _apply_locked_state(
        frame.reset_index(drop=True),
        _locked_path_for_live_dir(live_dir),
    )
    return frame.reset_index(drop=True)


def _table_rows(frame):
    for _, row in frame.iterrows():
        yield (
            row["Stock"], row["Sector"], row["Direction"],
            _value(row, "Current Stage", "Original Current Stage"),
            _value(row, "Trade Quality", "Original Trade Quality"),
            _value(row, "Momentum Phase", "Original Momentum Phase"),
            _value(row, "Original Radar Status", "Radar Status"),
            _value(row, "Original Final Action", "Final Action"),
            _value(row, "Current Final Action", "Final Action"),
            _value(row, "Expected Next Stage", "Current Expected Next Stage"),
            _value(row, "Momentum Created Time", "Signal Time"),
            _value(row, "Original Option", "Option"),
            _value(row, "Original Premium", "Premium"),
            _value(row, "Original Ideal Entry", "Ideal Entry"),
            _value(row, "Current Premium", "Premium"),
            _value(row, "Quick T1", "Current Quick T1"),
            _value(row, "Quick T2", "Current Quick T2"),
            _value(row, "Momentum Status", default="WATCH"),
            short_text(_value(row, "Journey Note", "Trader Note"), 54),
        )


def write_pre_momentum_report(live_dir=LIVE_DIR, history_dir=HISTORY_DIR):
    frame = build_pre_momentum(live_dir=live_dir, history_dir=history_dir)
    live_dir = Path(live_dir)
    text_file = live_dir / TEXT_FILE.name
    csv_file = live_dir / CSV_FILE.name
    text_file.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(csv_file, index=False)

    with text_file.open("w", encoding="utf-8") as file:
        file.write("PRE-MOMENTUM RADAR\n")
        file.write("=" * 100 + "\n")
        file.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        file.write(
            "Purpose: catch BUY/SELL pressure before the full move. "
            "Scanner logic is unchanged; premium entry remains final.\n\n"
        )
        file.write("LOCKED MOMENTUM SIGNALS — FIXED TIME / FIXED ORIGINAL VIEW\n")
        file.write(
            "Original momentum/action/option never changes. Current premium/status can update.\n\n"
        )
        locked = frame[
            frame.get("Momentum ID", pd.Series("", index=frame.index)).astype(str).ne("")
        ] if not frame.empty else frame
        write_table(
            file,
            _table_rows(locked.head(18)),
            (
                "Stock", "Sector", "Side", "Current Stage", "Quality",
                "Momentum Phase", "Original Radar", "Original Action",
                "Current Action", "Next Stage", "Signal Time", "Option",
                "Orig Premium", "Orig Entry", "Current Premium", "Quick T1",
                "Quick T2", "Status", "Journey",
            ),
        )

        file.write("FRESH / WAITING MOMENTUM — CURRENT RUN\n")
        ready_statuses = [
            "BUY NOW", "CONTINUATION BUY", "CONTINUATION SELL",
            "FRESH BREAKOUT", "READY TO BREAKOUT", "READY TO TRIGGER",
        ]
        ready = frame[
            frame["Radar Status"].isin(ready_statuses)
        ] if not frame.empty else frame
        write_table(
            file,
            _table_rows(ready.head(12)),
            (
                "Stock", "Sector", "Side", "Current Stage", "Quality",
                "Momentum Phase", "Original Radar", "Original Action",
                "Current Action", "Next Stage", "Signal Time", "Option",
                "Orig Premium", "Orig Entry", "Current Premium", "Quick T1",
                "Quick T2", "Status", "Journey",
            ),
        )

        file.write("MOMENTUM IN PROGRESS / BUILDING\n")
        progress = frame[
            frame.get("Momentum Status", pd.Series("", index=frame.index)).astype(str).str.upper().isin(
                {"IN PROGRESS", "WAITING FOR TRIGGER", "BUILDING"}
            )
        ] if not frame.empty else frame
        write_table(
            file,
            _table_rows(progress.head(12)),
            (
                "Stock", "Sector", "Side", "Current Stage", "Quality",
                "Momentum Phase", "Original Radar", "Original Action",
                "Current Action", "Next Stage", "Signal Time", "Option",
                "Orig Premium", "Orig Entry", "Current Premium", "Quick T1",
                "Quick T2", "Status", "Journey",
            ),
        )

        file.write("BLOCKED / NOT ACTIONABLE NOW\n")
        blocked = frame[
            frame["Radar Status"].isin(["BLOCKED BY OPTION GATE"])
        ] if not frame.empty else frame
        write_table(
            file,
            _table_rows(blocked.head(12)),
            (
                "Stock", "Sector", "Side", "Current Stage", "Quality",
                "Momentum Phase", "Original Radar", "Original Action",
                "Current Action", "Next Stage", "Signal Time", "Option",
                "Orig Premium", "Orig Entry", "Current Premium", "Quick T1",
                "Quick T2", "Status", "Journey",
            ),
        )

        file.write("LATE / MISSED / WATCH\n")
        late = frame[
            frame["Radar Status"].isin(["LATE / CHASING", "WATCH"])
        ] if not frame.empty else frame
        write_table(
            file,
            _table_rows(late.head(12)),
            (
                "Stock", "Sector", "Side", "Current Stage", "Quality",
                "Momentum Phase", "Original Radar", "Original Action",
                "Current Action", "Next Stage", "Signal Time", "Option",
                "Orig Premium", "Orig Entry", "Current Premium", "Quick T1",
                "Quick T2", "Status", "Journey",
            ),
        )
    return text_file, csv_file
