"""Virtual broker for paper-mode option buying."""

from datetime import datetime

import pandas as pd

from execution_engine import config
from execution_engine.journal import append_event
from execution_engine.portfolio import recompute_portfolio
from execution_engine.queue_builder import latest_premium_lookup
from execution_engine.trade_state import read_csv, read_json, write_csv, write_json


ACTIVE_STATUSES = {"WAITING_FOR_FILL", "ACTIVE", "TARGET_1_HIT", "PARTIAL_EXIT"}
CLOSED_STATUSES = {"SL_HIT", "TARGET_2_HIT", "TIME_EXIT", "SIGNAL_INVALIDATED", "EXITED", "CLOSED", "EXPIRED"}
TRADE_COLUMNS = (
    "execution_id", "signal_id", "source", "strategy_name", "underlying",
    "option_symbol", "option_type", "entry_time", "exit_time", "entry_price",
    "exit_price", "stop_loss", "target_1", "target_2", "quantity",
    "remaining_quantity", "capital_blocked", "realized_pnl", "unrealized_pnl",
    "status", "result", "reason",
)


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _upper(value):
    return str(value or "").strip().upper()


def load_active_positions():
    payload = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})
    return payload.get("positions", [])


def save_active_positions(positions):
    write_json(config.ACTIVE_POSITIONS_STATE, {"positions": positions})


def load_trades():
    return read_csv(config.PAPER_TRADES_STATE, TRADE_COLUMNS)


def save_trades(frame):
    write_csv(config.PAPER_TRADES_STATE, frame.reindex(columns=list(TRADE_COLUMNS)))


def _upsert_trade(trade):
    frame = load_trades()
    if frame.empty:
        frame = pd.DataFrame(columns=list(TRADE_COLUMNS))
    mask = frame["execution_id"].astype(str).eq(str(trade["execution_id"]))
    row = {column: trade.get(column, "") for column in TRADE_COLUMNS}
    if mask.any():
        for column, value in row.items():
            frame.loc[mask, column] = value
    else:
        frame = pd.concat([frame, pd.DataFrame([row])], ignore_index=True)
    save_trades(frame)


def _force_exit_time(now):
    hour, minute = (int(part) for part in config.FORCE_EXIT_TIME.split(":"))
    return now.time() >= now.replace(hour=hour, minute=minute, second=0, microsecond=0).time()


