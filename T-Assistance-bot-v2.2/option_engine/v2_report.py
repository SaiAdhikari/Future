"""Readable V2 signal, lifecycle, and momentum reports."""

from datetime import datetime
import shutil

import pandas as pd

from entry_optimizer.premium_decision import apply_premium_decisions
from entry_optimizer.premium_report import (
    CSV_FILE as PREMIUM_ENTRY_CSV,
    HEADERS as PREMIUM_ENTRY_HEADERS,
    TEXT_FILE as PREMIUM_ENTRY_TEXT,
    premium_row,
    write_premium_entry_reports,
)
from reports.table_formatter import short_text, write_table
from option_engine.journey import enrich_journey
from option_engine.option_config import (
    INDEX_OPTION_DASHBOARD_TEXT,
    INDEX_OPTION_SIGNALS_CSV,
    INDEX_OPTION_SIGNALS_TEXT,
    INDEX_OPTION_WATCHLIST_TEXT,
    MOMENTUM_SUMMARY_TEXT,
    OPTION_DASHBOARD_TEXT,
    OPTION_HISTORY_DIR,
    OPTION_OVERVIEW_TEXT,
    OPTION_ROOT_WATCHLIST_TEXT,
    OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_TEXT,
    OPTION_WATCHLIST_TEXT,
    OPTIONS_LIVE_DIR,
)
from option_engine.signal_lifecycle import recent_expired_signals
from option_engine.trade_tracker import update_trade_state


def _display(value):
    if value is None or str(value) in ("", "<NA>", "nan", "None"):
        return "-"
    return value


def _pick(row, *names):
    for name in names:
        value = row.get(name, "")
        if _display(value) != "-":
            return value
    return "-"


def _signal_types(frame):
    if frame.empty:
        return pd.Series("", index=frame.index)
    source = "Signal Stage" if "Signal Stage" in frame.columns else "Signal Type"
    if source not in frame.columns:
        return pd.Series("", index=frame.index)
    return frame[source].fillna("").astype(str).str.upper()


def _trade_statuses(frame):
    if frame.empty:
        return pd.Series("", index=frame.index)
    for source in ("Trade Status", "Lifecycle Status", "Status"):
        if source in frame.columns:
            return frame[source].fillna("").astype(str).str.upper()
    return pd.Series("", index=frame.index)


def _asset_rows(frame, asset_type):
    if frame.empty or "Asset Type" not in frame.columns:
        return frame.iloc[0:0].copy()
    return frame[
        frame["Asset Type"].astype(str).str.upper() == str(asset_type).upper()
    ].copy()


def _momentum_rows(frame):
    return frame[_signal_types(frame).str.contains("MOMENTUM")] if not frame.empty else frame


def _flag(frame, column):
    if frame.empty or column not in frame.columns:
        return pd.Series(False, index=frame.index)
    return frame[column].map(_as_bool)


SUMMARY_HEADERS = (
    "Stock", "Stage", "Option", "Entry", "SL", "T1", "T2", "Score",
    "Quality", "Setup", "Status", "Journey", "Fresh?", "Note",
)


def _fresh_rows(frame):
    return frame[_flag(frame, "Fresh Entry Allowed")] if not frame.empty else frame


def _active_old_rows(frame):
    if frame.empty or "Current Setup Status" not in frame.columns:
        return frame.iloc[0:0].copy()
    return frame[
        frame["Current Setup Status"].fillna("").astype(str).str.upper().eq(
            "ACTIVE OLD TRADE"
        )
    ]


def _missed_rows(frame):
    if frame.empty:
        return frame
    tracked = frame.get("Trade ID", pd.Series("", index=frame.index)).fillna("").astype(str).ne("")
    return frame[
        (_flag(frame, "Entry Missed") | _signal_types(frame).eq("LATE ENTRY"))
        & ~tracked
    ]


def _reversal_rows(frame):
    return frame[_flag(frame, "Reversal Warning")] if not frame.empty else frame


def _prepare_watch_rows(frame):
    if frame.empty:
        return frame
    types = _signal_types(frame)
    known = (
        types.str.startswith("CONFIRMED")
        | types.str.contains("MOMENTUM")
        | types.isin(("AVOID", "CLOSED", "EXPIRED"))
    )
    return frame[~known]


def _avoid_rows(frame):
    if frame.empty:
        return frame
    return frame[_signal_types(frame).eq("AVOID")]


