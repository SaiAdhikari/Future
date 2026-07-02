"""Persistent fixed-plan tracking and presentation lifecycle enrichment."""

from datetime import datetime
from uuid import uuid4

import pandas as pd

from option_engine.option_config import TRADE_JOURNAL_FILE, TRADE_STATE_FILE
from option_engine.signal_lifecycle import (
    append_signal_event,
    enrich_signal_lifecycle,
    mark_signal_closed,
    signal_age,
    timeline_for,
)
from scanner.signal_normalizer import apply_registry_to_frame, update_trade_contract


OPEN_STATUSES = {
    "OPEN",
    "ENTRY TRIGGERED",
    "RUNNING",
    "TARGET 1 HIT",
    "SIGNAL FADED",
    "NOT UPDATED",
}
CLOSED_STATUSES = {"SL HIT", "TARGET HIT", "TARGET 2 HIT"}

TRADE_COLUMNS = (
    "Trade ID",
    "Signal Cycle ID",
    "Signal Created Time",
    "Created At",
    "Last Updated Time",
    "Updated At",
    "Status",
    "Asset Type",
    "Stock",
    "Sector",
    "Stock Action",
    "Signal Bucket",
    "Signal Type",
    "Option Symbol",
    "CE/PE",
    "Confidence",
    "Entry",
    "SL",
    "Target",
    "Target 2",
    "Underlying Entry",
    "Underlying SL",
    "Underlying Target",
    "Underlying Target 2",
    "Current LTP",
    "Current P&L",
    "Current P&L %",
    "Signal Score",
    "Trade Quality",
    "Relative Strength",
    "Volume Ratio",
    "OI",
    "OI Change",
    "PCR",
    "Premium Support",
    "Premium Resistance",
    "Premium Momentum",
    "Option Selection Logic",
    "Why This Trade",
    "Reason",
    "Technical Diagnostics",
    "Rearm Ready",
    "Notes",
)


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load_state():
    if not TRADE_STATE_FILE.exists():
        return pd.DataFrame(columns=list(TRADE_COLUMNS))
    try:
        trades = pd.read_csv(TRADE_STATE_FILE)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=list(TRADE_COLUMNS))
    for column in TRADE_COLUMNS:
        if column not in trades.columns:
            trades[column] = ""
    created_blank = trades["Signal Created Time"].fillna("").astype(str).eq("")
    trades.loc[created_blank, "Signal Created Time"] = trades.loc[created_blank, "Created At"]
    updated_blank = trades["Last Updated Time"].fillna("").astype(str).eq("")
    trades.loc[updated_blank, "Last Updated Time"] = trades.loc[updated_blank, "Updated At"]
    return trades.loc[:, list(TRADE_COLUMNS)].astype(object)


def _save_state(trades):
    TRADE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    trades.loc[:, list(TRADE_COLUMNS)].to_csv(TRADE_STATE_FILE, index=False)


def _append_journal(trade):
    TRADE_JOURNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    if TRADE_JOURNAL_FILE.exists():
        try:
            journal = pd.read_csv(TRADE_JOURNAL_FILE)
        except pd.errors.EmptyDataError:
            journal = pd.DataFrame(columns=list(TRADE_COLUMNS))
        if list(journal.columns) != list(TRADE_COLUMNS):
            for column in TRADE_COLUMNS:
                if column not in journal.columns:
                    journal[column] = ""
            journal.loc[:, list(TRADE_COLUMNS)].to_csv(TRADE_JOURNAL_FILE, index=False)
    frame = pd.DataFrame([trade], columns=list(TRADE_COLUMNS))
    frame.to_csv(
        TRADE_JOURNAL_FILE,
        mode="a",
        header=not TRADE_JOURNAL_FILE.exists(),
        index=False,
    )


def _trade_key(row):
    return (
        str(row.get("Asset Type", "")).upper(),
        str(row.get("Stock", "")).upper(),
        str(row.get("Stock Action", "")).upper(),
        str(row.get("Option Symbol", "")).upper(),
    )


