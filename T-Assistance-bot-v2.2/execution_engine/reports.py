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


def _trade_date_series(frame):
    if frame.empty:
        return pd.Series([], dtype="object")
    entry_times = pd.to_datetime(frame.get("entry_time"), errors="coerce")
    signal_times = pd.to_datetime(frame.get("signal_time"), errors="coerce")
    stamps = entry_times.fillna(signal_times)
    return stamps.dt.date.astype(str)


def _today_trades(frame, trade_date):
    if frame.empty or not trade_date:
        return frame.iloc[0:0].copy()
    dates = _trade_date_series(frame)
    return frame[dates.eq(str(trade_date))].copy()


def _is_trading_view_source(source):
    return str(source or "").strip().upper() == str(
        getattr(config, "TRADING_VIEW_OBSERVATION_SOURCE", "TRADING_VIEW_SYSTEM")
    ).upper()


def _source_mask(frame, trading_view=False):
    if frame.empty or "source" not in frame.columns:
        return pd.Series([], dtype=bool)
    sources = frame["source"].astype(str).str.upper()
    tv_source = str(getattr(config, "TRADING_VIEW_OBSERVATION_SOURCE", "TRADING_VIEW_SYSTEM")).upper()
    return sources.eq(tv_source) if trading_view else ~sources.eq(tv_source)


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _format_t2(value):
    if getattr(config, "DISABLE_TARGET_2", False):
        return "-"
    return _display(value)


def _status_label(status, pnl=0):
    text = str(status or "-").upper()
    if text == "TARGET_HIT":
        return "TARGET HIT"
    if text == "CTC_EXIT":
        return "CTC EXIT"
    if text == "T1_CTC_EXIT":
        return "T1 + CTC EXIT"
    if text == "EARLY_EXIT":
        return "EARLY EXIT"
    if text == "SL_HIT" and _num(pnl) == 0:
        return "CTC EXIT"
    return status


def _queue_rows(records):
    for row in records:
        yield (
            row.get("queue_status"), row.get("source"), row.get("underlying"),
            row.get("option_symbol"), row.get("action"), row.get("final_decision"),
            row.get("premium_entry_status"), row.get("entry_price"),
            row.get("stop_loss"), row.get("target_1"), _format_t2(row.get("target_2")),
            row.get("quantity"), row.get("generated_at"),
            row.get("candlestick_pattern"), row.get("pattern_filter"),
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
            trade.get("target_1"), _format_t2(trade.get("target_2")), trade.get("remaining_quantity"),
            round(pnl, 2), _status_label(trade.get("status"), trade.get("realized_pnl", 0)),
        )


def _closed_rows(frame):
    if frame.empty:
        return []
    rows = []
    closed = frame[frame["status"].astype(str).str.upper().isin(
        {
            "SL_HIT", "TARGET_HIT", "TARGET1", "TARGET2", "TARGET_2_HIT",
            "CTC_EXIT", "T1_CTC_EXIT", "TIME_EXIT",
            "SIGNAL_INVALIDATED", "PATTERN_EXIT", "EARLY_EXIT", "EXITED", "CLOSED",
        }
    )]
    for _, trade in closed.iterrows():
        rows.append((
            trade.get("underlying"), trade.get("source"), trade.get("option_symbol"),
            trade.get("entry_price"), trade.get("exit_price"),
            _status_label(trade.get("status"), trade.get("realized_pnl", 0)),
            trade.get("realized_pnl"), trade.get("exit_time"),
            trade.get("duration", "-"),
        ))
    return rows


def _open_risk(active_positions):
    risk = 0.0
    for trade in active_positions:
        qty = _num(trade.get("remaining_quantity"), _num(trade.get("quantity")))
        entry = _num(trade.get("entry_price"))
        stop = _num(trade.get("stop_loss"))
        if qty > 0 and entry > stop > 0:
            risk += (entry - stop) * qty
    return round(risk, 2)


def _open_count(active_positions, trading_view=False):
    return sum(
        1 for trade in active_positions
        if str(trade.get("status", "")).upper() in {
            "WAITING_FOR_FILL", "ENTERED", "ACTIVE", "TARGET_1_HIT",
            "PARTIAL_EXIT", "BREAKEVEN",
        }
        and _is_trading_view_source(trade.get("source")) == trading_view
    )


