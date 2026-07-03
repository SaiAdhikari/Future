"""Trader-friendly master summary assembled from generated live outputs."""

from pathlib import Path

import pandas as pd

from option_engine.option_config import (
    INDEX_OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_CSV,
)
from option_engine.trade_tracker import load_trade_state
from reports.table_formatter import short_text, write_table
from reports.writers.market_writer import calculate_market_bias


LIVE_DIR = Path("output/live")
OUTPUT_FILE = LIVE_DIR / "TODAY.txt"
SCANNER_FILE = LIVE_DIR / "scanner.csv"
INDEX_FILE = LIVE_DIR / "index_summary.csv"


def _read(path):
    if not Path(path).exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except (pd.errors.EmptyDataError, OSError):
        return pd.DataFrame()


def _value(row, *names, default="-"):
    for name in names:
        value = row.get(name, "")
        if value is not None and str(value) not in ("", "nan", "<NA>", "None"):
            return value
    return default


def _bool(value):
    if value is None or pd.isna(value):
        return False
    return str(value).strip().upper() in ("TRUE", "1", "YES")


def _metric(row, primary, fallback="", default="-"):
    value = _value(row, primary, default="")
    if value != "":
        return value
    return _value(row, fallback, default=default) if fallback else default


def _flag(frame, column):
    if frame.empty or column not in frame.columns:
        return pd.Series(False, index=frame.index)
    return frame[column].map(_bool)


def _trade_flags(row):
    labels = []
    if _bool(row.get("Entry Missed")):
        labels.append("ENTRY MISSED")
    if _bool(row.get("Gap Up Old Trade")):
        labels.append("GAP-UP OLD")
    if _bool(row.get("Strike Drifted")):
        labels.append("STRIKE DRIFT")
    return ", ".join(labels) or "-"


def _market(indexes):
    values = {}
    for _, row in indexes.iterrows():
        name = str(row.get("Index", "")).upper()
        values[name] = {
            "change": float(row.get("Change", 0) or 0),
            "trend": row.get("Trend", ""),
        }
    return values


def _trading_style(market):
    if not market:
        return "Stock-specific momentum"
    changes = [float(value["change"]) for value in market.values()]
    bias = calculate_market_bias(market)
    if all(abs(change) < 0.30 for change in changes):
        return "Sideways / avoid"
    if bias == "BEARISH":
        return "Bearish momentum"
    if bias == "BULLISH" and sum(abs(change) for change in changes) / len(changes) >= 0.60:
        return "Trend day"
    return "Stock-specific momentum"


def _option_rows():
    scanner_time = SCANNER_FILE.stat().st_mtime if SCANNER_FILE.exists() else 0
    paths = (OPTION_SIGNALS_CSV, INDEX_OPTION_SIGNALS_CSV)
    frames = [
        _read(path)
        for path in paths
        if Path(path).exists() and Path(path).stat().st_mtime + 5 >= scanner_time
    ]
    frames = [frame for frame in frames if not frame.empty]
    return pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()