def _is_open(status):
    return str(status).upper() in OPEN_STATUSES


def _float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _bool(value):
    if isinstance(value, str):
        return value.strip().upper() in ("TRUE", "1", "YES")
    return bool(value)


def _profit(entry, ltp):
    entry_value = _float(entry)
    ltp_value = _float(ltp)
    if entry_value is None or ltp_value is None:
        return "", ""
    amount = round(ltp_value - entry_value, 2)
    percent = round((amount / entry_value) * 100, 2) if entry_value else ""
    return amount, percent


def _status_for(trade, row):
    ltp = _float(row.get("LTP"))
    stop_loss = _float(trade.get("SL"))
    target = _float(trade.get("Target"))
    target_2 = _float(trade.get("Target 2"))
    underlying_stop = _float(trade.get("Underlying SL"))
    underlying_target = _float(trade.get("Underlying Target"))
    underlying_target_2 = _float(trade.get("Underlying Target 2"))
    spot = _float(row.get("Spot Price"))
    action = str(trade.get("Stock Action", "")).upper()

    underlying_sl_hit = spot is not None and underlying_stop is not None and (
        (action == "BUY" and spot <= underlying_stop)
        or (action == "SELL" and spot >= underlying_stop)
    )
    underlying_t1_hit = spot is not None and underlying_target is not None and (
        (action == "BUY" and spot >= underlying_target)
        or (action == "SELL" and spot <= underlying_target)
    )
    underlying_t2_hit = spot is not None and underlying_target_2 is not None and (
        (action == "BUY" and spot >= underlying_target_2)
        or (action == "SELL" and spot <= underlying_target_2)
    )
    option_sl_hit = ltp is not None and stop_loss is not None and ltp <= stop_loss
    option_t1_hit = ltp is not None and target is not None and ltp >= target
    option_t2_hit = ltp is not None and target_2 is not None and ltp >= target_2

    if option_sl_hit or underlying_sl_hit:
        return "SL HIT"
    if option_t2_hit or underlying_t2_hit:
        return "TARGET HIT"
    if option_t1_hit or underlying_t1_hit:
        return "TARGET 1 HIT"
    if ltp is None:
        return "NOT UPDATED"
    if str(trade.get("Status", "")).upper() == "TARGET 1 HIT":
        return "TARGET 1 HIT"
    return "RUNNING"


def _technical_diagnostics(row):
    return "; ".join(
        str(value) for value in (
            row.get("OI Price Confluence", ""),
            row.get("OI Analysis", ""),
            row.get("Trade Cautions", ""),
            row.get("Trade Trigger", ""),
        ) if value not in (None, "")
    )


