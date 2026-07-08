"""Paper execution reports and Claude-ready JSON output."""

import json
from pathlib import Path

import pandas as pd

from execution_engine import config
from execution_engine.statistics import calculate_stats
from execution_engine.trade_state import read_csv, write_csv
from reports.table_formatter import short_text, write_table


def _display(value):
    if value is None or str(value) in {"", "nan", "None", "<NA>"}:
        return "-"
    return value


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _queue_rows(records):
    for row in records:
        yield (
            row.get("queue_status"), row.get("source"), row.get("underlying"),
            row.get("option_symbol"), row.get("action"), row.get("final_decision"),
            row.get("premium_entry_status"), row.get("entry_price"),
            row.get("stop_loss"), row.get("target_1"), row.get("target_2"),
            row.get("quantity"), row.get("generated_at"),
            short_text(row.get("rejection_reason") or row.get("reason"), 52),
        )


def _trade_rows(trades):
    for trade in trades:
        current = _num(trade.get("current_premium"), _num(trade.get("entry_price")))
        entry = _num(trade.get("entry_price"))
        qty = _num(trade.get("remaining_quantity"), _num(trade.get("quantity")))
        pnl = (current - entry) * qty
        yield (
            trade.get("underlying"), trade.get("option_symbol"), trade.get("source"),
            trade.get("entry_price"), current, trade.get("stop_loss"),
            trade.get("target_1"), trade.get("target_2"), trade.get("remaining_quantity"),
            round(pnl, 2), trade.get("status"),
        )


def _closed_rows(frame):
    if frame.empty:
        return []
    rows = []
    closed = frame[frame["status"].astype(str).str.upper().isin(
        {"SL_HIT", "TARGET_2_HIT", "TIME_EXIT", "SIGNAL_INVALIDATED", "EXITED", "CLOSED"}
    )]
    for _, trade in closed.iterrows():
        rows.append((
            trade.get("underlying"), trade.get("option_symbol"),
            trade.get("entry_price"), trade.get("exit_price"),
            trade.get("status"), trade.get("realized_pnl"), trade.get("exit_time"),
        ))
    return rows


def _summary_lines(portfolio, stats):
    return [
        ("Starting Capital", portfolio.get("starting_capital")),
        ("Current Capital", portfolio.get("current_capital")),
        ("Available Capital", portfolio.get("available_capital")),
        ("Blocked Capital", portfolio.get("blocked_capital")),
        ("Realized P&L", portfolio.get("realized_pnl")),
        ("Unrealized P&L", portfolio.get("unrealized_pnl")),
        ("Daily P&L", portfolio.get("daily_pnl")),
        ("Daily Return %", portfolio.get("daily_return_pct")),
        ("Open Trades Count", stats["open_trades"]),
        ("Closed Trades Count", stats["closed_trades"]),
        ("Win Rate", f"{stats['win_rate']}%"),
        ("System Status", "PAPER MODE — NO REAL ORDERS"),
    ]


def _write_simple_report(path, title, rows, headers, note=None):
    with Path(path).open("w", encoding="utf-8") as file:
        file.write(title + "\n")
        file.write("=" * 120 + "\n\n")
        if note:
            file.write(note + "\n\n")
        write_table(file, rows, headers)


