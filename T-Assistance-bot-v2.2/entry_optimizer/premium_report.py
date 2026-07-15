"""Simple premium-entry report for selected CE/PE contracts."""

import pandas as pd

from entry_optimizer.premium_decision import (
    PREMIUM_DECISION_FIELDS,
    apply_premium_decisions,
)
from option_engine.option_config import OPTIONS_LIVE_DIR
from reports.table_formatter import short_text, write_table


OUTPUT_DIR = OPTIONS_LIVE_DIR
TEXT_FILE = OUTPUT_DIR / "premium_entry_signals.txt"
CSV_FILE = OUTPUT_DIR / "premium_entry_signals.csv"

HEADERS = (
    "Stock", "Stage", "Option", "Current Premium", "EMA8", "Support",
    "Resistance", "Entry Style", "Ideal Entry", "Quality", "RR Now",
    "RR Ideal", "Premium Location", "Final Decision", "Data", "Age",
    "Lifecycle", "Trade Quality", "Next Stage", "Signal Time", "Entry Time",
)


def premium_row(row):
    return (
        row.get("Stock", "-"),
        row.get("Signal Stage", row.get("Signal Type", "-")),
        row.get("Option Symbol", "-"),
        row.get("premium_current", "-"),
        row.get("premium_ema8", "-"),
        row.get("premium_support", "-"),
        row.get("premium_resistance", "-"),
        row.get("premium_entry_style", "-"),
        row.get("premium_ideal_entry_zone", "-"),
        row.get("premium_entry_quality", "-"),
        row.get("rr_now", "-"),
        row.get("rr_ideal", "-"),
        row.get("premium_entry_status", "-"),
        row.get("premium_final_decision", "-"),
        row.get("premium_data_status", "-"),
        row.get("premium_data_age", "-"),
        row.get("signal_lifecycle_stage", "-"),
        row.get("signal_trade_quality", "-"),
        row.get("signal_expected_next_stage", "-"),
        row.get("premium_signal_time", row.get("Signal Created Time", "-")),
        row.get("premium_entry_time", "-"),
    )


def write_premium_entry_reports(results):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    columns = [
        "Stock", "Signal Stage", "Option Symbol", "CE/PE",
        "premium_current", "premium_ema8", "premium_support",
        "premium_resistance", "premium_ideal_entry_zone",
        "premium_entry_style", "premium_entry_status",
        "premium_entry_quality", "rr_now", "rr_ideal",
        "premium_entry_note", "premium_signal_time", "premium_entry_time",
        "premium_candle_time", "premium_entry_trigger",
        *PREMIUM_DECISION_FIELDS,
    ]
    frame = results.copy() if results is not None else pd.DataFrame()
    for column in columns:
        if column not in frame.columns:
            frame[column] = ""
    frame = apply_premium_decisions(frame)
    frame.loc[:, columns].to_csv(CSV_FILE, index=False)

    with TEXT_FILE.open("w", encoding="utf-8") as file:
        file.write("OPTION PREMIUM ENTRY VIEW — FINAL ACTIONABLE ENTRY\n")
        file.write("=" * 110 + "\n")
        file.write("Premium Location describes price position. Final Decision applies lifecycle, tradability, freshness and market-hours safety.\n")
        file.write("Signal Time is original. Entry Time is the first observed BUY NOW time and can never predate the signal.\n\n")
        write_table(
            file,
            (premium_row(row) for _, row in frame.iterrows()),
            HEADERS,
        )
        file.write("SIMPLE REASONS\n")
        for _, row in frame.iterrows():
            file.write(
                f"- {row.get('Stock', '-')}: "
                f"{short_text(row.get('premium_decision_reason', '-'), 100)} "
                f"Premium view: {short_text(row.get('premium_entry_note', '-'), 80)}\n"
            )
    return TEXT_FILE, CSV_FILE
