"""Persistent fixed-plan tracking and presentation lifecycle enrichment."""

from datetime import datetime
from uuid import uuid4

import pandas as pd

from option_engine.option_config import (
    FRESH_ENTRY_MAX_PREMIUM_MOVE_PERCENT,
    TRADE_JOURNAL_FILE,
    TRADE_STATE_FILE,
)
from option_engine.signal_lifecycle import (
    append_signal_event,
    enrich_signal_lifecycle,
    mark_signal_closed,
    signal_age,
    timeline_for,
)
from scanner.signal_normalizer import apply_registry_to_frame, update_trade_contract


OPEN_STATUSES = {
    "WAITING FOR ENTRY",
    "ACTIVE",
    "TARGET 1 HIT",
}
CLOSED_STATUSES = {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}
ALLOWED_TRACKER_STATUSES = OPEN_STATUSES | CLOSED_STATUSES
CLASSIFICATION_COLUMNS = (
    "Fresh Entry Allowed",
    "Entry Missed",
    "Gap Up Old Trade",
    "Strike Drifted",
    "Current Setup Status",
    "Reversal Warning",
)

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
    "Strike",
    "Original ATM Strike",
    "Current ATM Strike",
    "Confidence",
    "Entry",
    "SL",
    "Target",
    "Target 2",
    "Underlying Entry",
    "Underlying SL",
    "Underlying Target",
    "Underlying Target 2",
    "Current Underlying",
    "Current LTP",
    "Option Day High At Entry",
    "Option Day Low At Entry",
    "Underlying Day High At Entry",
    "Underlying Day Low At Entry",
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
    *CLASSIFICATION_COLUMNS,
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
    trades["Status"] = trades["Status"].map(_canonical_trade_status)
    return trades.loc[:, list(TRADE_COLUMNS)].astype(object)


def load_trade_state():
    """Return canonical tracked trade state for reporting/review."""

    return _load_state().copy()


def is_open_trade(stock, option_symbol):
    trades = _load_state()
    if trades.empty:
        return False
    return bool(
        (
            trades["Stock"].astype(str).str.upper().eq(str(stock).upper())
            & trades["Option Symbol"].astype(str).str.upper().eq(str(option_symbol).upper())
            & trades["Status"].astype(str).str.upper().isin(OPEN_STATUSES)
        ).any()
    )


def open_trade_for(stock, action="", asset_type=""):
    """Return the locked open trade for a symbol/direction, if one exists."""

    trades = _load_state()
    if trades.empty:
        return None
    mask = (
        trades["Stock"].astype(str).str.upper().eq(str(stock).upper())
        & trades["Status"].astype(str).str.upper().isin(OPEN_STATUSES)
    )
    if action:
        mask &= trades["Stock Action"].astype(str).str.upper().eq(str(action).upper())
    if asset_type:
        mask &= trades["Asset Type"].astype(str).str.upper().eq(str(asset_type).upper())
    matches = trades[mask]
    return matches.iloc[-1].to_dict() if not matches.empty else None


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


