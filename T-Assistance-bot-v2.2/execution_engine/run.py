"""Run paper Execution Engine independently."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime

import pandas as pd

from execution_engine import config
from execution_engine.paper_broker import (
    TRADE_COLUMNS,
    enter_paper_trade,
    load_active_positions,
    update_active_positions,
)
from execution_engine.portfolio import load_portfolio, recompute_portfolio, save_portfolio
from execution_engine.queue_builder import build_queue
from execution_engine.reports import write_execution_reports
from execution_engine.risk_manager import apply_position_sizing
from execution_engine.journal import JOURNAL_COLUMNS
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


def run_execution(live_dir=config.LIVE_DIR, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_state_files()

    portfolio = load_portfolio(now)
    active_positions, _, portfolio = update_active_positions(portfolio, live_dir=live_dir, now=now)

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
            record["queue_status"] = "WAITING_TRIGGER"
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
    portfolio = recompute_portfolio(portfolio, active_positions)
    portfolio["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    save_portfolio(portfolio)
    _save_queue_state(records, now)
    _append_capital_curve(portfolio, now)
    paths = write_execution_reports(records, active_positions, portfolio, warnings)
    return paths, records, portfolio


def main(argv=None):
    print("Trading Assistant Execution Engine — PAPER MODE")
    paths, records, portfolio = run_execution()
    ready = sum(1 for row in records if row.get("queue_status") == "READY")
    waiting = sum(1 for row in records if row.get("queue_status") == "WAITING_TRIGGER")
    executed = sum(1 for row in records if row.get("queue_status") == "EXECUTED_PAPER")
    rejected = sum(1 for row in records if row.get("queue_status") in {"REJECTED", "MISSED", "EXPIRED", "ALREADY_ACTIVE"})
    print(f"Queue: ready={ready}, waiting={waiting}, executed={executed}, rejected/missed={rejected}")
    print(f"Capital: {portfolio.get('current_capital')} | Daily P&L: {portfolio.get('daily_pnl')}")
    print(f"Dashboard: {paths['dashboard']}")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
