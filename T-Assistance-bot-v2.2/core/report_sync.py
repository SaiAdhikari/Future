"""Refresh scanner-facing reports after option trade lifecycle updates."""

from pathlib import Path
import re

import pandas as pd

from core.report_consistency import validate_report_consistency
from reports.writers.csv_writer import dataframe_to_results
from reports.writers.dashboard_writer import write_dashboard
from reports.writers.watchlist_writer import write_watchlist
from scanner.signal_normalizer import apply_registry_to_frame


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCANNER_CSV = PROJECT_ROOT / "output" / "live" / "scanner.csv"
SCANNER_TEXT = PROJECT_ROOT / "output" / "live" / "scanner.txt"
INDEX_CSV = PROJECT_ROOT / "output" / "live" / "index_summary.csv"
SYMBOL_HEADER = re.compile(r"^([A-Z0-9&.\-]+)\s+\(.+\)$")


def _load_market_results():
    if not INDEX_CSV.exists():
        return {}
    try:
        frame = pd.read_csv(INDEX_CSV)
    except (pd.errors.EmptyDataError, OSError):
        return {}
    results = {}
    for _, row in frame.iterrows():
        name = str(row.get("Index", "")).strip()
        if not name:
            continue
        results[name] = {
            "name": name,
            "trend": row.get("Trend", ""),
            "change": float(row.get("Change", 0) or 0),
            "close": row.get("Close", ""),
            "day_high": row.get("Day High", ""),
            "day_low": row.get("Day Low", ""),
        }
    return results


def _update_scanner_text(records):
    if not SCANNER_TEXT.exists():
        return
    by_symbol = {str(row["symbol"]).upper(): row for row in records}
    current = None
    output = []
    for line in SCANNER_TEXT.read_text(encoding="utf-8", errors="replace").splitlines():
        match = SYMBOL_HEADER.match(line.strip())
        if match:
            current = by_symbol.get(match.group(1).upper())
        if current:
            prefix = line.split(":", 1)[0].strip() if ":" in line else ""
            if prefix == "Status / Action":
                raw_status = str(current.get("status", ""))
                line = f"Status / Action    : {raw_status} / {current['action']}"
            elif prefix == "Signal Stage":
                line = f"Signal Stage       : {current['signal_stage']}"
            elif prefix == "Trade Status":
                line = f"Trade Status       : {current['trade_status']}"
            elif prefix == "Option Bias":
                line = f"Option Bias        : {current['option_bias']}"
            elif prefix == "Signal Time / Age":
                line = (
                    f"Signal Time / Age  : {current['signal_created_time']} / "
                    f"{current['signal_age']}"
                )
        output.append(line)
    SCANNER_TEXT.write_text("\n".join(output) + "\n", encoding="utf-8")


def synchronize_normalized_reports():
    """Apply canonical tracker updates to scanner.csv and its text views."""

    if not SCANNER_CSV.exists():
        return validate_report_consistency(PROJECT_ROOT)
    try:
        scanner = pd.read_csv(SCANNER_CSV)
    except pd.errors.EmptyDataError:
        return validate_report_consistency(PROJECT_ROOT)
    scanner = apply_registry_to_frame(scanner)
    scanner.to_csv(SCANNER_CSV, index=False)
    records = dataframe_to_results(scanner)
    _update_scanner_text(records)
    write_dashboard(records, _load_market_results())
    write_watchlist(records)
    return validate_report_consistency(PROJECT_ROOT)
