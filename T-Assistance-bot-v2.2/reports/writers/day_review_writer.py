"""Evaluate current-day signals using locked origin and latest generated prices."""

from pathlib import Path

import pandas as pd

from option_engine.option_config import SIGNAL_TIMELINE_FILE
from option_engine.trade_tracker import load_trade_state
from reports.table_formatter import short_text, write_table
from scanner.signal_normalizer import load_registry


LIVE_DIR = Path("output/live")
TEXT_FILE = LIVE_DIR / "day_review.txt"
CSV_FILE = LIVE_DIR / "day_review.csv"
SCANNER_FILE = LIVE_DIR / "scanner.csv"
OUTPUT_COLUMNS = (
    "Signal Time", "Stock", "Stage", "Action", "Entry", "Current",
    "Move %", "Result", "Comment", "Trade Status", "Momentum Confirmed",
)
TABLE_COLUMNS = OUTPUT_COLUMNS[:9]


def _read(path):
    if not Path(path).exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except (pd.errors.EmptyDataError, OSError):
        return pd.DataFrame()


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _move(entry, current, action):
    if entry is None or current is None or entry <= 0:
        return 0.0
    raw = ((current - entry) / entry) * 100
    return round(raw if str(action).upper() == "BUY" else -raw, 2)


def _result(stage, status, move, momentum_confirmed):
    if status in ("TARGET 1 HIT", "TARGET 2 HIT"):
        return "WORKED"
    if status == "SL HIT":
        return "FAILED"
    if status == "INVALIDATED":
        return "FAILED"
    if stage == "LATE ENTRY":
        return "LATE"
    if "MOMENTUM" in stage or stage.startswith("PREPARE") or stage == "WATCH":
        if move >= 1.0 and not momentum_confirmed:
            return "MISSED"
        return "NO FOLLOW THROUGH" if abs(move) < 0.15 else "STILL RUNNING"
    if stage.startswith("CONFIRMED"):
        if move >= 0.50:
            return "WORKED"
        if move <= -0.50:
            return "FAILED"
    if abs(move) < 0.15:
        return "NO FOLLOW THROUGH"
    return "STILL RUNNING"


def _timeline_transitions():
    timeline = _read(SIGNAL_TIMELINE_FILE)
    transitions = set()
    if timeline.empty:
        return transitions
    for stock, rows in timeline.groupby("Stock"):
        events = " ".join(rows["Event"].fillna("").astype(str)).upper()
        if "MOMENTUM" in events and "CONFIRMED" in events:
            transitions.add(str(stock).upper())
    return transitions


def _comment(result, status, momentum_confirmed):
    if status == "SL HIT":
        return "Original locked stop loss was hit"
    if status == "INVALIDATED":
        return "Current scanner direction reversed; original trade was invalidated"
    if status in ("TARGET 1 HIT", "TARGET 2 HIT"):
        return f"Original locked {status.lower()}"
    if momentum_confirmed:
        return "Momentum progressed to confirmed"
    return {
        "WORKED": "Moved in the signal direction",
        "FAILED": "Moved against the signal direction",
        "LATE": "Move exceeded the configured timing threshold",
        "MISSED": "Momentum moved strongly before confirmation",
        "NO FOLLOW THROUGH": "Signal has not developed yet",
        "STILL RUNNING": "Direction remains unresolved",
    }[result]


