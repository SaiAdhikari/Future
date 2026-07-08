"""Clean, synchronized reports for the rule-based V1.2 engine."""

import pandas as pd

from reports.table_formatter import display, short_text, write_table
from option_engine.option_config import (
    INDEX_OPTION_DASHBOARD_TEXT,
    INDEX_OPTION_SIGNALS_CSV,
    INDEX_OPTION_SIGNALS_TEXT,
    INDEX_OPTION_WATCHLIST_TEXT,
    OPTION_DASHBOARD_TEXT,
    OPTION_OVERVIEW_TEXT,
    OPTION_ROOT_WATCHLIST_TEXT,
    OPTION_SIGNAL_COLUMNS,
    OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_TEXT,
    OPTION_WATCHLIST_TEXT,
)


SUMMARY_HEADERS = (
    "STOCK", "SIGNAL STAGE", "ACTION", "TRADE STATUS", "OPTION BIAS",
    "OPTION", "SCORE", "QUALITY", "CONF.",
)


def _types(frame):
    return frame["Signal Stage"].fillna("").astype(str).str.upper()


def _statuses(frame):
    return frame["Trade Status"].fillna("").astype(str).str.upper()


def _summary_row(row):
    return (
        display(row.get("Stock")),
        display(row.get("Signal Stage")),
        display(row.get("Action")),
        display(row.get("Trade Status")),
        display(row.get("Option Bias")),
        display(row.get("Suggested Option")),
        display(row.get("Option Signal Score")),
        display(row.get("Trade Quality")),
        display(row.get("Signal Confidence")),
    )


def _write_signal(file, row):
    label = "Index" if row["Asset Type"] == "INDEX" else "Stock"
    file.write("TRADER VIEW\n")
    file.write(f"{label:<17}: {display(row['Stock'])}\n")
    file.write(f"Signal Type      : {display(row['Signal Stage'])}\n")
    file.write(f"Action           : {display(row['Action'])}\n")
    file.write(f"Trade Status     : {display(row['Trade Status'])}\n")
    file.write(f"Option Bias      : {display(row['Option Bias'])}\n")
    file.write(f"Suggested Option : {display(row['Suggested Option'])}\n")
    file.write(
        f"Score / Confidence: {display(row['Option Signal Score'])} / "
        f"{display(row['Trade Quality'])} / {display(row['Signal Confidence'])}\n"
    )

    file.write("\nTECHNICAL DETAILS\n")
    file.write(f"Trend             : {display(row['Stock Trend'])}\n")
    file.write(
        f"Underlying Entry  : {display(row['Underlying Entry'])}\n"
        f"Underlying SL     : {display(row['Underlying Stop Loss'])}\n"
        f"Underlying Target : {display(row['Underlying Target'])}\n"
    )
    file.write(f"Risk / Reward     : {display(row['Risk Reward'])}\n")
    file.write(f"Reason            : {short_text(row['Reason'], 110)}\n")
    file.write("-" * 80 + "\n\n")


def _write_section(file, title, rows):
    file.write(f"{title}\n")
    file.write("-" * len(title) + "\n")
    if rows.empty:
        file.write("None\n\n")
        return
    for _, row in rows.iterrows():
        _write_signal(file, row)


def _write_asset_report(path, title, signals):
    types = _types(signals) if not signals.empty else pd.Series("", index=signals.index)
    statuses = _statuses(signals) if not signals.empty else pd.Series("", index=signals.index)
    tracked_mask = statuses.isin(("ACTIVE", "TARGET 1 HIT"))
    closed_mask = types.isin(("CLOSED", "EXPIRED")) | statuses.isin(
        ("TARGET 2 HIT", "SL HIT", "EXPIRED", "CLOSED", "INVALIDATED")
    )
    confirmed_mask = types.str.startswith("CONFIRMED") & ~tracked_mask & ~closed_mask
    momentum_mask = types.str.contains("MOMENTUM") & ~tracked_mask & ~closed_mask
    avoid_mask = types.eq("AVOID") & ~closed_mask
    used = tracked_mask | closed_mask | confirmed_mask | momentum_mask | avoid_mask
    prepare_watch_mask = ~used

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 80 + "\n\n")
        file.write("SIGNAL SUMMARY\n")
        write_table(file, (_summary_row(row) for _, row in signals.iterrows()), SUMMARY_HEADERS)
        _write_section(file, "CONFIRMED TRADES", signals[confirmed_mask])
        _write_section(file, "MOMENTUM SETUPS", signals[momentum_mask])
        _write_section(file, "PREPARE / WATCH", signals[prepare_watch_mask])
        _write_section(file, "AVOID", signals[avoid_mask])
        _write_section(file, "TRACKED OPEN TRADES", signals[tracked_mask])
        _write_section(file, "CLOSED TRADES", signals[closed_mask])


def _overview_row(row):
    return (
        display(row.get("Stock")), display(row.get("Signal Stage")),
        display(row.get("Suggested Option")), "-", "-", "-", "-",
        display(row.get("Option Signal Score")), display(row.get("Trade Quality")),
        display(row.get("Trade Status")), "V1 underlying-only plan",
    )


def _write_overview(path, title, signals):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 100 + "\n\n")
        write_table(
            file,
            (_overview_row(row) for _, row in signals.iterrows()),
            ("Stock", "Stage", "Option", "Entry", "SL", "T1", "T2", "Score", "Quality", "Status", "Note"),
        )


def _remove_stale_reports():
    stale_paths = (
        OPTION_DASHBOARD_TEXT,
        OPTION_WATCHLIST_TEXT,
        INDEX_OPTION_DASHBOARD_TEXT,
        INDEX_OPTION_WATCHLIST_TEXT,
    )
    for path in stale_paths:
        try:
            path.unlink()
        except FileNotFoundError:
            continue


def write_option_reports(signals, active, watchlist):
    del active, watchlist  # Grouping is driven only by normalized fields in signals.
    stock_signals = signals[signals["Asset Type"] == "STOCK"]
    index_signals = signals[signals["Asset Type"] == "INDEX"]

    OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    INDEX_OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    stock_signals.loc[:, list(OPTION_SIGNAL_COLUMNS)].to_csv(OPTION_SIGNALS_CSV, index=False)
    index_signals.loc[:, list(OPTION_SIGNAL_COLUMNS)].to_csv(
        INDEX_OPTION_SIGNALS_CSV,
        index=False,
    )

    _write_asset_report(OPTION_SIGNALS_TEXT, "EQUITY STOCK OPTION SIGNALS", stock_signals)
    _write_asset_report(INDEX_OPTION_SIGNALS_TEXT, "INDEX OPTION SIGNALS", index_signals)
    _write_overview(OPTION_OVERVIEW_TEXT, "OPTION ENGINE OVERVIEW", signals)
    watch = signals[
        signals["Suggested Option"].fillna("").astype(str).eq("")
        | signals["Signal Stage"].fillna("").astype(str).str.contains("MOMENTUM|LATE|AVOID")
    ]
    _write_overview(OPTION_ROOT_WATCHLIST_TEXT, "OPTION WATCHLIST", watch)
    _remove_stale_reports()

    return (
        OPTION_SIGNALS_CSV,
        OPTION_SIGNALS_TEXT,
        INDEX_OPTION_SIGNALS_CSV,
        INDEX_OPTION_SIGNALS_TEXT,
    )
