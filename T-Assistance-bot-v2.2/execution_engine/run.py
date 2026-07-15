"""Run paper Execution Engine independently."""

import argparse
from pathlib import Path
import sys
import time


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timedelta

import pandas as pd

from execution_engine import config
from execution_engine.paper_broker import (
    TRADE_COLUMNS,
    enter_paper_trade,
    load_active_positions,
    update_active_positions,
)
from execution_engine.pattern_filter import apply_pattern_context
from execution_engine.portfolio import load_portfolio, recompute_portfolio, save_portfolio
from execution_engine.queue_builder import build_queue
from execution_engine.reports import write_execution_reports
from execution_engine.risk_manager import apply_position_sizing
from execution_engine.journal import JOURNAL_COLUMNS
from execution_engine.market_data import option_ltp_snapshot
from execution_engine.trade_state import read_csv, read_json, write_csv, write_json
from execution_engine.validator import queue_status_for_rejection, validate_signal


def _timestamp(value, now):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return now
    stamp = parsed.to_pydatetime()
    return stamp.replace(tzinfo=None)


def _load_queue_state():
    payload = read_json(config.EXECUTION_QUEUE_STATE, {"records": []})
    return {row.get("execution_id"): row for row in payload.get("records", []) if row.get("execution_id")}


def _load_queue_records():
    payload = read_json(config.EXECUTION_QUEUE_STATE, {"records": []})
    return payload.get("records", [])


def _save_queue_state(records, now):
    write_json(
        config.EXECUTION_QUEUE_STATE,
        {
            "mode": config.EXECUTION_MODE,
            "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "records": records,
        },
    )


def _append_capital_curve(portfolio, now):
    frame = read_csv(config.CAPITAL_CURVE_STATE)
    row = {
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
        "current_capital": portfolio.get("current_capital"),
        "available_capital": portfolio.get("available_capital"),
        "blocked_capital": portfolio.get("blocked_capital"),
        "realized_pnl": portfolio.get("realized_pnl"),
        "unrealized_pnl": portfolio.get("unrealized_pnl"),
        "daily_pnl": portfolio.get("daily_pnl"),
        "daily_return_pct": portfolio.get("daily_return_pct"),
    }
    frame = pd.concat([frame, pd.DataFrame([row])], ignore_index=True)
    write_csv(config.CAPITAL_CURVE_STATE, frame)


def _ensure_state_files():
    """Create predictable empty state files before the first paper trade."""
    if not config.ACTIVE_POSITIONS_STATE.exists():
        write_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})
    if not config.PAPER_TRADES_STATE.exists():
        write_csv(config.PAPER_TRADES_STATE, pd.DataFrame(columns=list(TRADE_COLUMNS)))
    if not config.TRADE_JOURNAL_STATE.exists():
        write_csv(config.TRADE_JOURNAL_STATE, pd.DataFrame(columns=list(JOURNAL_COLUMNS)))


def _merge_existing(record, existing):
    previous = existing.get(record["execution_id"])
    if not previous:
        return record, True
    first_received = previous.get("received_at") or record.get("received_at")
    status = previous.get("queue_status")
    record["received_at"] = first_received
    if status in {"EXECUTED_PAPER"}:
        record["queue_status"] = status
        record["rejection_reason"] = previous.get("rejection_reason", "")
    return record, False


def _is_delay_complete(record, now):
    received = _timestamp(record.get("received_at"), now)
    return (now - received).total_seconds() >= config.ENTRY_DELAY_SECONDS