def enter_paper_trade(signal, portfolio, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    entry = _num(signal.get("entry_price"), 0)
    quantity = int(float(signal.get("quantity", 0) or 0))
    slippage_entry = round(entry * (1 + config.SLIPPAGE_PCT / 100), 2)
    trade = {
        "execution_id": signal["execution_id"],
        "signal_id": signal["signal_id"],
        "source": signal["source"],
        "strategy_name": signal.get("strategy_name", signal["source"]),
        "underlying": signal["underlying"],
        "option_symbol": signal["option_symbol"],
        "option_type": signal["option_type"],
        "entry_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "exit_time": "",
        "entry_price": slippage_entry,
        "exit_price": "",
        "stop_loss": round(_num(signal.get("stop_loss"), 0), 2),
        "target_1": round(_num(signal.get("target_1"), 0), 2),
        "target_2": round(_num(signal.get("target_2"), 0), 2),
        "quantity": quantity,
        "remaining_quantity": quantity,
        "capital_blocked": round(quantity * slippage_entry, 2),
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "status": "ACTIVE",
        "result": "OPEN",
        "reason": signal.get("reason", "-"),
        "current_premium": slippage_entry,
        "target_1_booked": False,
    }
    positions = load_active_positions()
    positions.append(trade)
    save_active_positions(positions)
    _upsert_trade(trade)
    portfolio["trades_today"] = int(portfolio.get("trades_today", 0) or 0) + 1
    portfolio = recompute_portfolio(portfolio, positions)
    append_event(now.strftime("%Y-%m-%d %H:%M:%S"), "PAPER_ENTRY", trade, "Virtual paper trade entered")
    return trade, portfolio


def _realize(trade, exit_price, exit_qty):
    entry = _num(trade.get("entry_price"), 0)
    pnl = (exit_price - entry) * exit_qty
    trade["realized_pnl"] = round(_num(trade.get("realized_pnl"), 0) + pnl, 2)
    trade["remaining_quantity"] = int(float(trade.get("remaining_quantity", 0) or 0) - exit_qty)
    return round(pnl, 2)


def _close_trade(trade, status, exit_price, now, portfolio, message):
    remaining = int(float(trade.get("remaining_quantity", 0) or 0))
    exit_pnl = 0.0
    if remaining > 0:
        exit_pnl = _realize(trade, exit_price, remaining)
    trade["exit_price"] = round(exit_price, 2)
    trade["exit_time"] = now.strftime("%Y-%m-%d %H:%M:%S")
    trade["status"] = status
    trade["result"] = "WIN" if _num(trade.get("realized_pnl"), 0) > 0 else "LOSS"
    portfolio["realized_pnl"] = round(
        _num(portfolio.get("realized_pnl"), 0) + exit_pnl, 2
    )
    portfolio["current_capital"] = round(
        _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
        + _num(portfolio.get("realized_pnl"), 0),
        2,
    )
    append_event(now.strftime("%Y-%m-%d %H:%M:%S"), status, trade, message)
    return trade, portfolio


def update_active_positions(portfolio, live_dir=config.LIVE_DIR, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    positions = load_active_positions()
    if not positions:
        portfolio = recompute_portfolio(portfolio, [])
        return [], [], portfolio
    premiums = latest_premium_lookup(live_dir=live_dir, now=now)
    updated = []
    closed = []
    for trade in positions:
        status = _upper(trade.get("status"))
        if status not in ACTIVE_STATUSES:
            closed.append(trade)
            continue
        option = str(trade.get("option_symbol", "")).upper()
        current = _num(premiums.get(option, trade.get("current_premium", trade.get("entry_price"))), 0)
        trade["current_premium"] = round(current, 2)
        remaining = int(float(trade.get("remaining_quantity", 0) or 0))
        entry = _num(trade.get("entry_price"), 0)
        trade["unrealized_pnl"] = round((current - entry) * remaining, 2)

        if _force_exit_time(now):
            trade, portfolio = _close_trade(trade, "TIME_EXIT", current, now, portfolio, "Force exit time reached")
            closed.append(trade)
        elif current <= _num(trade.get("stop_loss"), 0):
            trade, portfolio = _close_trade(trade, "SL_HIT", current, now, portfolio, "Paper SL hit")
            closed.append(trade)
        elif current >= _num(trade.get("target_2"), 0) and _num(trade.get("target_2"), 0) > 0:
            trade, portfolio = _close_trade(trade, "TARGET_2_HIT", current, now, portfolio, "Paper Target 2 hit")
            closed.append(trade)
        elif current >= _num(trade.get("target_1"), 0) and not trade.get("target_1_booked"):
            exit_qty = max(1, remaining // 2)
            exit_pnl = _realize(trade, current, exit_qty)
            trade["target_1_booked"] = True
            trade["status"] = "TARGET_1_HIT"
            trade["stop_loss"] = trade["entry_price"]
            portfolio["realized_pnl"] = round(
                _num(portfolio.get("realized_pnl"), 0) + exit_pnl, 2
            )
            portfolio["current_capital"] = round(
                _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
                + _num(portfolio.get("realized_pnl"), 0),
                2,
            )
            append_event(now.strftime("%Y-%m-%d %H:%M:%S"), "TARGET_1_HIT", trade, "Booked 50%; SL moved to entry")
            updated.append(trade)
        else:
            updated.append(trade)
        _upsert_trade(trade)
    save_active_positions(updated)
    portfolio = recompute_portfolio(portfolio, updated)
    return updated, closed, portfolio