def _position_key(row):
    return (
        str(row.get("Asset Type", "")).upper(),
        str(row.get("Stock", "")).upper(),
        str(row.get("Stock Action", "")).upper(),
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
    if value is None or pd.isna(value):
        return False
    if isinstance(value, str):
        return value.strip().upper() in ("TRUE", "1", "YES")
    return bool(value)


def _text(value):
    return "" if value is None or pd.isna(value) else str(value)


def _date(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def _premium_move_percent(entry, current):
    entry_value = _float(entry)
    current_value = _float(current)
    if entry_value is None or current_value is None or entry_value <= 0:
        return 0.0
    return ((current_value - entry_value) / entry_value) * 100


def _current_direction(row):
    trend = str(row.get("Stock Trend", row.get("Trend", ""))).upper()
    if "BULLISH" in trend:
        return "BUY"
    if "BEARISH" in trend:
        return "SELL"
    return ""


def _classification(row, trade, timestamp, status=None):
    """Classify tradability without changing the underlying trade decision."""

    trade = trade or {}
    status_value = _text(status)
    if not status_value:
        status_value = _text(trade.get("Status")) or _text(
            row.get("Trade Status", "CLOSED")
        )
    # A scanner row may legitimately be NOT ACTIVE. Do not canonicalize that to
    # CLOSED unless there is an actual tracked trade behind the row.
    trade_status = (
        _canonical_trade_status(status_value)
        if trade else status_value.upper()
    )
    existing_open = bool(trade) and _is_open(
        _canonical_trade_status(trade.get("Status", trade_status))
    )
    stage = _text(row.get("Signal Type")) or _text(row.get("Signal Stage"))
    stage = stage.upper()
    action = _text(trade.get("Stock Action")) or _text(
        row.get("Stock Action", row.get("Action", ""))
    )
    action = action.upper()
    current_direction = _current_direction(row)
    reversal = bool(
        existing_open
        and action in ("BUY", "SELL")
        and current_direction in ("BUY", "SELL")
        and current_direction != action
    )

    if existing_open:
        option_move = _premium_move_percent(trade.get("Entry"), row.get("LTP"))
        signal_created = trade.get("Signal Created Time", trade.get("Created At", ""))
    else:
        option_move = _float(row.get("Option Move From Signal %")) or 0.0
        signal_created = row.get("Signal Created Time", "")
    timing_score = _float(row.get("Timing Score"))
    late = (
        stage == "LATE ENTRY"
        or _bool(row.get("Late Option Entry"))
        or (timing_score is not None and timing_score < 40)
    )
    entry_missed = bool(
        late or option_move > FRESH_ENTRY_MAX_PREMIUM_MOVE_PERCENT
    )
    current_date = _date(timestamp)
    signal_date = _date(signal_created)
    gap_up_old = bool(
        signal_date and current_date and signal_date < current_date
        and option_move > FRESH_ENTRY_MAX_PREMIUM_MOVE_PERCENT
    )

    original_atm = _float(trade.get("Original ATM Strike"))
    current_atm = _float(row.get("Current ATM Strike"))
    strike_drifted = bool(
        existing_open
        and original_atm is not None
        and current_atm is not None
        and original_atm != current_atm
    )
    active = _bool(row.get("Active"))
    confirmed = stage.startswith("CONFIRMED")
    fresh_allowed = bool(
        active and confirmed and not existing_open and not entry_missed and not reversal
    )

    if reversal or trade_status == "INVALIDATED":
        setup_status = "EXIT / INVALIDATED"
    elif trade_status in CLOSED_STATUSES:
        setup_status = "CLOSED"
    elif existing_open:
        setup_status = "ACTIVE OLD TRADE"
    elif entry_missed:
        setup_status = "MISSED / LATE ENTRY"
    elif fresh_allowed:
        setup_status = "FRESH TRADABLE"
    elif "MOMENTUM" in stage:
        setup_status = "MOMENTUM SETUP"
    elif stage.startswith("PREPARE") or stage == "WATCH":
        setup_status = "PREPARE / WATCH"
    elif stage == "AVOID":
        setup_status = "AVOID"
    else:
        setup_status = "NOT TRADABLE"

    return {
        "Fresh Entry Allowed": fresh_allowed,
        "Entry Missed": entry_missed,
        "Gap Up Old Trade": gap_up_old,
        "Strike Drifted": strike_drifted,
        "Current Setup Status": setup_status,
        "Reversal Warning": reversal,
    }


def _profit(entry, ltp):
    entry_value = _float(entry)
    ltp_value = _float(ltp)
    if entry_value is None or ltp_value is None:
        return "", ""
    amount = round(ltp_value - entry_value, 2)
    percent = round((amount / entry_value) * 100, 2) if entry_value else ""
    return amount, percent


def _extreme_hit(trade, row, timestamp, current_name, baseline_name, level, above):
    """Use day extremes only when they can be proven to occur after entry."""

    current = _float(row.get(current_name))
    if current is None or level is None:
        return False
    signal_date = _date(trade.get("Created At", trade.get("Signal Created Time")))
    current_date = _date(timestamp)
    crossed = current >= level if above else current <= level
    if not crossed:
        return False
    if signal_date and current_date and signal_date < current_date:
        return True
    baseline = _float(trade.get(baseline_name))
    if baseline is None:
        return False
    return baseline < level if above else baseline > level


def _status_for(trade, row, timestamp):
    ltp = _float(row.get("LTP"))
    stop_loss = _float(trade.get("SL"))
    target = _float(trade.get("Target"))
    target_2 = _float(trade.get("Target 2"))
    underlying_stop = _float(trade.get("Underlying SL"))
    underlying_target = _float(trade.get("Underlying Target"))
    underlying_target_2 = _float(trade.get("Underlying Target 2"))
    spot = _float(row.get("Spot Price"))
    action = str(trade.get("Stock Action", "")).upper()

    option_sl_hit_by_range = _extreme_hit(
        trade, row, timestamp, "Option Low", "Option Day Low At Entry",
        stop_loss, above=False,
    )
    option_t1_hit_by_range = _extreme_hit(
        trade, row, timestamp, "Option High", "Option Day High At Entry",
        target, above=True,
    )
    option_t2_hit_by_range = _extreme_hit(
        trade, row, timestamp, "Option High", "Option Day High At Entry",
        target_2, above=True,
    )
    underlying_sl_hit_by_range = (
        _extreme_hit(
            trade, row, timestamp, "Day Low", "Underlying Day Low At Entry",
            underlying_stop, above=False,
        ) if action == "BUY" else _extreme_hit(
            trade, row, timestamp, "Day High", "Underlying Day High At Entry",
            underlying_stop, above=True,
        )
    )
    underlying_t1_hit_by_range = (
        _extreme_hit(
            trade, row, timestamp, "Day High", "Underlying Day High At Entry",
            underlying_target, above=True,
        ) if action == "BUY" else _extreme_hit(
            trade, row, timestamp, "Day Low", "Underlying Day Low At Entry",
            underlying_target, above=False,
        )
    )
    underlying_t2_hit_by_range = (
        _extreme_hit(
            trade, row, timestamp, "Day High", "Underlying Day High At Entry",
            underlying_target_2, above=True,
        ) if action == "BUY" else _extreme_hit(
            trade, row, timestamp, "Day Low", "Underlying Day Low At Entry",
            underlying_target_2, above=False,
        )
    )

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
    option_sl_hit = (
        ltp is not None and stop_loss is not None and ltp <= stop_loss
    ) or option_sl_hit_by_range
    option_t1_hit = (
        ltp is not None and target is not None and ltp >= target
    ) or option_t1_hit_by_range
    option_t2_hit = (
        ltp is not None and target_2 is not None and ltp >= target_2
    ) or option_t2_hit_by_range
    underlying_sl_hit = underlying_sl_hit or underlying_sl_hit_by_range
    underlying_t1_hit = underlying_t1_hit or underlying_t1_hit_by_range
    underlying_t2_hit = underlying_t2_hit or underlying_t2_hit_by_range

    if option_sl_hit or underlying_sl_hit:
        return "SL HIT"
    if option_t2_hit or underlying_t2_hit:
        return "TARGET 2 HIT"
    if option_t1_hit or underlying_t1_hit:
        return "TARGET 1 HIT"
    if ltp is None:
        return _canonical_trade_status(trade.get("Status", "ACTIVE"))
    if str(trade.get("Status", "")).upper() == "TARGET 1 HIT":
        return "TARGET 1 HIT"
    return "ACTIVE"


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
        "Status": "ACTIVE",
        "Asset Type": row.get("Asset Type", ""),
        "Stock": row.get("Stock", ""),
        "Sector": row.get("Sector", ""),
        "Stock Action": row.get("Stock Action", ""),
        "Signal Bucket": row.get("Signal Bucket", ""),
        "Signal Type": row.get("Signal Type", ""),
        "Option Symbol": row.get("Option Symbol", ""),
        "CE/PE": row.get("CE/PE", ""),
        "Strike": row.get("Strike", ""),
        "Original ATM Strike": row.get("Current ATM Strike", ""),
        "Current ATM Strike": row.get("Current ATM Strike", ""),
        "Confidence": row.get("Confidence", ""),
        "Entry": entry,
        "SL": row.get("Option SL", row.get("SL", "")),
        "Target": row.get("Option Target 1", row.get("Target", "")),
        "Target 2": row.get("Option Target 2", row.get("Target 2", "")),
        "Underlying Entry": row.get("Underlying Entry", ""),
        "Underlying SL": row.get("Underlying Stop Loss", ""),
        "Underlying Target": row.get("Underlying Target", ""),
        "Underlying Target 2": row.get("Underlying Target 2", ""),
        "Current Underlying": row.get("Spot Price", ""),
        "Current LTP": current_ltp,
        "Option Day High At Entry": row.get("Option High", ""),
        "Option Day Low At Entry": row.get("Option Low", ""),
        "Underlying Day High At Entry": row.get("Day High", ""),
        "Underlying Day Low At Entry": row.get("Day Low", ""),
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
        **{column: row.get(column, "") for column in CLASSIFICATION_COLUMNS},
        "Rearm Ready": False,
        "Notes": "Original plan locked when confirmed",
    }


def _is_momentum(row):
    return str(row.get("Signal Bucket", "")).upper().startswith("MOMENTUM")


def _apply_locked_plan(frame, index, trade):
    mappings = {
        "Option Symbol": "Option Symbol",
        "CE/PE": "CE/PE",
        "Strike": "Strike",
        "Current ATM Strike": "Current ATM Strike",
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
        "Current Underlying": "Current Underlying",
        **{column: column for column in CLASSIFICATION_COLUMNS},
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
    return value if value in ALLOWED_TRACKER_STATUSES else "CLOSED"


def _publish_trade_lifecycle(record, close_stage=False, timestamp=None):
    """Publish tracker status without changing the locked trade plan."""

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
    open_by_position = {
        _position_key(trade): trade.to_dict()
        for _, trade in trades.iterrows()
        if _is_open(trade.get("Status"))
    }
    for column in CLASSIFICATION_COLUMNS:
        if column not in results.columns:
            results[column] = ""
        elif results[column].dtype != object:
            results[column] = results[column].astype(object)
    for index, row in results.iterrows():
        classification = _classification(
            row,
            open_by_position.get(_position_key(row)),
            timestamp,
        )
        for column, value in classification.items():
            results.at[index, column] = value
    current_rows = {
        _trade_key(row): row
        for _, row in results.iterrows()
        if str(row.get("Option Symbol", "")).strip()
    } if not results.empty else {}
    current_confirmed_active_positions = {
        _position_key(row)
        for _, row in results.iterrows()
        if str(row.get("Option Symbol", "")).strip()
        and _bool(row.get("Active"))
        and not _is_momentum(row)
        and str(row.get("Signal Type", "")).upper().startswith("CONFIRMED")
    } if not results.empty else set()

    trade_ids = {}
    lifecycle_statuses = {}
    closed_this_run = set()
    closed_positions_this_run = set()
    locked_trades = {}
    updated_records = []

    for _, trade in trades.iterrows():
        record = trade.to_dict()
        key = _trade_key(record)
        position_key = _position_key(record)
        previous_status = str(record.get("Status", "")).upper()

        if _is_open(previous_status):
            _publish_trade_lifecycle(record, timestamp=timestamp)

        if _is_open(previous_status) and key in current_rows:
            row = current_rows[key]
            status = _status_for(record, row, timestamp)
            pnl, pnl_percent = _profit(record.get("Entry"), row.get("LTP"))
            if _float(record.get("Original ATM Strike")) is None:
                record["Original ATM Strike"] = row.get("Current ATM Strike", "")
            classification = _classification(row, record, timestamp, status=status)
            if classification["Reversal Warning"]:
                status = "INVALIDATED"
                classification = _classification(
                    row, record, timestamp, status=status
                )
            record.update(
                {
                    "Last Updated Time": timestamp,
                    "Updated At": timestamp,
                    "Status": status,
                    "Current Underlying": row.get("Spot Price", ""),
                    "Current LTP": row.get("LTP", ""),
                    "Current ATM Strike": row.get("Current ATM Strike", ""),
                    "Current P&L": pnl,
                    "Current P&L %": pnl_percent,
                    **classification,
                }
            )
            if status != previous_status:
                if status in CLOSED_STATUSES:
                    closed_this_run.add(key)
                    closed_positions_this_run.add(position_key)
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
            record["Fresh Entry Allowed"] = False
            record["Current Setup Status"] = (
                "EXIT / INVALIDATED"
                if str(record.get("Status", "")).upper() == "INVALIDATED"
                else "CLOSED"
            )
            if (
                not _bool(record.get("Rearm Ready"))
                and position_key not in current_confirmed_active_positions
            ):
                record["Rearm Ready"] = True

        elif _is_open(previous_status):
            prior_setup = str(record.get("Current Setup Status", "")).upper()
            record.update(
                {
                    "Last Updated Time": timestamp,
                    "Updated At": timestamp,
                    "Status": previous_status,
                    "Fresh Entry Allowed": False,
                    "Current Setup Status": (
                        "EXIT / INVALIDATED"
                        if prior_setup == "EXIT / INVALIDATED"
                        else "ACTIVE OLD TRADE"
                    ),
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
        fresh = results["Fresh Entry Allowed"].map(_bool)
        confirmed_stage = results["Signal Type"].astype(str).str.upper().str.startswith("CONFIRMED")
        confirmed_mask = active & fresh & ~bucket.str.startswith("MOMENTUM") & confirmed_stage
        for _, row in results[confirmed_mask].iterrows():
            key = _trade_key(row)
            position_key = _position_key(row)
            if key in closed_this_run or position_key in closed_positions_this_run:
                continue
            closed_position = pd.Series(False, index=trades.index)
            if not trades.empty:
                closed_position = (
                    (trades["Asset Type"].astype(str).str.upper() == key[0])
                    & (trades["Stock"].astype(str).str.upper() == key[1])
                    & (trades["Stock Action"].astype(str).str.upper() == key[2])
                    & trades["Status"].astype(str).str.upper().isin(CLOSED_STATUSES)
                )
            cycle_id = str(row.get("Signal Cycle ID", "")).strip()
            created_time = str(row.get("Signal Created Time", "")).strip()
            if cycle_id:
                same_signal = trades["Signal Cycle ID"].astype(str).eq(cycle_id)
            elif created_time:
                same_signal = trades["Signal Created Time"].astype(str).eq(created_time)
            else:
                same_signal = ~trades["Rearm Ready"].map(_bool)
            if bool((closed_position & same_signal).any()):
                continue
            has_open = (
                not trades.empty
                and (
                    (trades["Asset Type"].astype(str).str.upper() == key[0])
                    & (trades["Stock"].astype(str).str.upper() == key[1])
                    & (trades["Stock Action"].astype(str).str.upper() == key[2])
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
                    "Active",
                    timestamp,
                )
                _publish_trade_lifecycle(trade, timestamp=timestamp)
                trade_ids[key] = trade["Trade ID"]
                lifecycle_statuses[key] = trade["Status"]
                locked_trades[key] = trade

    _save_state(trades)

    enriched = apply_registry_to_frame(results.copy())
    for column in (
        "Trade ID", "Lifecycle Status", "Current P&L", "Current P&L %",
        *CLASSIFICATION_COLUMNS,
    ):
        if column not in enriched.columns:
            enriched[column] = ""
    for index, row in enriched.iterrows():
        key = _trade_key(row)
        position_key = _position_key(row)
        locked_key = key
        if locked_key not in locked_trades:
            locked_key = next(
                (
                    candidate_key for candidate_key in locked_trades
                    if candidate_key[:3] == position_key
                ),
                key,
            )
        enriched.at[index, "Trade ID"] = trade_ids.get(locked_key, "")
        enriched.at[index, "Lifecycle Status"] = lifecycle_statuses.get(locked_key, "")
        if locked_key in locked_trades:
            _apply_locked_plan(enriched, index, locked_trades[locked_key])
            canonical_status = _canonical_trade_status(locked_trades[locked_key].get("Status", ""))
            enriched.at[index, "Trade Status"] = canonical_status
            if str(locked_trades[locked_key].get("Status", "")).upper() in CLOSED_STATUSES:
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
