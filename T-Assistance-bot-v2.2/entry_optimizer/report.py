"""Dedicated Entry Optimizer signal report."""

from pathlib import Path

import pandas as pd

from reports.table_formatter import write_table


OUTPUT_DIR = Path("output/live/entry_optimizer")
TEXT_FILE = OUTPUT_DIR / "signals.txt"
CSV_FILE = OUTPUT_DIR / "signals.csv"
HEADERS = (
    "Stock", "Signal", "Action", "Underlying Entry Style", "Underlying Ideal Zone",
    "Underlying Current", "Distance %", "Underlying Quality", "Underlying Status",
    "RR Now", "RR After Pullback",
)
CSV_COLUMNS = (
    "Stock", "Signal", "Action", "Underlying Entry Style", "Underlying Ideal Zone",
    "Underlying Current", "Distance %", "Underlying Quality", "RR Now",
    "RR After Pullback", "Underlying Status", "Underlying Trigger",
    "Underlying Reference", "Reason",
)


def _record(stock):
    return {
        "Stock": stock.get("symbol", "-"),
        "Signal": stock.get("signal_stage", stock.get("trend", "-")),
        "Action": stock.get("action", "-"),
        "Underlying Entry Style": stock.get("entry_style", "-"),
        "Underlying Ideal Zone": stock.get("ideal_entry_zone", "-"),
        "Underlying Current": stock.get("current_price", stock.get("close", "-")),
        "Distance %": stock.get("entry_distance_pct", "-"),
        "Underlying Quality": stock.get("entry_quality", "-"),
        "RR Now": stock.get("rr_now", "-"),
        "RR After Pullback": stock.get("rr_after_pullback", "-"),
        "Underlying Status": stock.get("entry_status", "-"),
        "Underlying Trigger": stock.get("entry_trigger", "-"),
        "Underlying Reference": stock.get("entry_reference", "-"),
        "Reason": stock.get("entry_reason", "-"),
    }


def _row(record):
    return tuple(record[column] for column in HEADERS)


def write_entry_reports(results):
    records = [_record(stock) for stock in results]
    frame = pd.DataFrame(records, columns=list(CSV_COLUMNS))
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    frame.to_csv(CSV_FILE, index=False)
    with TEXT_FILE.open("w", encoding="utf-8") as file:
        file.write("UNDERLYING ENTRY VIEW — REFERENCE ONLY — NOT OPTION ENTRY\n")
        file.write("=" * 100 + "\n")
        file.write("This uses stock-price levels only. For an option trade, open options/premium_entry_signals.txt.\n\n")
        file.write("RR values are execution estimates; original scanner targets are unchanged.\n\n")
        write_table(file, (_row(record) for record in records), HEADERS)
    return TEXT_FILE, CSV_FILE