def _summary_lines(portfolio, stats):
    realized = _num(portfolio.get("realized_pnl"))
    daily_limit = _num(getattr(config, "MAX_DAILY_REALIZED_LOSS", 0))
    remaining_risk = max(0.0, daily_limit + realized) if daily_limit else "-"
    trades_remaining = max(
        0,
        int(config.MAX_TRADES_PER_DAY) - int(portfolio.get("trades_today", 0) or 0),
    )
    return [
        ("Starting Capital", portfolio.get("starting_capital")),
        ("Daily Profit Target", getattr(config, "DAILY_PROFIT_TARGET_AMOUNT", "-")),
        ("Daily Loss Limit", getattr(config, "MAX_DAILY_REALIZED_LOSS", "-")),
        ("Max Trades / Day", config.MAX_TRADES_PER_DAY),
        ("Max Active Trades", config.MAX_ACTIVE_TRADES),
        (
            "Target Per Trade",
            (
                f"Quick {getattr(config, 'QUICK_SCALP_TARGET_PCT', 6.5)}% full exit | T2 disabled"
                if getattr(config, "FULL_EXIT_AT_TARGET_1", False)
                else f"T1={getattr(config, 'TARGET_1_R_MULTIPLE', 1)}R | "
                f"T2={getattr(config, 'TARGET_2_R_MULTIPLE', 1.5)}R"
            ),
        ),
        ("SL To Cost Trigger", f"{getattr(config, 'MOVE_SL_TO_COST_PROFIT_PCT', '-')}%"),
        ("Minimum Premium", getattr(config, "MIN_OPTION_PREMIUM_FOR_EXECUTION", "-")),
        ("Current Capital", portfolio.get("current_capital")),
        ("Capital Used", portfolio.get("blocked_capital")),
        ("Available Capital", portfolio.get("available_capital")),
        ("Blocked Capital", portfolio.get("blocked_capital")),
        ("Realized P&L", portfolio.get("realized_pnl")),
        ("Unrealized P&L", portfolio.get("unrealized_pnl")),
        ("Daily P&L", portfolio.get("daily_pnl")),
        ("Daily Return %", portfolio.get("daily_return_pct")),
        ("System Trades Today", portfolio.get("trades_today")),
        ("System Realized P&L", portfolio.get("system_realized_pnl")),
        ("System Daily P&L", portfolio.get("system_daily_pnl")),
        ("TradingView Trades Today", portfolio.get("trading_view_trades_today")),
        ("TradingView Realized P&L", portfolio.get("trading_view_realized_pnl")),
        ("TradingView Daily P&L", portfolio.get("trading_view_daily_pnl")),
        ("Closed System Trades Today", stats["closed_trades"]),
        ("System Win Rate", f"{stats['win_rate']}%"),
        ("Open Risk", "-"),
        ("Remaining Daily Risk", remaining_risk),
        ("Trades Remaining Today", trades_remaining),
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
    today_trades = _today_trades(trades, portfolio.get("trade_date"))
    system_today_trades = today_trades[_source_mask(today_trades, trading_view=False)].copy()
    trading_view_today_trades = today_trades[_source_mask(today_trades, trading_view=True)].copy()
    stats = calculate_stats(system_today_trades)
    trading_view_stats = calculate_stats(trading_view_today_trades)
    lifetime_stats = calculate_stats(trades)

    with config.PAPER_DASHBOARD_TXT.open("w", encoding="utf-8") as file:
        file.write("PAPER TRADING DASHBOARD\n")
        file.write("=" * 120 + "\n\n")
        file.write(f"TODAY ONLY: {portfolio.get('trade_date')}\n")
        file.write(
            "Older paper trades are preserved in history but are not counted in today's trade limit.\n\n"
        )
        lines = _summary_lines(portfolio, stats)
        open_risk = _open_risk(active_positions)
        lines = [(metric, open_risk if metric == "Open Risk" else value) for metric, value in lines]
        write_table(file, lines, ("Metric", "Value"))
        file.write("OPEN TRADES\n")
        write_table(
            file,
            _trade_rows(active_positions),
            ("Stock", "Option", "Source", "Entry", "Current", "SL", "T1", "T2", "Qty", "P&L", "Status"),
        )
        file.write("TODAY CLOSED TRADES\n")
        write_table(
            file,
            _closed_rows(today_trades),
            ("Stock", "Source", "Option", "Entry", "Exit", "Result", "P&L", "Time", "Duration"),
        )
        file.write("TODAY SYSTEM VS TRADINGVIEW\n")
        write_table(
            file,
            (
                (
                    "SYSTEM",
                    portfolio.get("trades_today"),
                    _open_count(active_positions, trading_view=False),
                    stats["closed_trades"],
                    stats["wins"],
                    stats["losses"],
                    stats["net_pnl"],
                    portfolio.get("system_daily_pnl"),
                ),
                (
                    "TRADING_VIEW_SYSTEM",
                    portfolio.get("trading_view_trades_today"),
                    _open_count(active_positions, trading_view=True),
                    trading_view_stats["closed_trades"],
                    trading_view_stats["wins"],
                    trading_view_stats["losses"],
                    trading_view_stats["net_pnl"],
                    portfolio.get("trading_view_daily_pnl"),
                ),
            ),
            ("Bucket", "Trades", "Open", "Closed", "Wins", "Losses", "Realized", "Daily P&L"),
        )
        file.write("LIFETIME PAPER SUMMARY\n")
        write_table(
            file,
            (
                ("Total Trades", lifetime_stats["total_trades"]),
                ("Closed Trades", lifetime_stats["closed_trades"]),
                ("Wins", lifetime_stats["wins"]),
                ("Losses", lifetime_stats["losses"]),
                ("Net P&L", lifetime_stats["net_pnl"]),
            ),
            ("Metric", "Value"),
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
        (
            "Status", "Source", "Stock", "Option", "Action", "Decision",
            "Premium Status", "Entry", "SL", "T1", "T2", "Qty",
            "Generated", "Pattern", "Pattern Filter", "Reason",
        ),
        "WAITING rows are waiting for the 60-second paper execution buffer.",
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
        _closed_rows(today_trades),
        ("Stock", "Source", "Option", "Entry", "Exit", "Result", "P&L", "Time", "Duration"),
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
        file.write(f"TODAY ONLY: {portfolio.get('trade_date')}\n\n")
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
        file.write("LIFETIME PAPER SUMMARY\n")
        write_table(
            file,
            (
                ("Total Trades", lifetime_stats["total_trades"]),
                ("Open Trades", lifetime_stats["open_trades"]),
                ("Closed Trades", lifetime_stats["closed_trades"]),
                ("Wins", lifetime_stats["wins"]),
                ("Losses", lifetime_stats["losses"]),
                ("Net P&L", lifetime_stats["net_pnl"]),
                ("Win Rate", f"{lifetime_stats['win_rate']}%"),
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
        "executable_signals": [row for row in records if row.get("queue_status") in {"READY", "WAITING", "WAITING_TRIGGER"}],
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