def _save_portfolio_and_reports(records, active_positions, portfolio, warnings, now):
    active_positions = active_positions if active_positions is not None else load_active_positions()
    portfolio = recompute_portfolio(portfolio, active_positions)
    portfolio["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    save_portfolio(portfolio)
    _save_queue_state(records, now)
    _append_capital_curve(portfolio, now)
    paths = write_execution_reports(records, active_positions, portfolio, warnings)
    return paths, records, portfolio


def run_monitor(live_dir=config.LIVE_DIR, now=None, write_reports=True):
    """Monitor only active paper trades. Does not build fresh signal queue."""
    now = (now or datetime.now()).replace(tzinfo=None)
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_state_files()

    portfolio = load_portfolio(now)
    active_positions, _, portfolio = update_active_positions(portfolio, live_dir=live_dir, now=now)
    records = _load_queue_records()
    warnings = []
    if write_reports:
        return _save_portfolio_and_reports(records, active_positions, portfolio, warnings, now)
    active_positions = load_active_positions()
    portfolio = recompute_portfolio(portfolio, active_positions)
    portfolio["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    save_portfolio(portfolio)
    return {}, records, portfolio


def run_signal_engine(live_dir=config.LIVE_DIR, now=None, write_reports=True):
    """Build/validate execution queue and enter eligible paper trades."""
    now = (now or datetime.now()).replace(tzinfo=None)
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_state_files()

    portfolio = load_portfolio(now)
    active_positions = load_active_positions()
    portfolio = recompute_portfolio(portfolio, active_positions)

    queue_frame, warnings = build_queue(live_dir=live_dir, now=now)
    existing = _load_queue_state()
    current_ids = set(queue_frame["execution_id"]) if not queue_frame.empty else set()
    records = []

    for _, row in queue_frame.iterrows():
        record = row.to_dict()
        record = apply_position_sizing(record, portfolio)
        record, is_new = _merge_existing(record, existing)
        if record.get("queue_status") == "EXECUTED_PAPER":
            records.append(record)
            continue
        record = apply_pattern_context(record, now=now)
        valid, reason = validate_signal(record, portfolio, active_positions, now=now)
        if not valid:
            record["queue_status"] = queue_status_for_rejection(reason)
            record["rejection_reason"] = reason
            records.append(record)
            continue
        if int(record.get("quantity", 0) or 0) <= 0:
            record["queue_status"] = "REJECTED"
            record["rejection_reason"] = "Position size is zero after risk checks"
            records.append(record)
            continue
        if is_new or not _is_delay_complete(record, now):
            record["queue_status"] = "WAITING"
            record["rejection_reason"] = "Entry delay buffer active; revalidate on next run"
            records.append(record)
            continue
        trade, portfolio = enter_paper_trade(record, portfolio, now=now)
        active_positions = load_active_positions()
        record["queue_status"] = "EXECUTED_PAPER"
        record["rejection_reason"] = "Paper trade entered"
        records.append(record)

    for execution_id, old in existing.items():
        if execution_id in current_ids or old.get("queue_status") in {"EXECUTED_PAPER", "REJECTED", "MISSED", "EXPIRED"}:
            continue
        old["queue_status"] = "EXPIRED"
        old["rejection_reason"] = "Signal no longer present in current generated outputs"
        records.append(old)

    active_positions = load_active_positions()
    if write_reports:
        return _save_portfolio_and_reports(records, active_positions, portfolio, warnings, now)
    portfolio = recompute_portfolio(portfolio, active_positions)
    portfolio["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    save_portfolio(portfolio)
    _save_queue_state(records, now)
    return {}, records, portfolio


def _valid_until(record, now):
    return _timestamp(record.get("valid_until"), now)


def _refresh_data_age(record, now):
    valid_until = _valid_until(record, now)
    max_age = int(getattr(config, "MAX_SIGNAL_DATA_AGE_SECONDS", 120))
    data_time = valid_until - timedelta(seconds=max_age)
    record["data_age_seconds"] = max(0, int((now - data_time).total_seconds()))
    return record


def _refresh_record_premium_for_fast_entry(record, now):
    if not getattr(config, "FAST_QUEUE_REFRESH_PREMIUM", True):
        return record
    option = str(record.get("option_symbol") or "").strip()
    if not option or option == "-":
        return record
    snapshot = option_ltp_snapshot(option, now=now)
    current = float((snapshot or {}).get("current") or 0)
    if current <= 0:
        return record

    record["current_premium"] = round(current, 2)
    record["entry_price"] = round(current, 2)
    max_sl = round(current * (1 - config.MAX_SINGLE_TRADE_LOSS_PCT / 100), 2)
    existing_stop = float(record.get("stop_loss") or 0)
    record["stop_loss"] = (
        max(existing_stop, max_sl)
        if existing_stop > 0 and existing_stop < current
        else max_sl
    )
    record["target_1"] = round(
        current * (1 + getattr(config, "QUICK_SCALP_TARGET_PCT", 6.0) / 100),
        2,
    )
    record["target_2"] = 0.0 if getattr(config, "DISABLE_TARGET_2", True) else record["target_1"]
    note = f"Fast monitor refreshed entry with live option LTP {current:.2f}"
    if note not in str(record.get("reason", "")):
        record["reason"] = f"{record.get('reason', '-')}; {note}"
    return record


def run_fast_monitor(live_dir=config.LIVE_DIR, now=None, write_reports=True):
    """Monitor active exits and execute already queued WAITING signals quickly.

    This mode does not rescan stocks or rebuild strategy/option signals. It only
    works with the existing execution queue, making it safe to run every 10s.
    """
    now = (now or datetime.now()).replace(tzinfo=None)
    run_monitor(live_dir=live_dir, now=now, write_reports=False)

    portfolio = load_portfolio(now)
    active_positions = load_active_positions()
    portfolio = recompute_portfolio(portfolio, active_positions)
    records = _load_queue_records()
    updated_records = []
    warnings = []

    for record in records:
        status = str(record.get("queue_status") or "").upper()
        if status == "EXECUTED_PAPER":
            updated_records.append(record)
            continue
        if status not in {"WAITING", "WAITING_TRIGGER", "READY"}:
            updated_records.append(record)
            continue

        record = _refresh_data_age(record, now)
        if now > _valid_until(record, now):
            record["queue_status"] = "EXPIRED"
            record["rejection_reason"] = "Signal expired before fast monitor entry"
            updated_records.append(record)
            continue
        if not _is_delay_complete(record, now):
            record["queue_status"] = "WAITING"
            record["rejection_reason"] = "Entry delay buffer active; fast monitor waiting"
            updated_records.append(record)
            continue

        record = _refresh_record_premium_for_fast_entry(record, now)
        record = apply_position_sizing(record, portfolio)
        valid, reason = validate_signal(record, portfolio, active_positions, now=now)
        if not valid:
            record["queue_status"] = queue_status_for_rejection(reason)
            record["rejection_reason"] = reason
            updated_records.append(record)
            continue
        if int(record.get("quantity", 0) or 0) <= 0:
            record["queue_status"] = "REJECTED"
            record["rejection_reason"] = "Position size is zero after fast monitor risk checks"
            updated_records.append(record)
            continue

        trade, portfolio = enter_paper_trade(record, portfolio, now=now)
        active_positions = load_active_positions()
        record["queue_status"] = "EXECUTED_PAPER"
        record["rejection_reason"] = "Paper trade entered by fast monitor"
        updated_records.append(record)

    active_positions = load_active_positions()
    if write_reports:
        return _save_portfolio_and_reports(updated_records, active_positions, portfolio, warnings, now)
    portfolio = recompute_portfolio(portfolio, active_positions)
    portfolio["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    save_portfolio(portfolio)
    _save_queue_state(updated_records, now)
    return {}, updated_records, portfolio


def run_execution(live_dir=config.LIVE_DIR, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    run_monitor(live_dir=live_dir, now=now, write_reports=False)
    return run_signal_engine(live_dir=live_dir, now=now, write_reports=True)


def _print_summary(paths, records, portfolio):
    ready = sum(1 for row in records if row.get("queue_status") == "READY")
    waiting = sum(1 for row in records if row.get("queue_status") in {"WAITING", "WAITING_TRIGGER"})
    executed = sum(1 for row in records if row.get("queue_status") == "EXECUTED_PAPER")
    rejected = sum(1 for row in records if row.get("queue_status") in {"REJECTED", "MISSED", "EXPIRED", "ALREADY_ACTIVE"})
    print(f"Queue: ready={ready}, waiting={waiting}, executed={executed}, rejected/missed={rejected}")
    print(f"Capital: {portfolio.get('current_capital')} | Daily P&L: {portfolio.get('daily_pnl')}")
    if float(portfolio.get("realized_pnl", 0) or 0) <= -float(config.MAX_DAILY_REALIZED_LOSS):
        print("DAILY LOSS LIMIT REACHED")
    if paths.get("dashboard"):
        print(f"Dashboard: {paths['dashboard']}")


def _run_loop(mode, interval):
    print(f"Loop mode: {mode} | interval={interval}s")
    while True:
        if mode == "signal-loop":
            paths, records, portfolio = run_signal_engine()
        else:
            paths, records, portfolio = run_monitor()
        _print_summary(paths, records, portfolio)
        time.sleep(max(1, int(interval)))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Trading Assistant paper execution engine.")
    parser.add_argument(
        "--mode",
        choices=("full", "signal", "monitor", "fast-monitor", "signal-loop", "monitor-loop"),
        default="full",
        help="full=monitor then signal once; signal=queue/entry only; monitor=active exits only; fast-monitor=active exits plus matured queued entries.",
    )
    parser.add_argument("--interval", type=int, default=None, help="Loop interval in seconds.")
    args = parser.parse_args(argv)

    print("Trading Assistant Execution Engine — PAPER MODE")
    if args.mode in {"signal-loop", "monitor-loop"}:
        default_interval = (
            config.SIGNAL_ENGINE_INTERVAL_SECONDS
            if args.mode == "signal-loop"
            else config.EXECUTION_MONITOR_INTERVAL_SECONDS
        )
        _run_loop(args.mode, args.interval or default_interval)
        return 0
    if args.mode == "signal":
        paths, records, portfolio = run_signal_engine()
    elif args.mode == "monitor":
        paths, records, portfolio = run_monitor()
    elif args.mode == "fast-monitor":
        paths, records, portfolio = run_fast_monitor()
    else:
        paths, records, portfolio = run_execution()
    _print_summary(paths, records, portfolio)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