def write_today():
    scanner = _read(SCANNER_FILE)
    indexes = _read(INDEX_FILE)
    options = _option_rows()
    trades = load_trade_state()
    market = _market(indexes)
    bias = calculate_market_bias(market)

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("TRADING ASSISTANT — TODAY\n")
        file.write("=" * 100 + "\n\n")

        file.write("1. MARKET STATUS\n")
        market_rows = [
            (name, value["trend"], f"{value['change']:+.2f}%")
            for name, value in market.items()
        ]
        write_table(file, market_rows, ("Index", "Trend", "Change"))
        write_table(
            file,
            ((bias, _trading_style(market)),),
            ("Market Bias", "Best Trading Style Today"),
        )

        file.write("2. STRONG SECTORS\n")
        sector_rows = []
        if not scanner.empty:
            grouped = scanner.groupby("Sector", dropna=False)
            for sector, rows in grouped:
                avg_rank = pd.to_numeric(rows["Rank"], errors="coerce").mean()
                avg_strength = pd.to_numeric(rows["Strength"], errors="coerce").mean()
                bullish = rows["Trend"].astype(str).str.contains("BULLISH").sum()
                bearish = rows["Trend"].astype(str).str.contains("BEARISH").sum()
                view = "BULLISH" if avg_rank >= 40 else "BEARISH" if avg_rank <= -40 else "MIXED"
                sector_rows.append(
                    (sector, f"{avg_rank:.1f}", f"{avg_strength:.1f}", bullish, bearish, view)
                )
            sector_rows.sort(key=lambda row: float(row[1]), reverse=True)
        write_table(
            file, sector_rows,
            ("Sector", "Avg Rank", "Avg Strength", "Bullish", "Bearish", "View"),
        )

        file.write("3. OPTION PREMIUM ENTRY VIEW — FINAL ACTIONABLE ENTRY\n")
        file.write("Use this section to decide BUY NOW or WAIT for the selected CE/PE premium.\n")
        file.write("A fresh stock signal can still say WAIT here; that means keep the setup but do not chase the premium.\n")
        premium_rows = []
        if not options.empty:
            for _, row in options.iterrows():
                premium_rows.append(
                    (
                        row.get("Stock", "-"), _value(row, "Signal Stage", "Signal Type"),
                        _value(row, "Option Symbol", "Suggested Option"),
                        _value(row, "premium_current", "LTP"),
                        _value(row, "premium_ema8"), _value(row, "premium_support"),
                        _value(row, "premium_resistance"),
                        _value(row, "premium_entry_style"),
                        _value(row, "premium_ideal_entry_zone"),
                        _value(row, "premium_entry_quality"),
                        _value(row, "rr_now"), _value(row, "rr_ideal"),
                        _value(row, "premium_entry_status"),
                        _value(row, "premium_signal_time", "Signal Created Time"),
                        _value(row, "premium_entry_time"),
                    )
                )
        write_table(
            file, premium_rows,
            (
                "Stock", "Stage", "Option", "Current Premium", "EMA8", "Support",
                "Resistance", "Entry Style", "Ideal Entry", "Quality", "RR Now",
                "RR Ideal", "Status", "Signal Time", "Entry Time",
            ),
        )

        file.write("4. UNDERLYING ENTRY VIEW — REFERENCE ONLY — NOT OPTION ENTRY\n")
        entry_rows = []
        if not scanner.empty and "Entry Style" in scanner.columns:
            directional = scanner[scanner["Action"].astype(str).str.upper().isin(("BUY", "SELL"))]
            for _, row in directional.iterrows():
                entry_rows.append(
                    (
                        row.get("Stock", "-"), row.get("Signal Stage", "-"),
                        row.get("Action", "-"), row.get("Entry Style", "-"),
                        row.get("Ideal Entry Zone", "-"), row.get("Current Price", row.get("Close", "-")),
                        row.get("Distance %", "-"), row.get("Entry Quality", "-"),
                        row.get("Entry Status", "-"), row.get("RR Now", "-"),
                        row.get("RR After Pullback", "-"),
                    )
                )
        write_table(
            file, entry_rows,
            (
                "Stock", "Signal", "Action", "Underlying Style",
                "Underlying Ideal Zone", "Stock Price", "Distance %",
                "Underlying Quality", "Underlying Status", "RR Now",
                "RR After Pullback",
            ),
        )

        file.write("5. FRESH TRADES\n")
        fresh_rows = []
        if not options.empty:
            for _, row in options[_flag(options, "Fresh Entry Allowed")].iterrows():
                fresh_rows.append(
                    (
                        row.get("Stock", "-"), row.get("Sector", "-"),
                        _value(row, "Signal Stage", "Signal Type"),
                        _value(row, "Action", "Stock Action"),
                        _value(row, "Option Symbol", "Suggested Option"),
                        _value(row, "Option Entry", "Entry"),
                        _value(row, "Option SL", "SL"),
                        _value(row, "Option Target 1", "Target"),
                        _value(row, "Option Target 2", "Target 2"),
                        _value(row, "Signal Score", "Option Signal Score"),
                        _value(row, "Current Setup Status", default="FRESH TRADABLE"),
                    )
                )
        write_table(
            file, fresh_rows,
            ("Stock", "Sector", "Stage", "Action", "Option", "Entry", "SL", "T1", "T2", "Score", "Status"),
        )

        file.write("6. ACTIVE OLD TRADES\n")
        old_rows = []
        if not trades.empty:
            setup = trades["Current Setup Status"].fillna("").astype(str).str.upper()
            for _, row in trades[setup.eq("ACTIVE OLD TRADE")].iterrows():
                old_rows.append(
                    (
                        row.get("Stock", "-"), row.get("Option Symbol", "-"),
                        row.get("Stock Action", "-"), row.get("Signal Created Time", "-"),
                        row.get("Entry", "-"), row.get("Current LTP", "-"),
                        row.get("Current P&L %", "-"), row.get("Status", "-"),
                        _trade_flags(row),
                    )
                )
        write_table(
            file, old_rows,
            ("Stock", "Option", "Action", "Signal Time", "Entry", "Current", "P&L %", "Trade", "Flags"),
        )

        file.write("7. MISSED / LATE ENTRIES\n")
        missed_rows = []
        if not options.empty:
            stage = options.get("Signal Stage", pd.Series("", index=options.index)).fillna("").astype(str).str.upper()
            tracked = options.get("Trade ID", pd.Series("", index=options.index)).fillna("").astype(str).ne("")
            missed = options[(_flag(options, "Entry Missed") | stage.eq("LATE ENTRY")) & ~tracked]
            for _, row in missed.iterrows():
                missed_rows.append(
                    (
                        row.get("Stock", "-"), _value(row, "Signal Stage", "Signal Type"),
                        _value(row, "Option Symbol", "Suggested Option"),
                        row.get("Timing Score", "-"), row.get("Option Move From Signal %", "-"),
                        _value(row, "Current Setup Status", default="MISSED / LATE ENTRY"),
                        short_text(_value(row, "Option Eligibility Note", "Reason"), 54),
                    )
                )
        write_table(
            file, missed_rows,
            ("Stock", "Stage", "Option", "Timing", "Premium Move %", "Status", "Note"),
        )

        file.write("8. REVERSAL WARNINGS\n")
        reversal_rows = []
        if not trades.empty:
            scanner_trends = {
                str(row.get("Stock", "")).upper(): row.get("Trend", "-")
                for _, row in scanner.iterrows()
            }
            for _, row in trades[_flag(trades, "Reversal Warning")].iterrows():
                stock = str(row.get("Stock", "")).upper()
                reversal_rows.append(
                    (
                        stock, row.get("Stock Action", "-"), scanner_trends.get(stock, "-"),
                        row.get("Option Symbol", "-"), row.get("Current LTP", "-"),
                        "EXIT / INVALIDATED",
                    )
                )
        write_table(
            file, reversal_rows,
            ("Stock", "Trade Direction", "Current Trend", "Option", "Current", "Status"),
        )

        file.write("9. MOMENTUM SETUPS\n")
        momentum_rows = []
        if not scanner.empty:
            momentum = scanner[scanner["Signal Stage"].astype(str).str.contains("MOMENTUM")]
            for _, row in momentum.iterrows():
                momentum_rows.append(
                    (
                        row.get("Stock", "-"), row.get("Sector", "-"),
                        row.get("Signal Stage", "-"), row.get("Action", "-"),
                        row.get("Option Bias", "-"), row.get("Timing Score", "-"),
                        _metric(row, "Opportunity Remaining %", "Timing Score"),
                        row.get("Opportunity Score", "-"), row.get("Trade Status", "-"),
                    )
                )
        write_table(
            file, momentum_rows,
            ("Stock", "Sector", "Stage", "Action", "Bias", "Timing", "Room Left", "Score", "Status"),
        )

        file.write("10. AVOID\n")
        avoid_rows = []
        if not scanner.empty:
            avoid = scanner[scanner["Signal Stage"].eq("AVOID")]
            for _, row in avoid.iterrows():
                avoid_rows.append(
                    (
                        row.get("Stock", "-"), short_text(row.get("Reason", "-"), 64),
                        row.get("Signal Stage", "-"), row.get("Timing Score", "-"),
                    )
                )
        write_table(file, avoid_rows, ("Stock", "Reason", "Stage", "Timing Score"))
    return OUTPUT_FILE