def _closed_result_rows(frame):
    if frame.empty:
        return frame
    return frame[
        _signal_types(frame).isin(("CLOSED", "EXPIRED"))
        | _trade_statuses(frame).isin(("TARGET 2 HIT", "SL HIT", "EXPIRED", "CLOSED", "INVALIDATED"))
    ]


def _summary_row(row):
    return (
        _pick(row, "Stock"),
        _pick(row, "Signal Stage", "Signal Type"),
        _pick(row, "Option Symbol"),
        _pick(row, "Option Entry", "Entry"),
        _pick(row, "Option SL", "SL"),
        _pick(row, "Option Target 1", "Target"),
        _pick(row, "Option Target 2", "Target 2"),
        _pick(row, "Signal Score"),
        _pick(row, "Trade Quality"),
        _pick(row, "Current Setup Status"),
        _pick(row, "Trade Status", "Status", "Lifecycle Status"),
        _pick(row, "Journey Status"),
        _pick(row, "Fresh Entry Possible"),
        short_text(_classification_note(row), 54),
    )


def _classification_note(row):
    if _as_bool(row.get("Reversal Warning")):
        return "Current scanner direction conflicts: EXIT / INVALIDATED"
    if _as_bool(row.get("Gap Up Old Trade")):
        return "Previous-day trade; option has gapped away from entry"
    if _as_bool(row.get("Strike Drifted")):
        return "Current ATM has moved away from the original ATM"
    if _as_bool(row.get("Entry Missed")):
        return "Entry already missed; do not treat as a fresh trade"
    return _pick(row, "Option Eligibility Note", "Trade Cautions", "Notes")


def _summary_frame(*frames):
    available = [frame for frame in frames if frame is not None and not frame.empty]
    if not available:
        return pd.DataFrame()
    combined = pd.concat(available, ignore_index=True, sort=False)
    keys = [column for column in ("Stock", "Option Symbol", "Signal Stage") if column in combined.columns]
    return combined.drop_duplicates(subset=keys, keep="first") if keys else combined


def _reason_bullets(row):
    candidates = []
    for name in (
        "Late Entry Reason",
        "Momentum Reason",
        "Why This Trade",
        "Trade Trigger",
        "Reason",
        "Reasons",
    ):
        value = _display(row.get(name, ""))
        if value == "-":
            continue
        candidates.extend(part.strip() for part in str(value).split(";") if part.strip())

    trend = _pick(row, "Stock Trend")
    action = _pick(row, "Action", "Stock Action")
    if trend != "-" or action != "-":
        candidates.append(f"Underlying view: {trend} / {action}")

    confluence = _pick(row, "OI Price Confluence")
    if confluence != "-":
        candidates.append(f"OI/price confluence: {confluence}")

    premium = _pick(row, "Premium Momentum")
    if premium != "-":
        candidates.append(f"Premium momentum: {premium}")

    score = _pick(row, "Signal Score")
    quality = _pick(row, "Trade Quality")
    if score != "-" or quality != "-":
        candidates.append(f"Signal score/quality: {score} / {quality}")

    unique = []
    for item in candidates:
        cleaned = " ".join(item.split())
        if cleaned and cleaned not in unique:
            unique.append(cleaned)
        if len(unique) == 3:
            break
    for fallback in (
        "Await the stated entry trigger before acting",
        "Respect the fixed stop loss and targets",
        "Recheck liquidity and bid/ask spread before entry",
    ):
        if len(unique) >= 3:
            break
        if fallback not in unique:
            unique.append(fallback)
    return unique[:3]


def _timeline_lines(value):
    lines = [line.strip() for line in str(value or "").splitlines() if line.strip()]
    return lines or ["No lifecycle transition recorded yet"]


def _write_premium_table(file, rows):
    file.write("OPTION PREMIUM ENTRY VIEW — FINAL ACTIONABLE ENTRY\n")
    file.write("Use Final Decision for action. Premium Location only describes the selected CE/PE price position.\n")
    write_table(
        file,
        (premium_row(row) for _, row in rows.iterrows()),
        PREMIUM_ENTRY_HEADERS,
    )
    file.write(
        "BUY NOW is permitted only when lifecycle, freshness, tradability, market hours and premium location all agree.\n\n"
    )