def _new_trade(row, timestamp):
    trade_id = f"{timestamp.replace('-', '').replace(':', '').replace(' ', '_')}_{uuid4().hex[:6]}"
    entry = row.get("Option Entry", row.get("Entry", ""))
    current_ltp = row.get("LTP", "")
    pnl, pnl_percent = _profit(entry, current_ltp)
    signal_created = row.get("Signal Created Time", timestamp)
    return {
        "Trade ID": trade_id,
        "Signal Cycle ID": row.get("Signal Cycle ID", ""),
        "Signal Created Time": signal_created,
        "Created At": timestamp,
        "Last Updated Time": timestamp,
        "Updated At": timestamp,
        "Status": "ENTRY TRIGGERED",
        "Asset Type": row.get("Asset Type", ""),
        "Stock": row.get("Stock", ""),
        "Sector": row.get("Sector", ""),
        "Stock Action": row.get("Stock Action", ""),
        "Signal Bucket": row.get("Signal Bucket", ""),
        "Signal Type": row.get("Signal Type", ""),
        "Option Symbol": row.get("Option Symbol", ""),
        "CE/PE": row.get("CE/PE", ""),
        "Confidence": row.get("Confidence", ""),
        "Entry": entry,
        "SL": row.get("Option SL", row.get("SL", "")),
        "Target": row.get("Option Target 1", row.get("Target", "")),
        "Target 2": row.get("Option Target 2", row.get("Target 2", "")),
        "Underlying Entry": row.get("Underlying Entry", ""),
        "Underlying SL": row.get("Underlying Stop Loss", ""),
        "Underlying Target": row.get("Underlying Target", ""),
        "Underlying Target 2": row.get("Underlying Target 2", ""),
        "Current LTP": current_ltp,
        "Current P&L": pnl,
        "Current P&L %": pnl_percent,
        "Signal Score": row.get("Signal Score", ""),
        "Trade Quality": row.get("Trade Quality", ""),
        "Relative Strength": row.get("Relative Strength", ""),
        "Volume Ratio": row.get("Volume Ratio", ""),
        "OI": row.get("OI", ""),
        "OI Change": row.get("OI Change", ""),
        "PCR": row.get("PCR", ""),
        "Premium Support": row.get("Premium Support", ""),
        "Premium Resistance": row.get("Premium Resistance", ""),
        "Premium Momentum": row.get("Premium Momentum", ""),
        "Option Selection Logic": row.get("Selection Reason", ""),
        "Why This Trade": row.get("Why This Trade", ""),
        "Reason": row.get("Reason", ""),
        "Technical Diagnostics": _technical_diagnostics(row),
        "Rearm Ready": False,
        "Notes": "Original plan locked when confirmed",
    }


def _is_momentum(row):
    return str(row.get("Signal Bucket", "")).upper().startswith("MOMENTUM")


def _apply_locked_plan(frame, index, trade):
    mappings = {
        "Entry": "Entry",
        "SL": "SL",
        "Target": "Target",
        "Target 2": "Target 2",
        "Option Entry": "Entry",
        "Option SL": "SL",
        "Option Target 1": "Target",
        "Option Target 2": "Target 2",
        "Underlying Entry": "Underlying Entry",
        "Underlying Stop Loss": "Underlying SL",
        "Underlying Target": "Underlying Target",
        "Underlying Target 2": "Underlying Target 2",
        "Signal Created Time": "Signal Created Time",
        "Last Updated Time": "Last Updated Time",
        "Current P&L": "Current P&L",
        "Current P&L %": "Current P&L %",
    }
    for output_column, state_column in mappings.items():
        if output_column in frame.columns:
            if frame[output_column].dtype != object:
                frame[output_column] = frame[output_column].astype(object)
            frame.at[index, output_column] = trade.get(state_column, "")


def _with_derived_fields(frame, timestamp):
    frame = apply_registry_to_frame(frame.copy())
    normalized_defaults = {
        "Signal Stage": "Signal Type",
        "Action": "Stock Action",
        "Trade Status": "Status",
    }
    for target, source in normalized_defaults.items():
        if target not in frame.columns:
            frame[target] = ""
        blank = frame[target].fillna("").astype(str).str.strip().eq("")
        if source in frame.columns:
            frame.loc[blank, target] = frame.loc[blank, source]
    if "Option Bias" not in frame.columns:
        frame["Option Bias"] = ""
    blank_bias = frame["Option Bias"].fillna("").astype(str).str.strip().eq("")
    if "CE/PE" in frame.columns:
        option_type = frame["CE/PE"].fillna("").astype(str).str.upper()
        frame.loc[blank_bias & option_type.eq("CE"), "Option Bias"] = "BUY CALL"
        frame.loc[blank_bias & option_type.eq("PE"), "Option Bias"] = "BUY PUT"
    if "Status" in frame.columns:
        frame["Trade Status"] = frame["Status"].map(_canonical_trade_status)
        closed = frame["Status"].fillna("").astype(str).str.upper().isin(CLOSED_STATUSES)
        frame.loc[closed, "Signal Stage"] = "CLOSED"
    if "Signal Age" not in frame.columns:
        frame["Signal Age"] = ""
    if "Signal Timeline" not in frame.columns:
        frame["Signal Timeline"] = ""
    for index, row in frame.iterrows():
        if str(row.get("Status", "")).upper() in CLOSED_STATUSES:
            frame.at[index, "Signal Type"] = "Closed"
        frame.at[index, "Signal Age"] = signal_age(
            row.get("Signal Created Time", row.get("Created At", timestamp)),
            timestamp,
        )
        frame.at[index, "Signal Timeline"] = timeline_for(row.get("Signal Cycle ID", ""))
    return frame


