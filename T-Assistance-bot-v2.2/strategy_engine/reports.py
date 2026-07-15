"""Write only strategy-owned outputs under output/live/strategies/."""

from pathlib import Path

import pandas as pd

from reports.table_formatter import short_text, write_table
from strategy_engine.strategy_config import STRATEGY_OUTPUT_DIR


SIGNAL_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
WATCH_STATUSES = {
    "PRE-BREAKOUT WATCH", "WAITING FOR BREAKOUT", "WAITING FOR RETEST",
    "WAITING FOR EMA8 HOLD", "WAITING FOR SUPPORT", "NO SIGNAL",
    "WAITING FOR EMA8 CROSS", "REVERSAL WATCH",
}
FAILURE_STATUSES = {
    "DATA UNAVAILABLE", "DATA / CONFIG FAILURE", "FAILED BREAKOUT",
    "EXPIRED", "SL HIT", "TARGET 2 HIT", "INVALIDATED BEFORE ENTRY",
    "SETUP RANGE TOO WIDE", "INVALIDATED", "LATE / MISSED", "FAILED",
}

CSV_COLUMNS = (
    "Strategy ID", "Strategy Key", "Strategy Name", "Priority", "Generated At",
    "Underlying", "Option Type", "Option", "Strike", "Expiry Date", "Timeframe",
    "Signal Stage", "Level Basis", "Execution Basis", "Status", "Action", "Signal Time",
    "Trigger Candle Time", "Last Updated Time", "Current Premium",
    "Zone", "Distance %", "Breakout Capacity", "Seller View", "OI Regime",
    "OI CE", "OI PE", "OI Ratio", "OI View", "Structural PCR",
    "Cumulative Flow Ratio", "Recent Flow Ratio", "Entry",
    "Stop Loss", "Target 1", "Target 2", "Risk Reward", "Target Rule",
    "Invalidation Level", "Strategy Quality", "Target Achievable", "Confluence Count",
    "Levels Provisional", "Reason",
)


def _display(value):
    if value is None or str(value) in {"", "nan", "None", "<NA>"}:
        return "-"
    return value


def _life_status(status):
    status = str(status or "").upper()
    if status == "WAITING FOR ENTRY":
        return "LIVE / WAITING"
    if status == "ACTIVE":
        return "IN PROGRESS"
    if status == "TARGET 1 HIT":
        return "IN PROGRESS / T1 HIT"
    if status in {"WAITING FOR EMA8 CROSS", "WAITING FOR EMA8 HOLD", "REVERSAL WATCH"}:
        return "ROTATION WATCH"
    if status in WATCH_STATUSES:
        return "WATCH"
    if status in FAILURE_STATUSES:
        return "CLOSED / FAILED"
    return "WATCH"


def _execution_basis(level_basis):
    basis = str(level_basis or "").upper()
    if basis == "OPTION PREMIUM":
        return "OPTION PREMIUM ENTRY"
    if "BANKNIFTY" in basis or "INDEX" in basis:
        return "INDEX TRIGGER; OPTION PREMIUM EXECUTION"
    if "STOCK" in basis:
        return "STOCK TRIGGER; OPTION PREMIUM REQUIRED"
    return "VERIFY BEFORE EXECUTION"


def _record(result):
    row = result.as_dict()
    execution_basis = _execution_basis(row["level_basis"])
    return {
        "Strategy ID": row["strategy_id"], "Strategy Key": row["strategy_key"],
        "Strategy Name": row["strategy_name"], "Priority": row["priority"],
        "Generated At": row["generated_at"],
        "Underlying": row["underlying"], "Option Type": row["option_type"],
        "Option": row["option_symbol"], "Strike": row["strike"],
        "Expiry Date": row["expiry_date"], "Timeframe": row["timeframe"],
        "Signal Stage": row["signal_stage"], "Level Basis": row["level_basis"],
        "Execution Basis": execution_basis,
        "Status": row["status"],
        "Action": row["action"], "Signal Time": row["signal_time"],
        "Trigger Candle Time": row["trigger_candle_time"],
        "Last Updated Time": row["last_updated_time"],
        "Current Premium": row["current_premium"], "Zone": row["zone"],
        "Distance %": row["distance_pct"], "Breakout Capacity": row["breakout_capacity"],
        "Seller View": row["seller_view"], "OI Regime": row["oi_regime"],
        "OI CE": row["oi_ce"], "OI PE": row["oi_pe"], "OI Ratio": row["oi_ratio"],
        "OI View": row["oi_view"],
        "Structural PCR": row["structural_pcr"],
        "Cumulative Flow Ratio": row["cumulative_flow_ratio"],
        "Recent Flow Ratio": row["recent_flow_ratio"], "Entry": row["entry"],
        "Stop Loss": row["stop_loss"], "Target 1": row["target_1"],
        "Target 2": row["target_2"], "Risk Reward": row["risk_reward"],
        "Target Rule": row["target_rule"], "Levels Provisional": row["levels_provisional"],
        "Invalidation Level": row["invalidation_level"],
        "Strategy Quality": row["strategy_quality"],
        "Target Achievable": row["target_achievable"],
        "Confluence Count": row["confluence_count"],
        "Life Status": _life_status(row["status"]),
        "Reason": row["reason"],
    }