def _write_trade_card(file, row):
    action = _pick(row, "Action", "Stock Action")
    signal_type = _pick(row, "Signal Stage", "Signal Type")
    status = _pick(row, "Trade Status", "Status", "Lifecycle Status")
    current_ltp = _pick(row, "Current LTP", "LTP")
    current_pnl = _pick(row, "Current P&L")
    current_pnl_percent = _pick(row, "Current P&L %")

    file.write("TRADER VIEW\n")
    file.write(f"Stock            : {_pick(row, 'Stock')}\n")
    file.write(f"Sector           : {_pick(row, 'Sector')}\n")
    file.write(f"Signal Type      : {signal_type}\n")
    file.write(f"Action           : {action}\n")
    file.write(f"Trade Status     : {status}\n")
    file.write(f"Current Setup    : {_pick(row, 'Current Setup Status')}\n")
    file.write(f"Journey          : {_pick(row, 'Journey Status')}\n")
    file.write(f"Journey Note     : {_pick(row, 'Journey Note')}\n")
    file.write(
        f"Fresh Entry      : {'YES' if _as_bool(row.get('Fresh Entry Allowed')) else 'NO'}\n"
    )
    file.write(
        f"Entry Missed     : {'YES' if _as_bool(row.get('Entry Missed')) else 'NO'}\n"
    )
    if _as_bool(row.get("Gap Up Old Trade")):
        file.write("Old Trade Gap    : YES — do not chase as a fresh entry\n")
    if _as_bool(row.get("Strike Drifted")):
        file.write("Strike Drift     : YES — locked strike differs from current ATM\n")
    if _as_bool(row.get("Reversal Warning")):
        file.write("Reversal Warning: EXIT / INVALIDATED\n")
    file.write(f"Option Bias      : {_pick(row, 'Option Bias')}\n")
    file.write(f"Signal Time      : {_pick(row, 'Signal Created Time', 'Created At')}\n")
    file.write(f"Signal Age       : {_pick(row, 'Signal Age')}\n")
    file.write(
        f"Confidence       : {_pick(row, 'Confidence')} / "
        f"{_pick(row, 'Trade Quality')}\n"
    )
    file.write(f"Option           : {_pick(row, 'Option Symbol')}\n")
    file.write("\nOPTION PREMIUM ENTRY VIEW — FINAL ACTIONABLE ENTRY\n")
    file.write(f"Final Decision   : {_pick(row, 'premium_final_decision')}\n")
    file.write(f"Decision Reason  : {_pick(row, 'premium_decision_reason')}\n")
    file.write(f"Premium Now / EMA8: {_pick(row, 'premium_current')} / {_pick(row, 'premium_ema8')}\n")
    file.write(
        f"Support / Resistance: {_pick(row, 'premium_support')} / "
        f"{_pick(row, 'premium_resistance')}\n"
    )
    file.write(f"Premium Location: {_pick(row, 'premium_entry_status')}\n")
    file.write(
        f"Data Status / Age: {_pick(row, 'premium_data_status')} / "
        f"{_pick(row, 'premium_data_age')}\n"
    )
    file.write(f"Ideal Entry Zone : {_pick(row, 'premium_ideal_entry_zone')}\n")
    file.write(f"Entry Quality    : {_pick(row, 'premium_entry_quality')}\n")
    file.write(f"RR Now / Ideal   : {_pick(row, 'rr_now')} / {_pick(row, 'rr_ideal')}\n")
    file.write(f"Signal Time      : {_pick(row, 'premium_signal_time', 'Signal Created Time')}\n")
    file.write(f"Entry Time       : {_pick(row, 'premium_entry_time')}\n")
    file.write(f"Simple Note      : {_pick(row, 'premium_entry_note')}\n")
    file.write("\nFIXED TRADE PLAN\n")
    file.write(
        "Entry / SL / T1 / T2: "
        f"{_pick(row, 'Option Entry', 'Entry')} / {_pick(row, 'Option SL', 'SL')} / "
        f"{_pick(row, 'Option Target 1', 'Target', 'Target 1')} / "
        f"{_pick(row, 'Option Target 2', 'Target 2')}\n"
    )
    file.write(f"Current LTP      : {current_ltp}\n")
    if current_pnl != "-":
        file.write(f"Current P&L      : {current_pnl} ({current_pnl_percent}%)\n")
    if _pick(row, "Distance From Entry %") != "-":
        file.write(
            "Journey Distance : "
            f"Entry {_pick(row, 'Distance From Entry %')}% | "
            f"T1 {_pick(row, 'Distance To T1 %')}% | "
            f"SL {_pick(row, 'Distance To SL %')}%\n"
        )
    file.write("Why this setup:\n")
    for reason in _reason_bullets(row):
        file.write(f"  - {short_text(reason, 96)}\n")

    file.write("\nTECHNICAL DETAILS\n")
    file.write(f"Last Updated            : {_pick(row, 'Last Updated Time', 'Updated At')}\n")
    file.write(
        f"Underlying Entry / SL   : {_pick(row, 'Underlying Entry')} / "
        f"{_pick(row, 'Underlying Stop Loss', 'Underlying SL')}\n"
    )
    file.write(
        f"Underlying T1 / T2      : {_pick(row, 'Underlying Target')} / "
        f"{_pick(row, 'Underlying Target 2')}\n"
    )
    file.write(f"Relative Strength       : {_pick(row, 'Relative Strength')}\n")
    file.write(f"Volume Ratio            : {_pick(row, 'Volume Ratio')}\n")
    file.write(f"OI                      : {_pick(row, 'OI')}\n")
    file.write(f"OI Change               : {_pick(row, 'OI Change')}\n")
    file.write(f"PCR                     : {_pick(row, 'PCR')}\n")
    file.write(
        f"Premium Support / Res.  : {_pick(row, 'Premium Support')} / "
        f"{_pick(row, 'Premium Resistance')}\n"
    )
    file.write(f"Premium Momentum        : {_pick(row, 'Premium Momentum')}\n")
    file.write(
        f"Option Selection Logic  : {_pick(row, 'Selection Reason', 'Option Selection Logic')}\n"
    )
    file.write(
        f"Technical Diagnostics   : {_pick(row, 'Technical Diagnostics', 'OI Price Confluence', 'Reason')}\n"
    )
    file.write("Signal Timeline:\n")
    for event in _timeline_lines(row.get("Signal Timeline", "")):
        file.write(f"  {event}\n")
    file.write("\n" + "-" * 80 + "\n\n")


