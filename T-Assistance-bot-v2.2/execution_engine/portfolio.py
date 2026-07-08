"""Virtual paper portfolio state."""

from datetime import datetime

from execution_engine import config
from execution_engine.trade_state import read_json, write_json


def default_portfolio(now=None):
    now = now or datetime.now()
    return {
        "mode": config.EXECUTION_MODE,
        "trade_date": now.date().isoformat(),
        "starting_capital": float(config.STARTING_CAPITAL),
        "current_capital": float(config.STARTING_CAPITAL),
        "available_capital": float(config.STARTING_CAPITAL),
        "blocked_capital": 0.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "daily_pnl": 0.0,
        "daily_return_pct": 0.0,
        "trades_today": 0,
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    }


def load_portfolio(now=None):
    now = now or datetime.now()
    portfolio = read_json(config.PAPER_PORTFOLIO_STATE, default_portfolio(now))
    if portfolio.get("trade_date") != now.date().isoformat():
        portfolio = default_portfolio(now)
    return portfolio


def save_portfolio(portfolio):
    write_json(config.PAPER_PORTFOLIO_STATE, portfolio)


def recompute_portfolio(portfolio, active_positions):
    blocked = 0.0
    unrealized = 0.0
    for trade in active_positions:
        status = str(trade.get("status", "")).upper()
        if status not in {"WAITING_FOR_FILL", "ACTIVE", "TARGET_1_HIT", "PARTIAL_EXIT"}:
            continue
        quantity = float(trade.get("remaining_quantity", trade.get("quantity", 0)) or 0)
        entry = float(trade.get("entry_price", 0) or 0)
        current = float(trade.get("current_premium", entry) or entry)
        blocked += quantity * entry
        unrealized += (current - entry) * quantity
    portfolio["blocked_capital"] = round(blocked, 2)
    portfolio["available_capital"] = round(
        float(portfolio.get("current_capital", 0) or 0) - blocked, 2
    )
    portfolio["unrealized_pnl"] = round(unrealized, 2)
    portfolio["daily_pnl"] = round(
        float(portfolio.get("realized_pnl", 0) or 0) + unrealized, 2
    )
    starting = float(portfolio.get("starting_capital", config.STARTING_CAPITAL) or config.STARTING_CAPITAL)
    portfolio["daily_return_pct"] = round((portfolio["daily_pnl"] / starting) * 100, 2) if starting else 0.0
    return portfolio