def _canonical_trade_status(status):
    value = str(status).upper()
    if value in ("OPEN", "ENTRY TRIGGERED", "RUNNING", "SIGNAL FADED", "NOT UPDATED"):
        return "ACTIVE"
    if value == "TARGET HIT":
        return "TARGET 2 HIT"
    return value


def _publish_trade_lifecycle(record, close_stage=False, timestamp=None):
    """Publish tracker status without changing the locked trade plan."""

    if str(record.get("Asset Type", "")).upper() != "STOCK":
        return
    update_trade_contract(
        record.get("Stock", ""),
        record.get("Stock Action", ""),
        _canonical_trade_status(record.get("Status", "")),
        close_stage=close_stage,
        timestamp=timestamp,
        signal_stage=record.get("Signal Type", ""),
        option_bias=(
            "BUY CALL" if str(record.get("CE/PE", "")).upper() == "CE"
            else "BUY PUT" if str(record.get("CE/PE", "")).upper() == "PE"
            else ""
        ),
    )


def update_trade_state(results):
    """Enrich signals and update fixed trades without changing engine logic."""

    timestamp = _now()
    results = enrich_signal_lifecycle(results, timestamp)
    trades = _load_state()
    current_rows = {
        _trade_key(row): row
        for _, row in results.iterrows()
        if str(row.get("Option Symbol", "")).strip()
    } if not results.empty else {}
    current_confirmed_active_keys = {
        _trade_key(row)
        for _, row in results.iterrows()
        if str(row.get("Option Symbol", "")).strip()
        and _bool(row.get("Active"))
        and not _is_momentum(row)
        and str(row.get("Signal Type", "")).upper().startswith("CONFIRMED")
    } if not results.empty else set()

    trade_ids = {}
    lifecycle_statuses = {}
    closed_this_run = set()
    locked_trades = {}
    updated_records = []

    for _, trade in trades.iterrows():
        record = trade.to_dict()
        key = _trade_key(record)
        previous_status = str(record.get("Status", "")).upper()

        if _is_open(previous_status):
            _publish_trade_lifecycle(record, timestamp=timestamp)

        if _is_open(previous_status) and key in current_rows:
            row = current_rows[key]
            status = _status_for(record, row)
            pnl, pnl_percent = _profit(record.get("Entry"), row.get("LTP"))
            record.update(
                {
                    "Last Updated Time": timestamp,
                    "Updated At": timestamp,
                    "Status": status,
                    "Current LTP": row.get("LTP", ""),
                    "Current P&L": pnl,
                    "Current P&L %": pnl_percent,
                }
            )
            if status != previous_status:
                if status in CLOSED_STATUSES:
                    closed_this_run.add(key)
                    mark_signal_closed(
                        record.get("Signal Cycle ID", ""),
                        row,
                        status,
                        timestamp,
                    )
                else:
                    append_signal_event(
                        record.get("Signal Cycle ID", ""),
                        row,
                        status.title(),
                        timestamp,
                    )
            _publish_trade_lifecycle(
                record,
                close_stage=status in CLOSED_STATUSES,
                timestamp=timestamp,
            )
            _append_journal(record)

        elif str(record.get("Status", "")).upper() in CLOSED_STATUSES:
            if (
                not _bool(record.get("Rearm Ready"))
                and key not in current_confirmed_active_keys
            ):
                record["Rearm Ready"] = True

        elif _is_open(previous_status):
            record.update(
                {
                    "Last Updated Time": timestamp,
                    "Updated At": timestamp,
                    "Status": "NOT UPDATED",
                }
            )

        updated_records.append(record)
        if key in current_rows or _is_open(record.get("Status")):
            trade_ids[key] = record.get("Trade ID", "")
            lifecycle_statuses[key] = record.get("Status", "")
            locked_trades[key] = record

    trades = pd.DataFrame(updated_records, columns=list(TRADE_COLUMNS))

    if not results.empty:
        bucket = results["Signal Bucket"].astype(str).str.upper()
        active = results["Active"].map(_bool)
        confirmed_stage = results["Signal Type"].astype(str).str.upper().str.startswith("CONFIRMED")
        confirmed_mask = active & ~bucket.str.startswith("MOMENTUM") & confirmed_stage
        for _, row in results[confirmed_mask].iterrows():
            key = _trade_key(row)
            if key in closed_this_run:
                continue
            unrearmed_close = (
                not trades.empty
                and (
                    (trades["Asset Type"].astype(str).str.upper() == key[0])
                    & (trades["Stock"].astype(str).str.upper() == key[1])
                    & (trades["Stock Action"].astype(str).str.upper() == key[2])
                    & (trades["Option Symbol"].astype(str).str.upper() == key[3])
                    & trades["Status"].astype(str).str.upper().isin(CLOSED_STATUSES)
                    & ~trades["Rearm Ready"].map(_bool)
                ).any()
            )
            if unrearmed_close:
                continue
            has_open = (
                not trades.empty
                and (
                    (trades["Asset Type"].astype(str).str.upper() == key[0])
                    & (trades["Stock"].astype(str).str.upper() == key[1])
                    & (trades["Stock Action"].astype(str).str.upper() == key[2])
                    & (trades["Option Symbol"].astype(str).str.upper() == key[3])
                    & trades["Status"].astype(str).str.upper().isin(OPEN_STATUSES)
                ).any()
            )
            if not has_open:
                trade = _new_trade(row, timestamp)
                addition = pd.DataFrame(
                    [trade], columns=list(TRADE_COLUMNS)
                ).astype(object)
                trades = addition if trades.empty else pd.concat(
                    [trades, addition], ignore_index=True
                )
                _append_journal(trade)
                append_signal_event(
                    trade.get("Signal Cycle ID", ""),
                    row,
                    "Entry Triggered",
                    timestamp,
                )
                _publish_trade_lifecycle(trade, timestamp=timestamp)
                trade_ids[key] = trade["Trade ID"]
                lifecycle_statuses[key] = trade["Status"]
                locked_trades[key] = trade

    _save_state(trades)

    enriched = apply_registry_to_frame(results.copy())
    for column in ("Trade ID", "Lifecycle Status", "Current P&L", "Current P&L %"):
        if column not in enriched.columns:
            enriched[column] = ""
    for index, row in enriched.iterrows():
        key = _trade_key(row)
        enriched.at[index, "Trade ID"] = trade_ids.get(key, "")
        enriched.at[index, "Lifecycle Status"] = lifecycle_statuses.get(key, "")
        if key in locked_trades:
            _apply_locked_plan(enriched, index, locked_trades[key])
            canonical_status = _canonical_trade_status(locked_trades[key].get("Status", ""))
            enriched.at[index, "Trade Status"] = canonical_status
            if str(locked_trades[key].get("Status", "")).upper() in CLOSED_STATUSES:
                enriched.at[index, "Signal Stage"] = "CLOSED"
                enriched.at[index, "Signal Type"] = "Closed"
        enriched.at[index, "Signal Timeline"] = timeline_for(
            enriched.at[index, "Signal Cycle ID"]
        )

    open_trades = trades[trades["Status"].astype(str).str.upper().isin(OPEN_STATUSES)]
    closed_trades = trades[trades["Status"].astype(str).str.upper().isin(CLOSED_STATUSES)]
    return (
        enriched,
        _with_derived_fields(open_trades.reset_index(drop=True), timestamp),
        _with_derived_fields(closed_trades.reset_index(drop=True), timestamp),
    )