def _summary_rows(results):
    for result in results:
        row = _record(result)
        yield (
            row["Strategy Name"], row["Option Type"], row["Option"], row["Signal Stage"],
            row["Action"], row["Life Status"], row["Status"], row["Execution Basis"],
            _display(row["Signal Time"]), _display(row["Trigger Candle Time"]),
            _display(row["Current Premium"]), _display(row["Zone"]),
            _display(row["Entry"]), _display(row["Stop Loss"]),
            _display(row["Target 1"]), _display(row["Target 2"]),
            row["Risk Reward"], _display(row["Strategy Quality"]),
            row["Confluence Count"], short_text(row["Reason"], 66),
        )


def _write_report(path, title, results, note=None):
    with path.open("w", encoding="utf-8") as file:
        file.write(title + "\n")
        file.write("=" * 120 + "\n\n")
        if note:
            file.write(note + "\n\n")
        write_table(
            file, _summary_rows(results),
            ("Strategy", "Side", "Option", "Stage", "Action", "Life", "Status",
             "Exec Basis", "Signal Time", "Trigger Time", "Premium", "Zone", "Entry", "SL", "T1",
             "T2", "RR", "Quality", "Confluence", "Reason"),
        )
        if results:
            file.write("DETAILS\n")
            file.write("-" * 120 + "\n")
            for result in results:
                row = _record(result)
                level_label = "PROVISIONAL — DO NOT ENTER YET" if row["Levels Provisional"] else "LOCKED TRADE LEVELS"
                file.write(f"Strategy: {row['Strategy Name']}\n")
                file.write(
                    f"Option: {row['Option']} | Status: {row['Status']} | "
                    f"Journey: {row['Life Status']} | Stage: {row['Signal Stage']} | "
                    f"Level basis: {row['Level Basis']} | Execution basis: {row['Execution Basis']} | "
                    f"Levels: {level_label}\n"
                )
                file.write(
                    f"Signal Time: {_display(row['Signal Time'])} | "
                    f"Trigger Candle: {_display(row['Trigger Candle Time'])} | "
                    f"Last Updated: {_display(row['Last Updated Time'])}\n"
                )
                file.write(
                    f"Entry / SL / T1 / T2: {_display(row['Entry'])} / {_display(row['Stop Loss'])} / "
                    f"{_display(row['Target 1'])} / {_display(row['Target 2'])}\n"
                )
                if row["Execution Basis"] != "OPTION PREMIUM ENTRY":
                    file.write(
                        "Execution note: Entry/SL/T1/T2 above are trigger levels, not final option-premium "
                        "trade levels. Paper/live option execution must use Current Premium with premium SL/targets.\n"
                    )
                file.write(
                    f"OI: {row['OI Regime']} | CE / PE: {_display(row['OI CE'])} / {_display(row['OI PE'])} | "
                    f"Structural PCR: {_display(row['Structural PCR'])} | "
                    f"Cumulative: {_display(row['Cumulative Flow Ratio'])} | Recent: {_display(row['Recent Flow Ratio'])}\n"
                )
                file.write(f"Target rule: {row['Target Rule']}\n")
                file.write(f"Reason: {row['Reason']}\n\n")