def _records():
    scanner = _read(SCANNER_FILE)
    registry = load_registry()
    trades = load_trade_state()
    transitions = _timeline_transitions()
    records = []
    seen = set()

    registry_by_symbol = {
        str(row["symbol"]).upper(): row for _, row in registry.iterrows()
    } if not registry.empty else {}
    latest_trade = {}
    if not trades.empty:
        for _, trade in trades.sort_values("Signal Created Time").iterrows():
            latest_trade[str(trade["Stock"]).upper()] = trade

    for _, row in scanner.iterrows():
        stock = str(row.get("Stock", "")).upper()
        seen.add(stock)
        state = registry_by_symbol.get(stock, {})
        trade = latest_trade.get(stock, {})
        action = str(row.get("Action", state.get("action", "WATCH"))).upper()
        if action not in ("BUY", "SELL"):
            action = str(state.get("direction", action)).upper()
        entry = _number(trade.get("Underlying Entry")) or _number(state.get("origin_price"))
        current = _number(row.get("Close"))
        move = _move(entry, current, action)
        stage = str(row.get("Signal Stage", state.get("signal_stage", "WATCH"))).upper()
        if stage == "AVOID":
            continue
        status = str(trade.get("Status", row.get("Trade Status", "NOT ACTIVE"))).upper()
        momentum_confirmed = stock in transitions
        result = _result(stage, status, move, momentum_confirmed)
        records.append(
            {
                "Signal Time": trade.get("Signal Created Time", state.get("signal_created_time", row.get("Signal Created Time", "-"))),
                "Stock": stock,
                "Stage": stage,
                "Action": action,
                "Entry": entry if entry is not None else "-",
                "Current": current if current is not None else "-",
                "Move %": move,
                "Result": result,
                "Comment": _comment(result, status, momentum_confirmed),
                "Trade Status": status,
                "Momentum Confirmed": momentum_confirmed,
            }
        )
    for stock, trade in latest_trade.items():
        if stock in seen:
            continue
        action = str(trade.get("Stock Action", "")).upper()
        entry = _number(trade.get("Underlying Entry"))
        current = _number(trade.get("Current Underlying"))
        move = _move(entry, current, action)
        status = str(trade.get("Status", "CLOSED")).upper()
        stage = "CLOSED" if status in (
            "SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED",
        ) else str(trade.get("Signal Type", "CONFIRMED")).upper()
        momentum_confirmed = stock in transitions
        result = _result(stage, status, move, momentum_confirmed)
        records.append(
            {
                "Signal Time": trade.get("Signal Created Time", "-"),
                "Stock": stock,
                "Stage": stage,
                "Action": action,
                "Entry": entry if entry is not None else "-",
                "Current": current if current is not None else "-",
                "Move %": move,
                "Result": result,
                "Comment": _comment(result, status, momentum_confirmed),
                "Trade Status": status,
                "Momentum Confirmed": momentum_confirmed,
            }
        )
    return pd.DataFrame(records, columns=list(OUTPUT_COLUMNS))


def _table_rows(frame):
    for _, row in frame.iterrows():
        yield tuple(
            short_text(row[column], 58) if column == "Comment" else row[column]
            for column in TABLE_COLUMNS
        )


def _section(file, title, frame):
    file.write(f"{title}\n")
    write_table(file, _table_rows(frame), TABLE_COLUMNS)


def write_day_review():
    review = _records()
    TEXT_FILE.parent.mkdir(parents=True, exist_ok=True)
    review.to_csv(CSV_FILE, index=False)
    with TEXT_FILE.open("w", encoding="utf-8") as file:
        file.write("TRADING ASSISTANT — DAY REVIEW\n")
        file.write("=" * 100 + "\n\n")
        _section(file, "BEST WORKING SIGNALS", review[review["Result"].eq("WORKED")])
        _section(file, "FAILED SIGNALS", review[review["Result"].eq("FAILED")])
        _section(file, "LATE SIGNALS", review[review["Result"].eq("LATE")])
        _section(file, "MISSED OPPORTUNITIES", review[review["Result"].eq("MISSED")])
        _section(
            file,
            "MOMENTUM THAT BECAME CONFIRMED",
            review[review["Momentum Confirmed"].astype(bool)],
        )
        _section(
            file,
            "CONFIRMED TRADES THAT HIT SL",
            review[review["Trade Status"].eq("SL HIT")],
        )
        _section(
            file,
            "CONFIRMED TRADES THAT HIT TARGET 1 / TARGET 2",
            review[review["Trade Status"].isin(("TARGET 1 HIT", "TARGET 2 HIT"))],
        )
        _section(
            file,
            "STILL RUNNING / NO FOLLOW THROUGH",
            review[review["Result"].isin(("STILL RUNNING", "NO FOLLOW THROUGH"))],
        )
    return TEXT_FILE, CSV_FILE
