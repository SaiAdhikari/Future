"""Presentation-only signal lifecycle and timeline persistence."""

from datetime import datetime
from uuid import uuid4

import pandas as pd

from option_engine.option_config import (
    LATE_ENTRY_INDEX_MOVE_POINTS,
    LATE_ENTRY_STOCK_MOVE_PERCENT,
    SIGNAL_STATE_FILE,
    SIGNAL_TIMELINE_FILE,
)
from scanner.signal_normalizer import (
    load_registry,
    signal_age as canonical_signal_age,
    update_trade_contract,
)


SIGNAL_COLUMNS = (
    "Signal Cycle ID",
    "Signal Created Time",
    "Last Updated Time",
    "Asset Type",
    "Stock",
    "Sector",
    "Action",
    "Origin Spot",
    "Signal Type",
    "Late Entry Reason",
    "Option Symbol",
    "Confidence",
    "Entry",
    "SL",
    "Target 1",
    "Target 2",
    "Relative Strength",
    "Volume Ratio",
    "OI",
    "OI Change",
    "PCR",
    "Premium Support",
    "Premium Resistance",
    "Premium Momentum",
    "Option Selection Logic",
    "Reasons",
    "Technical Diagnostics",
)

TIMELINE_COLUMNS = (
    "Signal Cycle ID",
    "Asset Type",
    "Stock",
    "Action",
    "Event Time",
    "Event",
)


def _now():
    return datetime.now()


def _timestamp(value=None):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if value:
        return str(value)
    return _now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_time(value):
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return _now()


def signal_age(created_time, now=None):
    current = now if isinstance(now, datetime) else _parse_time(now) if now else _now()
    elapsed = max(int((current - _parse_time(created_time)).total_seconds()), 0)
    minutes = elapsed // 60
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _bool(value):
    if isinstance(value, str):
        return value.strip().upper() in ("TRUE", "1", "YES")
    return bool(value)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _clean(value):
    if value is None or pd.isna(value):
        return ""
    return value


def _signal_key(row):
    return (
        str(row.get("Asset Type", "")).strip().upper(),
        str(row.get("Stock", "")).strip().upper(),
        str(row.get("Stock Action", row.get("Action", ""))).strip().upper(),
    )


def _state_key(row):
    return (
        str(row.get("Asset Type", "")).strip().upper(),
        str(row.get("Stock", "")).strip().upper(),
        str(row.get("Action", "")).strip().upper(),
    )


def _base_stage(row):
    return str(row.get("Signal Stage", "WATCH")).strip().title().replace("Buy", "BUY").replace("Sell", "SELL")


def _directional_move(row, origin_spot):
    spot = _number(row.get("Spot Price"))
    origin = _number(origin_spot)
    action = str(row.get("Stock Action", "")).strip().upper()
    if spot is None or origin is None or origin <= 0:
        return 0.0, ""

    move = spot - origin if action == "BUY" else origin - spot
    asset_type = str(row.get("Asset Type", "")).strip().upper()
    stock = str(row.get("Stock", "")).strip().upper()
    if asset_type == "INDEX":
        threshold = float(LATE_ENTRY_INDEX_MOVE_POINTS.get(stock, 50))
        return move, f"{move:.2f} points versus {threshold:g}-point limit"

    move_percent = (move / origin) * 100
    return move_percent, (
        f"{move_percent:.2f}% versus "
        f"{LATE_ENTRY_STOCK_MOVE_PERCENT:g}% limit"
    )


def _is_late(row, origin_spot):
    move, detail = _directional_move(row, origin_spot)
    asset_type = str(row.get("Asset Type", "")).strip().upper()
    stock = str(row.get("Stock", "")).strip().upper()
    threshold = (
        float(LATE_ENTRY_INDEX_MOVE_POINTS.get(stock, 50))
        if asset_type == "INDEX"
        else float(LATE_ENTRY_STOCK_MOVE_PERCENT)
    )
    return move > threshold, detail


def _load(path, columns):
    if not path.exists():
        return pd.DataFrame(columns=list(columns))
    try:
        frame = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=list(columns))
    for column in columns:
        if column not in frame.columns:
            frame[column] = ""
    return frame.loc[:, list(columns)].astype(object)


def _save(path, frame, columns):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.loc[:, list(columns)].to_csv(path, index=False)


def _append_events(events):
    if not events:
        return
    timeline = _load(SIGNAL_TIMELINE_FILE, TIMELINE_COLUMNS)
    additions = []
    for event in events:
        cycle_id = event["Signal Cycle ID"]
        previous = timeline[timeline["Signal Cycle ID"].astype(str) == str(cycle_id)]
        if not previous.empty and str(previous.iloc[-1]["Event"]) == str(event["Event"]):
            continue
        additions.append(event)
    if additions:
        timeline = pd.concat(
            [timeline, pd.DataFrame(additions, columns=list(TIMELINE_COLUMNS))],
            ignore_index=True,
        )
        _save(SIGNAL_TIMELINE_FILE, timeline, TIMELINE_COLUMNS)


def _event(cycle_id, row, event_name, timestamp):
    return {
        "Signal Cycle ID": cycle_id,
        "Asset Type": row.get("Asset Type", ""),
        "Stock": row.get("Stock", ""),
        "Action": row.get("Stock Action", row.get("Action", "")),
        "Event Time": timestamp,
        "Event": event_name,
    }