def write_strategy_reports(results, errors=None, output_dir=STRATEGY_OUTPUT_DIR):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    signals = [result for result in results if result.status in SIGNAL_STATUSES]
    watchlist = [result for result in results if result.status in WATCH_STATUSES]
    failures = [result for result in results if result.status in FAILURE_STATUSES]

    summary_file = output_dir / "strategy_summary.txt"
    signals_file = output_dir / "strategy_signals.txt"
    signals_csv = output_dir / "strategy_signals.csv"
    watchlist_file = output_dir / "strategy_watchlist.txt"
    failures_file = output_dir / "strategy_failures.txt"
    history_file = output_dir / "strategy_history.csv"

    buy_signals = [result for result in results if result.action == "BUY"]
    regimes = sorted({result.oi_regime for result in results if result.oi_regime})
    best = buy_signals[0] if buy_signals else None
    note = (
        f"OI Regime: {', '.join(regimes) if regimes else '-'} | "
        f"Active Strategies: {len({result.strategy_id for result in results})} | "
        f"BUY Signals: {len(signals)} | Watch: {len(watchlist)} | "
        f"Avoid / Failure: {len(failures)} | "
        f"Best Signal: {best.strategy_name + ' / ' + best.option_symbol if best else '-'}"
    )
    _write_report(summary_file, "CUSTOM STRATEGY SUMMARY", results, note)
    _write_report(
        signals_file, "LIVE / IN-PROGRESS STRATEGY TRADES", signals,
        "Triggered trades stay here while WAITING, ACTIVE, or TARGET 1 HIT. "
        "TARGET 1 HIT means the trade is still in progress toward T2 unless it later closes.",
    )
    _write_report(
        watchlist_file, "STRATEGY WATCHLIST", watchlist,
        "PRE-BREAKOUT levels are provisional. Wait for a completed breakout and successful retest.",
    )
    _write_report(failures_file, "STRATEGY FAILURES / CLOSED", failures)
    if errors:
        with failures_file.open("a", encoding="utf-8") as file:
            file.write("ENGINE ERRORS\n")
            write_table(file, ((error,) for error in errors), ("Error",))

    records = [_record(result) for result in signals]
    pd.DataFrame(records, columns=list(CSV_COLUMNS)).to_csv(signals_csv, index=False)

    history_records = [_record(result) for result in results]
    if not history_records:
        history_records = [{column: "-" for column in CSV_COLUMNS}]
        history_records[0].update({
            "Generated At": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Strategy Name": "ALL ENABLED STRATEGIES", "Status": "NO SIGNAL",
            "Action": "NO_SIGNAL", "Signal Stage": "NO_SIGNAL",
        })
    try:
        existing = pd.read_csv(history_file).reindex(columns=list(CSV_COLUMNS))
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError):
        existing = pd.DataFrame(columns=list(CSV_COLUMNS))
    new_history = pd.DataFrame(history_records, columns=list(CSV_COLUMNS))
    history = new_history if existing.empty else pd.concat(
        [existing, new_history], ignore_index=True
    )
    history.to_csv(history_file, index=False)
    gap_paths = write_gap_reversal_reports(results, output_dir)
    return {
        "summary": summary_file, "signals": signals_file,
        "signals_csv": signals_csv, "watchlist": watchlist_file,
        "failures": failures_file, "history": history_file,
        **gap_paths,
    }


def write_gap_reversal_reports(results, output_dir=STRATEGY_OUTPUT_DIR):
    gap_results = [result for result in results if result.strategy_id == "GAP_REVERSAL_DAY3"]
    output_dir = Path(output_dir) / "gap_reversal"
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates_file = output_dir / "gap_candidates.txt"
    watchlist_file = output_dir / "gap_watchlist.txt"
    signals_file = output_dir / "gap_signals.txt"
    history_file = output_dir / "gap_history.csv"

    watch = [result for result in gap_results if result.status in WATCH_STATUSES]
    signals = [result for result in gap_results if result.status in SIGNAL_STATUSES]
    _write_report(
        candidates_file,
        "GAP REVERSAL DAY-3 — CANDIDATES",
        gap_results,
        "Only configured config.STOCKS symbols are checked. BUY appears only after completed 5-min Day3 confirmation.",
    )
    _write_report(
        watchlist_file,
        "GAP REVERSAL DAY-3 — WATCHLIST",
        watch,
        "Gap is detected from completed daily candles. Wait for confirmed Day3 5-min close beyond Day2 range.",
    )
    _write_report(
        signals_file,
        "GAP REVERSAL DAY-3 — SIGNALS",
        signals,
        "Triggered gap reversals with locked stock entry/SL/targets and selected ATM option.",
    )

    records = [_record(result) for result in gap_results]
    if not records:
        records = [{column: "-" for column in CSV_COLUMNS}]
        records[0].update({
            "Generated At": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Strategy ID": "GAP_REVERSAL_DAY3",
            "Strategy Name": "Gap Reversal Day-3",
            "Status": "NO SIGNAL",
            "Action": "NO_SIGNAL",
            "Signal Stage": "NO_SIGNAL",
        })
    try:
        existing = pd.read_csv(history_file).reindex(columns=list(CSV_COLUMNS))
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError):
        existing = pd.DataFrame(columns=list(CSV_COLUMNS))
    new_history = pd.DataFrame(records, columns=list(CSV_COLUMNS))
    history = new_history if existing.empty else pd.concat([existing, new_history], ignore_index=True)
    history.to_csv(history_file, index=False)
    return {
        "gap_candidates": candidates_file,
        "gap_watchlist": watchlist_file,
        "gap_signals": signals_file,
        "gap_history": history_file,
    }
