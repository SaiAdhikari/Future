"""Readable V2 signal, lifecycle, and momentum reports."""

from datetime import datetime
import shutil

import pandas as pd

from reports.table_formatter import short_text, write_table
from option_engine.option_config import (
    INDEX_OPTION_DASHBOARD_TEXT,
    INDEX_OPTION_SIGNALS_CSV,
    INDEX_OPTION_SIGNALS_TEXT,
    INDEX_OPTION_WATCHLIST_TEXT,
    MOMENTUM_SUMMARY_TEXT,
    OPTION_DASHBOARD_TEXT,
    OPTION_HISTORY_DIR,
    OPTION_OVERVIEW_TEXT,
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


def _asset_rows(frame, asset_type):
    if frame.empty or "Asset Type" not in frame.columns:
        return frame.iloc[0:0].copy()
    return frame[
        frame["Asset Type"].astype(str).str.upper() == str(asset_type).upper()
    ].copy()


def _momentum_rows(frame):
    return frame[_signal_types(frame).str.contains("MOMENTUM")] if not frame.empty else frame


SUMMARY_HEADERS = (
    "STOCK", "SIGNAL STAGE", "ACTION", "TRADE STATUS", "OPTION BIAS",
    "OPTION", "ENTRY", "SCORE", "CONF.",
)


def _confirmed_rows(frame):
    if frame.empty:
        return frame
    has_trade = frame.get("Trade ID", pd.Series("", index=frame.index)).fillna("").astype(str).ne("")
    return frame[_signal_types(frame).str.startswith("CONFIRMED") & ~has_trade]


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
    return frame[_signal_types(frame).isin(("CLOSED", "EXPIRED"))]


def _summary_row(row):
    return (
        _pick(row, "Stock"),
        _pick(row, "Signal Stage", "Signal Type"),
        _pick(row, "Action", "Stock Action"),
        _pick(row, "Trade Status", "Status", "Lifecycle Status"),
        _pick(row, "Option Bias"),
        _pick(row, "Option Symbol"),
        _pick(row, "Option Entry", "Entry"),
        _pick(row, "Signal Score"),
        _pick(row, "Confidence"),
    )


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
    file.write(f"Option Bias      : {_pick(row, 'Option Bias')}\n")
    file.write(f"Signal Time      : {_pick(row, 'Signal Created Time', 'Created At')}\n")
    file.write(f"Signal Age       : {_pick(row, 'Signal Age')}\n")
    file.write(
        f"Confidence       : {_pick(row, 'Confidence')} / "
        f"{_pick(row, 'Trade Quality')}\n"
    )
    file.write(f"Option           : {_pick(row, 'Option Symbol')}\n")
    file.write(
        "Entry / SL / T1 / T2: "
        f"{_pick(row, 'Option Entry', 'Entry')} / {_pick(row, 'Option SL', 'SL')} / "
        f"{_pick(row, 'Option Target 1', 'Target', 'Target 1')} / "
        f"{_pick(row, 'Option Target 2', 'Target 2')}\n"
    )
    file.write(f"Current LTP      : {current_ltp}\n")
    if current_pnl != "-":
        file.write(f"Current P&L      : {current_pnl} ({current_pnl_percent}%)\n")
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
    confirmed = _confirmed_rows(results)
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
        file.write("SIGNAL SUMMARY\n")
        write_table(file, (_summary_row(row) for _, row in summary.iterrows()), SUMMARY_HEADERS)
        file.write(
            "Fixed trades retain their original entry, stop loss and targets. "
            "Momentum setups are early opportunities, not confirmed trades.\n\n"
        )

        _write_section(file, "CONFIRMED TRADES", confirmed)
        _write_section(file, "MOMENTUM SETUPS", momentum)
        _write_section(file, "PREPARE / WATCH", prepare_watch)
        _write_section(file, "AVOID", avoid)
        _write_section(file, "TRACKED OPEN TRADES", open_trades)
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
        OPTION_OVERVIEW_TEXT,
    ):
        try:
            path.unlink()
        except FileNotFoundError:
            continue


def write_v2_reports(results, errors=None):
    errors = errors or []
    results, open_trades, closed_trades = update_trade_state(results)

    stock_results = _asset_rows(results, "STOCK")
    index_results = _asset_rows(results, "INDEX")
    stock_open = _asset_rows(open_trades, "STOCK")
    index_open = _asset_rows(open_trades, "INDEX")
    stock_closed = _asset_rows(closed_trades, "STOCK")
    index_closed = _asset_rows(closed_trades, "INDEX")
    stock_expired = recent_expired_signals("STOCK")
    index_expired = recent_expired_signals("INDEX")

    OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    INDEX_OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    stock_results.to_csv(OPTION_SIGNALS_CSV, index=False)
    index_results.to_csv(INDEX_OPTION_SIGNALS_CSV, index=False)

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
    _remove_stale_reports()

    paths = (
        OPTION_SIGNALS_CSV,
        OPTION_SIGNALS_TEXT,
        INDEX_OPTION_SIGNALS_CSV,
        INDEX_OPTION_SIGNALS_TEXT,
        MOMENTUM_SUMMARY_TEXT,
    )
    return paths, _archive(paths)