def _snapshot(row, cycle_id, created_time, updated_time, stage, origin_spot, late_reason):
    diagnostics = "; ".join(
        part for part in (
            str(_clean(row.get("OI Price Confluence", ""))),
            str(_clean(row.get("OI Analysis", ""))),
            str(_clean(row.get("Trade Cautions", ""))),
            str(_clean(row.get("Trade Trigger", ""))),
        ) if part
    )
    return {
        "Signal Cycle ID": cycle_id,
        "Signal Created Time": created_time,
        "Last Updated Time": updated_time,
        "Asset Type": row.get("Asset Type", ""),
        "Stock": row.get("Stock", ""),
        "Sector": row.get("Sector", ""),
        "Action": row.get("Stock Action", ""),
        "Origin Spot": origin_spot,
        "Signal Type": stage,
        "Late Entry Reason": late_reason,
        "Option Symbol": row.get("Option Symbol", ""),
        "Confidence": row.get("Confidence", ""),
        "Entry": row.get("Option Entry", row.get("Entry", "")),
        "SL": row.get("Option SL", row.get("SL", "")),
        "Target 1": row.get("Option Target 1", row.get("Target", "")),
        "Target 2": row.get("Option Target 2", row.get("Target 2", "")),
        "Relative Strength": row.get("Relative Strength", ""),
        "Volume Ratio": row.get("Volume Ratio", ""),
        "OI": row.get("OI", ""),
        "OI Change": row.get("OI Change", ""),
        "PCR": row.get("PCR", ""),
        "Premium Support": row.get("Premium Support", ""),
        "Premium Resistance": row.get("Premium Resistance", ""),
        "Premium Momentum": row.get("Premium Momentum", ""),
        "Option Selection Logic": row.get("Selection Reason", ""),
        "Reasons": row.get("Why This Trade", row.get("Reason", "")),
        "Technical Diagnostics": diagnostics,
    }


def timeline_for(cycle_id):
    if not cycle_id:
        return ""
    timeline = _load(SIGNAL_TIMELINE_FILE, TIMELINE_COLUMNS)
    rows = timeline[timeline["Signal Cycle ID"].astype(str) == str(cycle_id)]
    lines = []
    for _, row in rows.iterrows():
        event_time = _parse_time(row["Event Time"])
        lines.append(f"{event_time.strftime('%H:%M')} {row['Event']}")
    return "\n".join(lines)


def append_signal_event(cycle_id, row, event_name, timestamp=None):
    if not cycle_id:
        return
    value = _timestamp(timestamp)
    _append_events([_event(cycle_id, row, event_name, value)])


def mark_signal_closed(cycle_id, row, outcome, timestamp=None):
    if not cycle_id:
        return
    value = _timestamp(timestamp)
    update_trade_contract(
        row.get("Stock", ""),
        row.get("Stock Action", row.get("Action", "")),
        outcome,
        close_stage=True,
        timestamp=value,
    )
    _append_events([_event(cycle_id, row, f"Closed — {outcome}", value)])


def recent_expired_signals(asset_type=None):
    if asset_type and str(asset_type).upper() == "INDEX":
        return pd.DataFrame(columns=list(SIGNAL_COLUMNS) + ["Signal Age", "Signal Timeline"])
    registry = load_registry()
    expired = registry[registry["signal_stage"].astype(str).str.upper() == "EXPIRED"].tail(8)
    records = []
    for _, row in expired.iterrows():
        created = row.get("signal_created_time", "")
        cycle_id = f"SIG_{row.get('symbol', '')}_{str(created).replace('-', '').replace(':', '').replace(' ', '_')}"
        records.append(
            {
                "Signal Cycle ID": cycle_id,
                "Signal Created Time": created,
                "Last Updated Time": row.get("last_updated_time", ""),
                "Signal Age": row.get("signal_age", ""),
                "Asset Type": "STOCK",
                "Stock": row.get("symbol", ""),
                "Sector": row.get("sector", ""),
                "Action": row.get("action", ""),
                "Signal Type": "Expired",
                "Confidence": row.get("confidence", ""),
                "Reasons": row.get("reason", ""),
                "Signal Timeline": timeline_for(cycle_id),
            }
        )
    return pd.DataFrame(records)


def enrich_signal_lifecycle(results, timestamp=None):
    """Mirror canonical scanner fields into option presentation fields."""

    updated_time = _timestamp(timestamp)
    enriched = results.copy()
    for column in (
        "Signal Cycle ID", "Signal Type", "Signal Created Time",
        "Last Updated Time", "Signal Age", "Late Entry Reason", "Signal Timeline",
    ):
        if column not in enriched.columns:
            enriched[column] = ""
        elif enriched[column].dtype != object:
            enriched[column] = enriched[column].astype(object)

    events = []
    for index, row in enriched.iterrows():
        stage = str(row.get("Signal Stage", "WATCH")).upper()
        created = row.get("Signal Created Time", updated_time)
        last_updated = row.get("Last Updated Time", updated_time)
        symbol = str(row.get("Stock", "")).upper()
        cycle_id = f"SIG_{symbol}_{str(created).replace('-', '').replace(':', '').replace(' ', '_')}"
        display_stage = stage.title().replace("Buy", "BUY").replace("Sell", "SELL")
        events.append(_event(cycle_id, row, display_stage, last_updated))
        enriched.at[index, "Signal Cycle ID"] = cycle_id
        enriched.at[index, "Signal Type"] = display_stage
        enriched.at[index, "Signal Created Time"] = created
        enriched.at[index, "Last Updated Time"] = last_updated
        enriched.at[index, "Signal Age"] = row.get(
            "Signal Age", canonical_signal_age(created, updated_time)
        )
        enriched.at[index, "Late Entry Reason"] = (
            "Canonical signal exceeded the configured late-entry threshold"
            if stage == "LATE ENTRY" else ""
        )

    _append_events(events)
    for index, row in enriched.iterrows():
        enriched.at[index, "Signal Timeline"] = timeline_for(row["Signal Cycle ID"])
    return enriched
