"""Trader-friendly master summary assembled from generated live outputs."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from option_engine.option_config import (
    INDEX_OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_CSV,
)
from option_engine.journey import enrich_journey
from option_engine.trade_tracker import load_trade_state
from reports.table_formatter import short_text, write_table
from reports.writers.market_writer import calculate_market_bias


LIVE_DIR = Path("output/live")
OUTPUT_FILE = LIVE_DIR / "TODAY.txt"
SCANNER_FILE = LIVE_DIR / "scanner.csv"
INDEX_FILE = LIVE_DIR / "index_summary.csv"
PRE_MOMENTUM_FILE = LIVE_DIR / "PRE_MOMENTUM.csv"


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


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime().replace(tzinfo=None)


def _is_today_signal(row, now=None):
    now = now or datetime.now()
    signal_time = _timestamp(_value(row, "Signal Created Time", "Created At", default=""))
    return bool(signal_time and signal_time.date() == now.date())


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


TERMINAL_DECISIONS = {
    "CLOSED", "EXIT / INVALIDATED", "LATE / MISSED", "AVOID",
    "OLD TRADE / DO NOT FRESH ENTER", "DATA UNAVAILABLE",
    "MARKET CLOSED / REVIEW ONLY",
}
ACTIONABLE_DECISIONS = {"BUY NOW", "WAIT FOR PULLBACK", "WAIT FOR BREAKOUT"}
CLOSED_TRADE_STATUSES = {
    "SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED",
    "INVALIDATED", "EXIT / INVALIDATED",
}
QUICK_T1_PCT = 6.0
QUICK_T2_PCT = 7.0


def _decision(row):
    decision = str(_value(row, "premium_final_decision", default="")).upper()
    if decision:
        return decision
    status = str(_value(row, "Trade Status", "Lifecycle Status", "Status", default="")).upper()
    setup = str(_value(row, "Current Setup Status", default="")).upper()
    if "INVALIDATED" in setup or status == "INVALIDATED":
        return "EXIT / INVALIDATED"
    if status in {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}:
        return status
    if setup == "ACTIVE OLD TRADE":
        return "OLD TRADE / DO NOT FRESH ENTER"
    return str(_value(row, "premium_entry_status", default="WATCH")).upper()


def _direction(row):
    action = str(_value(row, "Action", "Stock Action", default="")).upper()
    option_type = str(_value(row, "CE/PE", "Option Type", default="")).upper()
    if action == "BUY" or option_type == "CE":
        return "BULLISH / CE"
    if action == "SELL" or option_type == "PE":
        return "BEARISH / PE"
    return "WATCH"


def _entry_instruction(row):
    decision = _decision(row)
    if decision in TERMINAL_DECISIONS or decision in {"SL HIT", "TARGET 2 HIT", "EXPIRED"}:
        return "NO NEW ENTRY"
    if decision == "WATCH":
        return "WATCH — NOT CONFIRMED"
    return str(_value(row, "premium_entry_status", default=decision)).upper()


def _entry_quality(row):
    return "-" if _entry_instruction(row).startswith("NO NEW") else _value(
        row, "premium_entry_quality"
    )


def _is_actionable_option(row):
    decision = _decision(row)
    if decision not in ACTIONABLE_DECISIONS:
        return False
    setup = str(_value(row, "Current Setup Status", default="")).upper()
    if setup in {"ACTIVE OLD TRADE", "CLOSED", "EXIT / INVALIDATED"}:
        return False
    return True


def _trade_status(row):
    return str(_value(row, "Status", "Trade Status", "Lifecycle Status", default="-")).upper()


def _quick_targets(row):
    try:
        entry = float(_value(row, "Option Entry", "Entry", "premium_current", "LTP", default=0))
    except (TypeError, ValueError):
        entry = 0.0
    if entry <= 0:
        return "-", "-"
    return round(entry * (1 + QUICK_T1_PCT / 100), 2), round(entry * (1 + QUICK_T2_PCT / 100), 2)


def _sector_rows(scanner):
    rows_out = []
    if scanner.empty:
        return rows_out
    for sector, rows in scanner.groupby("Sector", dropna=False):
        avg_rank = pd.to_numeric(rows["Rank"], errors="coerce").mean()
        avg_strength = pd.to_numeric(rows["Strength"], errors="coerce").mean()
        bullish_mask = rows["Trend"].astype(str).str.contains("BULLISH")
        bearish_mask = rows["Trend"].astype(str).str.contains("BEARISH")
        bullish_stocks = ", ".join(rows.loc[bullish_mask, "Stock"].astype(str)) or "-"
        bearish_stocks = ", ".join(rows.loc[bearish_mask, "Stock"].astype(str)) or "-"
        view = (
            "STRONG BULLISH" if avg_rank >= 70
            else "BULLISH" if avg_rank >= 30
            else "STRONG BEARISH" if avg_rank <= -70
            else "BEARISH" if avg_rank <= -30
            else "MIXED"
        )
        rows_out.append(
            (
                sector, f"{avg_rank:.1f}", f"{avg_strength:.1f}",
                int(bullish_mask.sum()), int(bearish_mask.sum()), view,
                bullish_stocks, bearish_stocks,
            )
        )
    rows_out.sort(key=lambda row: float(row[1]), reverse=True)
    return rows_out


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


def _pre_momentum_rows():
    return _read(PRE_MOMENTUM_FILE)


def write_today():
    now = datetime.now()
    scanner = _read(SCANNER_FILE)
    indexes = _read(INDEX_FILE)
    options = _option_rows()
    trades = enrich_journey(load_trade_state())
    radar = _pre_momentum_rows()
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

        file.write("2. SECTOR STRENGTH — BULLISH AND BEARISH\n")
        write_table(
            file, _sector_rows(scanner),
            (
                "Sector", "Avg Rank", "Avg Strength", "Bullish", "Bearish",
                "View", "Bullish Stocks", "Bearish Stocks",
            ),
        )

        file.write("3. LOCKED PRE-MOMENTUM — BEFORE THE BIG MOVE\n")
        file.write(
            "Original momentum time/action/option is fixed. Current premium/status only updates the journey.\n\n"
        )
        radar_rows = []
        if not radar.empty:
            visible = radar[
                radar.get("Radar Status", pd.Series("", index=radar.index)).astype(str).str.upper().isin(
                    {
                        "BUY NOW", "CONTINUATION BUY", "CONTINUATION SELL",
                        "FRESH BREAKOUT", "READY TO BREAKOUT",
                        "READY TO TRIGGER", "WAIT FOR RETEST", "BUILDING",
                    }
                )
            ].head(12)
            for _, row in visible.iterrows():
                radar_rows.append(
                    (
                        _value(row, "Stock"), _value(row, "Sector"),
                        _value(row, "Direction"),
                        _value(row, "Current Stage", "Original Current Stage"),
                        _value(row, "Trade Quality", "Original Trade Quality"),
                        _value(row, "Expected Next Stage", "Original Expected Next Stage"),
                        _value(row, "Original Radar Status", "Radar Status"),
                        _value(row, "Original Final Action", "Final Action"),
                        _value(row, "Current Final Action", "Final Action"),
                        _value(row, "Momentum Created Time", "Signal Time"),
                        _value(row, "Original Option", "Option"),
                        _value(row, "Original Premium", "Premium"),
                        _value(row, "Original Ideal Entry", "Ideal Entry"),
                        _value(row, "Current Premium", "Premium"),
                        _value(row, "Current Quick T1", "Quick T1"),
                        _value(row, "Current Quick T2", "Quick T2"),
                        _value(row, "Momentum Status", default="WATCH"),
                        short_text(_value(row, "Journey Note", "Trader Note", "Evidence"), 58),
                    )
                )
        write_table(
            file,
            radar_rows,
            (
                "Stock", "Sector", "Side", "Lifecycle", "Quality", "Next Stage",
                "Original Momentum", "Original Action", "Current Action",
                "Signal Time", "Option", "Orig Premium", "Orig Entry",
                "Current Premium", "Quick T1", "Quick T2", "Status", "Journey",
            ),
        )

        file.write("4. READY TO TRIGGER — FRESH TRADES\n")
        file.write("These are the only rows to consider for a new entry now.\n\n")
        ready_rows = []
        if not options.empty:
            for _, row in options.iterrows():
                if not _is_actionable_option(row):
                    continue
                quick_t1, quick_t2 = _quick_targets(row)
                ready_rows.append(
                    (
                        _value(row, "Stock"), _direction(row),
                        _value(row, "Signal Stage", "Signal Type"),
                        _value(row, "signal_lifecycle_stage"),
                        _value(row, "signal_trade_quality"),
                        _value(row, "signal_expected_next_stage"),
                        _decision(row), _value(row, "Option Symbol", "Suggested Option"),
                        _value(row, "premium_current", "LTP"),
                        _entry_instruction(row),
                        _value(row, "premium_ideal_entry_zone"),
                        _value(row, "Option Entry", "Entry"),
                        _value(row, "Option SL", "SL"),
                        quick_t1,
                        quick_t2,
                        _entry_quality(row),
                        short_text(_value(row, "premium_decision_reason", "Reason"), 58),
                    )
                )
        write_table(
            file, ready_rows,
            (
                "Stock/Index", "Side", "Stage", "Lifecycle", "Quality",
                "Next Stage", "Final Action", "Option", "Premium",
                "Entry Instruction", "Ideal Entry", "Entry", "SL",
                "Quick T1", "Quick T2", "Entry Quality", "Why",
            ),
        )

        file.write("5. ACTIVE OLD TRADES / IN-PROGRESS TRADES — LOCKED PLANS\n")
        active_rows = []
        if not trades.empty:
            setup = trades["Current Setup Status"].fillna("").astype(str).str.upper()
            status = trades["Status"].fillna("").astype(str).str.upper()
            active = trades[
                (setup.eq("ACTIVE OLD TRADE") | status.isin({"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}))
                & ~setup.isin({"CLOSED", "EXIT / INVALIDATED"})
            ]
            active = active[active.apply(lambda row: _is_today_signal(row, now), axis=1)]
            for _, row in active.iterrows():
                active_rows.append(
                    (
                        _value(row, "Stock"),
                        _value(row, "Option Symbol", "Option"),
                        _value(row, "Stock Action", "Action"),
                        _value(row, "Signal Created Time", "Signal Time"),
                        _value(row, "Entry", "Option Entry"),
                        _value(row, "SL", "Option SL"),
                        _value(row, "Target", "T1", "Option Target 1"),
                        _value(row, "Target 2", "T2", "Option Target 2"),
                        _value(row, "Current LTP", "Current Option Price", "Current"),
                        _value(row, "Current P&L %", "P&L %"),
                        _value(row, "Status", "Trade Status"),
                        _value(row, "Journey Status"),
                        _value(row, "Fresh Entry Possible"),
                        _trade_flags(row),
                    )
                )
        write_table(
            file, active_rows,
            (
                "Stock", "Option", "Action", "Signal Time", "Entry", "SL",
                "T1", "T2", "Current", "P&L %", "Status", "Journey",
                "Fresh?", "Flags",
            ),
        )

        file.write("6. EXPIRED / CLOSED TRADES\n")
        closed_rows = []
        if not trades.empty:
            status = trades["Status"].fillna("").astype(str).str.upper()
            setup = trades["Current Setup Status"].fillna("").astype(str).str.upper()
            old_open = status.isin({"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}) & ~trades.apply(
                lambda row: _is_today_signal(row, now), axis=1
            )
            closed = trades[
                status.isin(CLOSED_TRADE_STATUSES)
                | setup.isin({"CLOSED", "EXIT / INVALIDATED"})
                | old_open
            ]
            for _, row in closed.iterrows():
                display_status = _value(row, "Status", "Trade Status")
                if str(display_status).upper() in {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"} and not _is_today_signal(row, now):
                    display_status = "EXPIRED / OLD TRADE"
                closed_rows.append(
                    (
                        _value(row, "Stock"),
                        _value(row, "Option Symbol", "Option"),
                        _value(row, "Stock Action", "Action"),
                        _value(row, "Signal Created Time", "Signal Time"),
                        _value(row, "Entry", "Option Entry"),
                        _value(row, "SL", "Option SL"),
                        _value(row, "Target", "T1", "Option Target 1"),
                        _value(row, "Target 2", "T2", "Option Target 2"),
                        _value(row, "Current LTP", "Current Option Price", "Current"),
                        _value(row, "Current P&L %", "P&L %"),
                        display_status,
                        _trade_flags(row),
                    )
                )
        write_table(
            file, closed_rows,
            (
                "Stock", "Option", "Action", "Signal Time", "Entry", "SL",
                "T1", "T2", "Current", "P&L %", "Status", "Flags",
            ),
        )

        file.write("7. WATCH / PREPARE — NOT ENTRY YET\n")
        momentum_rows = []
        if not scanner.empty:
            stages = scanner["Signal Stage"].astype(str).str.upper()
            watch = scanner[stages.str.contains("MOMENTUM|PREPARE|WATCH")]
            for _, row in watch.iterrows():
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

        file.write("8. MISSED / LATE ENTRIES\n")
        missed_rows = []
        if not options.empty:
            stage = options.get("Signal Stage", pd.Series("", index=options.index)).fillna("").astype(str).str.upper()
            missed = options[
                _flag(options, "Entry Missed")
                | stage.eq("LATE ENTRY")
                | options.get("premium_final_decision", pd.Series("", index=options.index)).fillna("").astype(str).str.upper().eq("LATE / MISSED")
            ]
            for _, row in missed.iterrows():
                missed_rows.append(
                    (
                        _value(row, "Stock"), _value(row, "Signal Stage", "Signal Type"),
                        _value(row, "Option Symbol", "Suggested Option"),
                        _value(row, "premium_current", "LTP"),
                        _value(row, "premium_ideal_entry_zone"),
                        short_text(_value(row, "premium_decision_reason", "Option Eligibility Note", "Reason"), 70),
                    )
                )
        write_table(
            file, missed_rows,
            ("Stock", "Stage", "Option", "Premium", "Ideal Entry", "Why"),
        )

        file.write("9. REVERSAL WARNINGS\n")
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

        file.write("10. BLOCKED / NO FRESH ENTRY\n")
        blocked_rows = []
        option_symbols = set()
        if not options.empty:
            for _, row in options.iterrows():
                decision = _decision(row)
                if decision in ACTIONABLE_DECISIONS or decision == "WATCH":
                    continue
                option_symbols.add(str(_value(row, "Stock")).upper())
                blocked_rows.append(
                    (
                        _value(row, "Stock"), _direction(row),
                        _value(row, "Signal Stage", "Signal Type"),
                        decision, _value(row, "Option Symbol", "Suggested Option"),
                        _value(row, "premium_current", "LTP"),
                        short_text(_value(row, "premium_decision_reason", "Option Eligibility Note", "Reason"), 70),
                    )
                )
        if not scanner.empty:
            stages = scanner["Signal Stage"].astype(str).str.upper()
            avoid = scanner[stages.eq("AVOID") | stages.str.startswith("CONFIRMED")]
            for _, row in avoid.iterrows():
                stock = str(_value(row, "Stock")).upper()
                if stock in option_symbols:
                    continue
                action = str(_value(row, "Action", default="")).upper()
                reason = (
                    "Confirmed scanner setup, but no current selected option contract."
                    if str(row.get("Signal Stage", "")).upper().startswith("CONFIRMED")
                    else row.get("Reason", "-")
                )
                blocked_rows.append(
                    (
                        row.get("Stock", "-"),
                        "BULLISH / CE" if action == "BUY" else "BEARISH / PE" if action == "SELL" else "WATCH",
                        row.get("Signal Stage", "-"), "NO NEW ENTRY",
                        "-", "-", short_text(reason, 70),
                    )
                )
        write_table(
            file, blocked_rows,
            ("Stock", "Side", "Stage", "Final Action", "Option", "Premium", "Why"),
        )

        file.write("11. UNDERLYING ENTRY VIEW — REFERENCE ONLY\n")
        file.write(
            "For option buying, TODAY uses premium-based entry above. "
            "Underlying-only timing is not option entry and is kept separately "
            "in output/live/entry_optimizer/signals.txt.\n\n"
        )
    return OUTPUT_FILE