def write_execution_reports(records, active_positions, portfolio, warnings=None):
    warnings = warnings or []
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    trades = read_csv(config.PAPER_TRADES_STATE)
    stats = calculate_stats(trades)

    with config.PAPER_DASHBOARD_TXT.open("w", encoding="utf-8") as file:
        file.write("PAPER TRADING DASHBOARD\n")
        file.write("=" * 120 + "\n\n")
        write_table(file, _summary_lines(portfolio, stats), ("Metric", "Value"))
        file.write("OPEN TRADES\n")
        write_table(
            file,
            _trade_rows(active_positions),
            ("Stock", "Option", "Source", "Entry", "Current", "SL", "T1", "T2", "Qty", "P&L", "Status"),
        )
        file.write("CLOSED TRADES\n")
        write_table(
            file,
            _closed_rows(trades),
            ("Stock", "Option", "Entry", "Exit", "Result", "P&L", "Time"),
        )
        rejected = [row for row in records if str(row.get("queue_status")).upper() in {"REJECTED", "MISSED", "EXPIRED", "ALREADY_ACTIVE"}]
        file.write("MISSED / REJECTED\n")
        write_table(
            file,
            ((row.get("underlying"), row.get("source"), row.get("queue_status"), short_text(row.get("rejection_reason"), 64)) for row in rejected[:20]),
            ("Signal", "Source", "Status", "Reason"),
        )

    _write_simple_report(
        config.EXECUTION_QUEUE_TXT,
        "PAPER EXECUTION QUEUE",
        _queue_rows(records),
        ("Status", "Source", "Stock", "Option", "Action", "Decision", "Premium Status", "Entry", "SL", "T1", "T2", "Qty", "Generated", "Reason"),
        "WAITING_TRIGGER rows are waiting for the 60-second paper execution buffer.",
    )
    _write_simple_report(
        config.OPEN_TRADES_TXT,
        "PAPER OPEN TRADES",
        _trade_rows(active_positions),
        ("Stock", "Option", "Source", "Entry", "Current", "SL", "T1", "T2", "Qty", "P&L", "Status"),
    )
    _write_simple_report(
        config.CLOSED_TRADES_TXT,
        "PAPER CLOSED TRADES",
        _closed_rows(trades),
        ("Stock", "Option", "Entry", "Exit", "Result", "P&L", "Time"),
    )
    rejected = [row for row in records if str(row.get("queue_status")).upper() == "REJECTED"]
    missed = [row for row in records if str(row.get("queue_status")).upper() in {"MISSED", "EXPIRED"}]
    _write_simple_report(
        config.REJECTED_SIGNALS_TXT,
        "PAPER REJECTED SIGNALS",
        ((row.get("underlying"), row.get("source"), row.get("option_symbol"), short_text(row.get("rejection_reason"), 80)) for row in rejected),
        ("Stock", "Source", "Option", "Reason"),
    )
    _write_simple_report(
        config.MISSED_TRADES_TXT,
        "PAPER MISSED / EXPIRED TRADES",
        ((row.get("underlying"), row.get("source"), row.get("option_symbol"), row.get("queue_status"), short_text(row.get("rejection_reason"), 80)) for row in missed),
        ("Stock", "Source", "Option", "Status", "Reason"),
    )

    with config.PERFORMANCE_SUMMARY_TXT.open("w", encoding="utf-8") as file:
        file.write("PAPER PERFORMANCE SUMMARY\n")
        file.write("=" * 120 + "\n\n")
        write_table(
            file,
            (
                ("Total Trades", stats["total_trades"]),
                ("Open Trades", stats["open_trades"]),
                ("Closed Trades", stats["closed_trades"]),
                ("Wins", stats["wins"]),
                ("Losses", stats["losses"]),
                ("Win Rate", f"{stats['win_rate']}%"),
                ("Loss Rate", f"{stats['loss_rate']}%"),
                ("Net P&L", stats["net_pnl"]),
                ("Best Trade", stats["best_trade"]),
                ("Worst Trade", stats["worst_trade"]),
                ("Average Win", stats["average_win"]),
                ("Average Loss", stats["average_loss"]),
                ("Profit Factor", stats["profit_factor"]),
            ),
            ("Metric", "Value"),
        )
        file.write("SOURCE-WISE P&L\n")
        write_table(file, stats["source_pnl"].items(), ("Source", "P&L"))
        file.write("STRATEGY-WISE P&L\n")
        write_table(file, stats["strategy_pnl"].items(), ("Strategy", "P&L"))
        if warnings:
            file.write("SOURCE WARNINGS\n")
            write_table(file, ((warning,) for warning in warnings), ("Warning",))

    payload = {
        "mode": config.EXECUTION_MODE,
        "executable_signals": [row for row in records if row.get("queue_status") in {"READY", "WAITING_TRIGGER"}],
        "active_positions": active_positions,
        "exit_signals": [row for row in records if row.get("queue_status") in {"EXPIRED", "MISSED"}],
        "rejected_signals": [row for row in records if row.get("queue_status") in {"REJECTED", "ALREADY_ACTIVE"}],
        "portfolio_summary": portfolio,
        "warnings": warnings,
    }
    config.EXECUTION_QUEUE_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    if config.CAPITAL_CURVE_STATE.exists():
        curve = read_csv(config.CAPITAL_CURVE_STATE)
        write_csv(config.CAPITAL_CURVE_OUTPUT, curve)
    return {
        "dashboard": config.PAPER_DASHBOARD_TXT,
        "queue_txt": config.EXECUTION_QUEUE_TXT,
        "queue_json": config.EXECUTION_QUEUE_JSON,
        "open_trades": config.OPEN_TRADES_TXT,
        "closed_trades": config.CLOSED_TRADES_TXT,
        "missed": config.MISSED_TRADES_TXT,
        "rejected": config.REJECTED_SIGNALS_TXT,
        "performance": config.PERFORMANCE_SUMMARY_TXT,
        "capital_curve": config.CAPITAL_CURVE_OUTPUT,
    }

