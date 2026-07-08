"""Compact report for locked option trades."""

from pathlib import Path

import pandas as pd

from option_engine.journey import enrich_journey
from option_engine.trade_tracker import load_trade_state
from reports.table_formatter import write_table


OUTPUT_FILE = Path("output/live/tracked_trades.txt")
HEADERS = (
    "Trade ID", "Stock", "Type", "Option", "Signal Time", "Entry", "SL",
    "T1", "T2", "Current", "Status", "P&L %", "Journey", "Fresh?", "Setup",
    "Flags",
)


def _bool(value):
    if value is None or pd.isna(value):
        return False
    return str(value).strip().upper() in ("TRUE", "1", "YES")


def _flags(trade):
    labels = []
    if _bool(trade.get("Entry Missed")):
        labels.append("ENTRY MISSED")
    if _bool(trade.get("Gap Up Old Trade")):
        labels.append("GAP-UP OLD")
    if _bool(trade.get("Strike Drifted")):
        labels.append("STRIKE DRIFT")
    if _bool(trade.get("Reversal Warning")):
        labels.append("REVERSAL")
    return ", ".join(labels) or "-"


def _row(trade):
    return (
        trade.get("Trade ID", "-"),
        trade.get("Stock", "-"),
        trade.get("CE/PE", "-"),
        trade.get("Option Symbol", "-"),
        trade.get("Signal Created Time", "-"),
        trade.get("Entry", "-"),
        trade.get("SL", "-"),
        trade.get("Target", "-"),
        trade.get("Target 2", "-"),
        trade.get("Current LTP", "-"),
        trade.get("Status", "-"),
        trade.get("Current P&L %", "-"),
        trade.get("Journey Status", "-"),
        trade.get("Fresh Entry Possible", "-"),
        trade.get("Current Setup Status", "-"),
        _flags(trade),
    )


def _section(file, title, trades):
    file.write(f"{title}\n")
    write_table(file, (_row(row) for _, row in trades.iterrows()), HEADERS)


def write_tracked_trades(trades=None):
    trades = load_trade_state() if trades is None else trades
    trades = enrich_journey(trades)
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not trades.empty:
        trades = trades.sort_values("Signal Created Time", ascending=False).head(50)
    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("TRACKED TRADES\n")
        file.write("=" * 100 + "\n\n")
        setup = trades.get(
            "Current Setup Status", pd.Series("", index=trades.index)
        ).fillna("").astype(str).str.upper()
        _section(file, "FRESH TRADES", trades[setup.eq("FRESH TRADABLE")])
        _section(file, "ACTIVE OLD TRADES", trades[setup.eq("ACTIVE OLD TRADE")])
        _section(file, "MISSED / LATE ENTRIES", trades[setup.eq("MISSED / LATE ENTRY")])
        # Terminal reversals belong in one place only; do not repeat the same
        # trade as both a warning and a closed trade.
        _section(file, "REVERSAL WARNINGS", trades.iloc[0:0])
        _section(
            file, "CLOSED TRADES",
            trades[setup.isin(("CLOSED", "EXIT / INVALIDATED"))],
        )
    return OUTPUT_FILE