def _write_section(file, title, rows):
    file.write(f"{title}\n")
    file.write("-" * len(title) + "\n")
    if rows.empty:
        file.write("None\n\n")
        return
    for _, row in rows.iterrows():
        _write_trade_card(file, row)


def _write_text(path, title, results, errors, open_trades, closed_trades, expired):
    fresh = _fresh_rows(results)
    active_old = _active_old_rows(open_trades)
    missed = _missed_rows(results)
    reversals = _reversal_rows(open_trades)
    momentum = _momentum_rows(results)
    prepare_watch = _prepare_watch_rows(results)
    avoid = _avoid_rows(results)
    closed = _summary_frame(closed_trades, expired, _closed_result_rows(results))
    summary = _summary_frame(open_trades, results, closed)

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 80 + "\n")
        file.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        _write_premium_table(file, results)
        file.write("SIGNAL SUMMARY\n")
        write_table(file, (_summary_row(row) for _, row in summary.iterrows()), SUMMARY_HEADERS)
        file.write(
            "Fixed trades retain their original entry, stop loss and targets. "
            "Momentum setups are early opportunities, not confirmed trades.\n\n"
        )

        _write_section(file, "FRESH TRADES", fresh)
        _write_section(file, "ACTIVE OLD TRADES", active_old)
        _write_section(file, "MISSED / LATE ENTRIES", missed)
        _write_section(file, "REVERSAL WARNINGS", reversals)
        _write_section(file, "MOMENTUM SETUPS", momentum)
        _write_section(file, "PREPARE / WATCH", prepare_watch)
        _write_section(file, "AVOID", avoid)
        _write_section(file, "CLOSED TRADES", closed.tail(8).iloc[::-1])

        if errors:
            file.write("DATA ERRORS\n-----------\n")
            for error in errors:
                file.write(f"- {error}\n")


def _write_momentum_summary(results):
    momentum = _momentum_rows(results)
    momentum = momentum.sort_values("Signal Score", ascending=False)

    MOMENTUM_SUMMARY_TEXT.parent.mkdir(parents=True, exist_ok=True)
    with MOMENTUM_SUMMARY_TEXT.open("w", encoding="utf-8") as file:
        file.write("OPTION MOMENTUM SUMMARY\n")
        file.write("=" * 80 + "\n")
        file.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        file.write(
            "Early opportunities only. Momentum signals are not fixed or tracked "
            "until separately confirmed.\n\n"
        )
        file.write("MOMENTUM SUMMARY\n")
        write_table(
            file,
            (_summary_row(row) for _, row in momentum.iterrows()),
            SUMMARY_HEADERS,
        )
        _write_section(file, "MOMENTUM SETUPS", momentum)


def _as_bool(value):
    if value is None or pd.isna(value):
        return False
    if isinstance(value, str):
        return value.strip().upper() in ("TRUE", "1", "YES")
    return bool(value)


