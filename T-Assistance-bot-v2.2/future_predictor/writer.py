"""One-file deterministic predictor for live intraday decisions.

This module does not calculate new scanner/option/strategy signals.  It only
combines already-generated outputs into a clean "what should I watch now?"
view.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from reports.table_formatter import short_text, write_table


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = PROJECT_ROOT / "output" / "live"
TEXT_FILE = LIVE_DIR / "PREDICTOR.txt"
CSV_FILE = LIVE_DIR / "PREDICTOR.csv"

ACTION_NOW = {"BUY NOW"}
WAIT_ACTIONS = {
    "WAIT FOR BREAKOUT", "WAIT FOR PULLBACK", "WAIT FOR RETEST",
    "WAIT FOR PREMIUM CONFIRMATION",
}
ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
STRATEGY_SIGNAL_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
STRATEGY_WATCH_STATUSES = {
    "PRE-BREAKOUT WATCH", "WAITING FOR BREAKOUT", "WAITING FOR RETEST",
    "WAITING FOR EMA8 HOLD", "WAITING FOR SUPPORT", "WAITING FOR EMA8 CROSS",
    "REVERSAL WATCH",
}
MARKET_OPEN = datetime.strptime("09:15", "%H:%M").time()
MARKET_CLOSE = datetime.strptime("15:30", "%H:%M").time()
QUICK_T1_PCT = 6.0
QUICK_T2_PCT = 7.0


def _read(path):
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


def _upper(value):
    return str(value or "").strip().upper()


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _quick_targets(entry):
    entry = _number(entry, 0)
    if entry <= 0:
        return "-", "-"
    return round(entry * (1 + QUICK_T1_PCT / 100), 2), round(entry * (1 + QUICK_T2_PCT / 100), 2)


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime().replace(tzinfo=None)


def _is_today(value, now):
    stamp = _timestamp(value)
    return bool(stamp and stamp.date() == now.date())


def _option_frames(live_dir):
    frames = []
    for path in (
        live_dir / "options" / "equity" / "signals.csv",
        live_dir / "options" / "index" / "signals.csv",
    ):
        frame = _read(path)
        if not frame.empty:
            frames.append(frame)
    return pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()


def _strategy_frame(live_dir):
    frame = _read(live_dir / "strategies" / "strategy_history.csv")
    if frame.empty or "Generated At" not in frame.columns:
        return frame
    generated = pd.to_datetime(frame["Generated At"], errors="coerce")
    if generated.dropna().empty:
        return frame
    latest = generated.max()
    return frame[generated.eq(latest)].copy()


def _movement_frame(project_root):
    return _read(project_root / "intelligence" / "state" / "movement_latest.csv")


def _pre_momentum_frame(live_dir):
    return _read(live_dir / "PRE_MOMENTUM.csv")


def _option_lookup(options):
    lookup = {}
    if options.empty:
        return lookup
    for _, row in options.iterrows():
        stock = _upper(_value(row, "Stock", default=""))
        option = _upper(_value(row, "Option Symbol", "Suggested Option", default=""))
        if stock:
            lookup.setdefault(stock, row.to_dict())
        if option and option != "-":
            lookup.setdefault(option, row.to_dict())
    return lookup


def _final_action(row):
    decision = _upper(_value(row, "premium_final_decision", default=""))
    if decision:
        return decision
    status = _upper(_value(row, "premium_entry_status", default=""))
    return status or "WATCH"


def _decision_bucket(action, status=""):
    action = _upper(action)
    status = _upper(status)
    if action == "MARKET CLOSED / REVIEW":
        return "WATCH"
    if status in ACTIVE_STATUSES:
        return "IN PROGRESS"
    if action.startswith("CONTINUATION"):
        return "ENTER NOW"
    if action in ACTION_NOW:
        return "ENTER NOW"
    if action in WAIT_ACTIONS or "WAIT" in action or "READY" in action:
        return "READY / WAIT FOR TRIGGER"
    if (
        "LATE" in action or "OLD" in action or "EXPIRED" in action
        or "CLOSED" in action or "MOVE ALREADY EXTENDED" in action
    ):
        return "EXPIRED / OLD / MISSED"
    if "AVOID" in action or "DATA" in action:
        return "AVOID"
    return "WATCH"


def _entry_action(action):
    action = _upper(action)
    return action in ACTION_NOW or action.startswith("CONTINUATION")


def _side_from_action(action, option_type=""):
    action = _upper(action)
    option_type = _upper(option_type)
    if option_type == "CE":
        return "CE / BULLISH"
    if option_type == "PE":
        return "PE / BEARISH"
    if action == "BUY":
        return "CE / BULLISH"
    if action == "SELL":
        return "PE / BEARISH"
    return "WATCH"


def _market_open(now):
    return now.weekday() < 5 and MARKET_OPEN <= now.time() <= MARKET_CLOSE


def _market_rows(movement):
    rows = []
    for _, row in movement.iterrows():
        outlook = _upper(_value(row, "Outlook", default=""))
        score = _number(_value(row, "Movement Score", default=0))
        evidence = _upper(_value(row, "Evidence", default=""))
        side = "PE / BEARISH" if outlook == "BEARISH" else "CE / BULLISH" if outlook == "BULLISH" else "WATCH"
        if outlook in {"BULLISH", "BEARISH"} and evidence == "HIGH" and abs(score) >= 60:
            decision = f"{outlook} EXPANSION BUILDING"
            bucket = "READY / WAIT FOR TRIGGER"
        elif outlook in {"BULLISH", "BEARISH"} and abs(score) >= 35:
            decision = f"{outlook} LEAN"
            bucket = "WATCH"
        else:
            decision = "NO CLEAN INDEX EDGE"
            bucket = "WATCH"
        rows.append({
            "Source": "INDEX MOMENTUM",
            "Name": _value(row, "Index"),
            "Side": side,
            "Decision": decision,
            "Bucket": bucket,
            "Lifecycle": "PREPARING" if bucket != "WATCH" else "WATCH",
            "Quality": "GOOD" if bucket != "WATCH" else "EARLY",
            "Next Stage": "BUY_NOW after premium trigger" if bucket != "WATCH" else "PREPARING",
            "Option": "-",
            "Premium": "-",
            "Trigger": "-",
            "Entry": "-",
            "SL": "-",
            "T1": "-",
            "T2": "-",
            "Signal Time": _value(row, "Data Time"),
            "Status": _value(row, "Confirmation"),
            "Reason": (
                f"Score {score:g}; breadth {_value(row, 'Breadth Up')}/{_value(row, 'Breadth Down')}; "
                f"OI {_value(row, 'OI View')}"
            ),
        })
    return rows


def _option_rows(options, now):
    rows = []
    for _, row in options.iterrows():
        action = _final_action(row)
        signal_time = _value(row, "premium_signal_time", "Signal Created Time")
        status = _upper(_value(row, "Trade Status", "Status", default=""))
        if not _is_today(signal_time, now) and status in ACTIVE_STATUSES:
            action = "EXPIRED / OLD TRADE"
            status = "EXPIRED / OLD TRADE"
        elif action in ACTION_NOW and not _market_open(now):
            action = "MARKET CLOSED / REVIEW"
            status = "REVIEW ONLY"
        premium = _value(row, "premium_current", "LTP")
        quick_t1, quick_t2 = _quick_targets(_value(row, "Option Entry", "Entry", default=premium))
        rows.append({
            "Source": "OPTION SIGNAL",
            "Name": _value(row, "Stock"),
            "Side": _side_from_action(_value(row, "Action", "Stock Action"), _value(row, "CE/PE", "Option Type")),
            "Decision": action,
            "Bucket": _decision_bucket(action, status),
            "Lifecycle": _value(row, "signal_lifecycle_stage", default="-"),
            "Quality": _value(row, "signal_trade_quality", default="-"),
            "Next Stage": _value(row, "signal_expected_next_stage", default="-"),
            "Option": _value(row, "Option Symbol", "Suggested Option"),
            "Premium": premium,
            "Trigger": _value(row, "premium_entry_status", "premium_entry_trigger"),
            "Entry": _value(row, "premium_ideal_entry_zone", "Option Entry", "Entry"),
            "SL": _value(row, "Option SL", "SL"),
            "T1": quick_t1,
            "T2": quick_t2,
            "Signal Time": signal_time,
            "Status": status or _value(row, "Current Setup Status"),
            "Reason": _value(row, "premium_decision_reason", "Reason"),
        })
    return rows


def _pre_momentum_rows(radar, option_lookup, now):
    rows = []
    for _, row in radar.iterrows():
        stock = _upper(_value(row, "Stock", default=""))
        option = _value(row, "Original Option", "Option")
        option_row = option_lookup.get(_upper(option), option_lookup.get(stock, {}))
        action = _value(row, "Current Final Action", "Final Action", "Original Final Action")
        status = _value(row, "Momentum Status", "Radar Status")
        if _entry_action(action) and not _market_open(now):
            action = "MARKET CLOSED / REVIEW"
            status = "REVIEW ONLY"
        rows.append({
            "Source": "LOCKED MOMENTUM",
            "Name": _value(row, "Stock"),
            "Side": "CE / BULLISH" if _upper(_value(row, "Direction")) == "BUY" else "PE / BEARISH",
            "Decision": action,
            "Bucket": _decision_bucket(action, status),
            "Lifecycle": _value(row, "Current Stage", "Original Current Stage", default="-"),
            "Quality": _value(row, "Current Trade Quality", "Original Trade Quality", default="-"),
            "Next Stage": _value(row, "Current Expected Next Stage", "Original Expected Next Stage", default="-"),
            "Option": option,
            "Premium": _value(row, "Current Premium", "Premium"),
            "Trigger": _value(row, "Current Stage", "Original Radar Status", "Radar Status"),
            "Entry": _value(row, "Original Ideal Entry", "Ideal Entry"),
            "SL": _value(option_row, "Option SL", "SL"),
            "T1": _value(row, "Current Quick T1", "Quick T1", default=_value(option_row, "Option Target 1", "Target")),
            "T2": _value(row, "Current Quick T2", "Quick T2", default=_value(option_row, "Option Target 2", "Target 2")),
            "Signal Time": _value(row, "Momentum Created Time", "Signal Time"),
            "Status": status,
            "Reason": _value(row, "Journey Note", "Trader Note", "Evidence"),
        })
    return rows


def _strategy_rows(strategies, now):
    rows = []
    if strategies.empty:
        return rows
    if "Generated At" in strategies.columns:
        strategies = strategies[
            strategies["Generated At"].apply(lambda value: _is_today(value, now))
        ].copy()
    for _, row in strategies.iterrows():
        status = _upper(_value(row, "Status", default=""))
        if status not in STRATEGY_SIGNAL_STATUSES | STRATEGY_WATCH_STATUSES:
            continue
        action = "TRIGGERED" if status in STRATEGY_SIGNAL_STATUSES else _value(row, "Status")
        bucket = "IN PROGRESS" if status in STRATEGY_SIGNAL_STATUSES else "READY / WAIT FOR TRIGGER"
        if not _market_open(now) and bucket != "IN PROGRESS":
            action = "MARKET CLOSED / REVIEW"
            bucket = "WATCH"
        rows.append({
            "Source": "STRATEGY",
            "Name": _value(row, "Strategy Name"),
            "Side": _side_from_action("BUY", _value(row, "Option Type")),
            "Decision": action,
            "Bucket": bucket,
            "Lifecycle": "ACTIVE" if bucket == "IN PROGRESS" else "PREPARING",
            "Quality": "GOOD",
            "Next Stage": "TARGET / SL / TIME EXIT" if bucket == "IN PROGRESS" else "BUY_NOW after trigger",
            "Option": _value(row, "Option"),
            "Premium": _value(row, "Current Premium"),
            "Trigger": _value(row, "Zone"),
            "Entry": _value(row, "Entry"),
            "SL": _value(row, "Stop Loss"),
            "T1": _value(row, "Target 1"),
            "T2": _value(row, "Target 2"),
            "Signal Time": _value(row, "Signal Time", "Trigger Candle Time", "Generated At"),
            "Status": _value(row, "Status"),
            "Reason": _value(row, "Reason"),
        })
    return rows


def _rank_rows(rows):
    priorities = {
        "ENTER NOW": 5,
        "IN PROGRESS": 4,
        "READY / WAIT FOR TRIGGER": 3,
        "WATCH": 2,
        "AVOID": 1,
        "EXPIRED / OLD / MISSED": 0,
    }
    return sorted(rows, key=lambda row: priorities.get(row["Bucket"], 0), reverse=True)


def _table_rows(rows):
    for row in rows:
        yield (
            row["Source"], row["Name"], row["Side"], row["Decision"],
            row.get("Lifecycle", "-"), row.get("Quality", "-"),
            row.get("Next Stage", "-"),
            row["Option"], row["Premium"], row["Trigger"], row["Entry"],
            row["SL"], row["T1"], row["T2"], row["Signal Time"],
            row["Status"], short_text(row["Reason"], 58),
        )


def write_predictor_report(live_dir=LIVE_DIR, now=None):
    live_dir = Path(live_dir)
    project_root = live_dir.parents[1]
    now = (now or datetime.now()).replace(tzinfo=None)
    text_file = live_dir / TEXT_FILE.name
    csv_file = live_dir / CSV_FILE.name

    options = _option_frames(live_dir)
    option_lookup = _option_lookup(options)
    movement = _movement_frame(project_root)
    radar = _pre_momentum_frame(live_dir)
    strategies = _strategy_frame(live_dir)

    rows = []
    rows.extend(_market_rows(movement))
    rows.extend(_option_rows(options, now))
    rows.extend(_pre_momentum_rows(radar, option_lookup, now))
    rows.extend(_strategy_rows(strategies, now))
    rows = _rank_rows(rows)

    frame = pd.DataFrame(rows)
    text_file.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(csv_file, index=False)

    with text_file.open("w", encoding="utf-8") as file:
        file.write("TRADING ASSISTANT — FUTURE PREDICTOR\n")
        file.write("=" * 120 + "\n")
        file.write(f"Generated: {now.strftime('%Y-%m-%d %H:%M:%S')}\n")
        file.write(
            "Rule-based decision board. Scanner/options/strategies remain source of truth; "
            "this file only combines them.\n\n"
        )
        sections = (
            ("ENTER NOW", "Fresh entries near valid premium zone"),
            ("READY / WAIT FOR TRIGGER", "Be ready; enter only if trigger/level breaks"),
            ("IN PROGRESS", "Already triggered; monitor journey to target/SL"),
            ("WATCH", "Context exists but not enough for entry"),
            ("AVOID", "Blocked by data/option gate"),
            ("EXPIRED / OLD / MISSED", "Do not fresh-enter these old/late signals"),
        )
        for bucket, note in sections:
            file.write(f"{bucket}\n")
            file.write(f"{note}\n\n")
            section_rows = [row for row in rows if row["Bucket"] == bucket]
            write_table(
                file,
                _table_rows(section_rows[:18]),
                ("Source", "Stock/Index/Strategy", "Side", "Decision",
                 "Lifecycle", "Quality", "Next Stage", "Option", "Premium", "Trigger",
                 "Entry/Zone", "SL", "T1", "T2", "Signal Time", "Status",
                 "Reason"),
            )
    return text_file, csv_file