def _write_option_table(path, title, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 100 + "\n\n")
        write_table(file, (_summary_row(row) for _, row in rows.iterrows()), SUMMARY_HEADERS)


def _write_option_overview(path, title, results, open_trades, closed_trades):
    sections = (
        ("FRESH TRADES", _fresh_rows(results)),
        ("ACTIVE OLD TRADES", _active_old_rows(open_trades)),
        ("MISSED / LATE ENTRIES", _missed_rows(results)),
        ("REVERSAL WARNINGS", _reversal_rows(open_trades)),
        ("CLOSED TRADES", closed_trades.tail(8).iloc[::-1]),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 100 + "\n\n")
        _write_premium_table(file, results)
        for section, rows in sections:
            file.write(f"{section}\n")
            write_table(file, (_summary_row(row) for _, row in rows.iterrows()), SUMMARY_HEADERS)


def _archive(paths):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = OPTION_HISTORY_DIR / timestamp
    destination.mkdir(parents=True, exist_ok=True)
    for path in paths:
        if not path.exists():
            continue
        try:
            relative = path.relative_to(OPTIONS_LIVE_DIR)
        except ValueError:
            relative = path.name
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return destination


def _remove_stale_reports():
    for path in (
        OPTION_DASHBOARD_TEXT,
        OPTION_WATCHLIST_TEXT,
        INDEX_OPTION_DASHBOARD_TEXT,
        INDEX_OPTION_WATCHLIST_TEXT,
    ):
        try:
            path.unlink()
        except FileNotFoundError:
            continue


def write_v2_reports(results, errors=None):
    errors = errors or []
    results, open_trades, closed_trades = update_trade_state(results)
    results = apply_premium_decisions(results)
    open_trades = apply_premium_decisions(open_trades)
    closed_trades = apply_premium_decisions(closed_trades)
    results = enrich_journey(results)
    open_trades = enrich_journey(open_trades)
    closed_trades = enrich_journey(closed_trades)

    stock_results = _asset_rows(results, "STOCK")
    index_results = _asset_rows(results, "INDEX")
    stock_open = _asset_rows(open_trades, "STOCK")
    index_open = _asset_rows(open_trades, "INDEX")
    stock_closed = _asset_rows(closed_trades, "STOCK")
    index_closed = _asset_rows(closed_trades, "INDEX")
    stock_expired = apply_premium_decisions(recent_expired_signals("STOCK"))
    index_expired = apply_premium_decisions(recent_expired_signals("INDEX"))

    OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    INDEX_OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    stock_results.to_csv(OPTION_SIGNALS_CSV, index=False)
    index_results.to_csv(INDEX_OPTION_SIGNALS_CSV, index=False)
    write_premium_entry_reports(results)

    _write_text(
        OPTION_SIGNALS_TEXT,
        "EQUITY OPTION ENGINE V2",
        stock_results,
        errors,
        stock_open,
        stock_closed,
        stock_expired,
    )
    _write_text(
        INDEX_OPTION_SIGNALS_TEXT,
        "INDEX OPTION ENGINE V2",
        index_results,
        errors,
        index_open,
        index_closed,
        index_expired,
    )
    _write_momentum_summary(results)
    if results.empty:
        watchlist = results
    else:
        active = results["Active"].fillna(False).map(_as_bool)
        stages = _signal_types(results)
        watchlist = results[
            ~active
            | stages.str.contains("MOMENTUM")
            | stages.isin(("LATE ENTRY", "AVOID"))
            | _flag(results, "Entry Missed")
            | _flag(results, "Reversal Warning")
        ]
    _write_option_overview(
        OPTION_OVERVIEW_TEXT,
        "OPTION ENGINE OVERVIEW",
        results,
        open_trades,
        closed_trades,
    )
    _write_option_table(OPTION_ROOT_WATCHLIST_TEXT, "OPTION WATCHLIST", watchlist)
    _remove_stale_reports()

    paths = (
        OPTION_SIGNALS_CSV,
        OPTION_SIGNALS_TEXT,
        INDEX_OPTION_SIGNALS_CSV,
        INDEX_OPTION_SIGNALS_TEXT,
        MOMENTUM_SUMMARY_TEXT,
        OPTION_OVERVIEW_TEXT,
        OPTION_ROOT_WATCHLIST_TEXT,
        PREMIUM_ENTRY_TEXT,
        PREMIUM_ENTRY_CSV,
    )
    return paths, _archive(paths)
