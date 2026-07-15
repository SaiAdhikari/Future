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
        "system_current_capital": float(config.STARTING_CAPITAL),
        "system_available_capital": float(config.STARTING_CAPITAL),
        "system_blocked_capital": 0.0,
        "system_realized_pnl": 0.0,
        "system_unrealized_pnl": 0.0,
        "system_daily_pnl": 0.0,
        "trading_view_current_capital": float(config.STARTING_CAPITAL),
        "trading_view_available_capital": float(config.STARTING_CAPITAL),
        "trading_view_blocked_capital": 0.0,
        "trading_view_realized_pnl": 0.0,
        "trading_view_unrealized_pnl": 0.0,
        "trading_view_daily_pnl": 0.0,
        "trading_view_trades_today": 0,
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    }


def load_portfolio(now=None):
    now = now or datetime.now()
    portfolio = read_json(config.PAPER_PORTFOLIO_STATE, default_portfolio(now))
    if portfolio.get("trade_date") != now.date().isoformat():
        portfolio = default_portfolio(now)
    configured_capital = float(config.STARTING_CAPITAL)
    if float(portfolio.get("starting_capital", 0) or 0) != configured_capital:
        realized = float(portfolio.get("realized_pnl", 0) or 0)
        portfolio["starting_capital"] = configured_capital
        portfolio["current_capital"] = round(configured_capital + realized, 2)
    return portfolio


def save_portfolio(portfolio):
    write_json(config.PAPER_PORTFOLIO_STATE, portfolio)


def is_trading_view_source(source):
    return str(source or "").strip().upper() == str(
        getattr(config, "TRADING_VIEW_OBSERVATION_SOURCE", "TRADING_VIEW_SYSTEM")
    ).upper()


def recompute_portfolio(portfolio, active_positions):
    system_blocked = 0.0
    system_unrealized = 0.0
    trading_view_blocked = 0.0
    trading_view_unrealized = 0.0
    for trade in active_positions:
        status = str(trade.get("status", "")).upper()
        if status not in {
            "WAITING_FOR_FILL", "ENTERED", "ACTIVE", "TARGET_1_HIT",
            "PARTIAL_EXIT", "BREAKEVEN",
        }:
            continue
        quantity = float(trade.get("remaining_quantity", trade.get("quantity", 0)) or 0)
        entry = float(trade.get("entry_price", 0) or 0)
        current = float(trade.get("current_premium", entry) or entry)
        if is_trading_view_source(trade.get("source")):
            trading_view_blocked += quantity * entry
            trading_view_unrealized += (current - entry) * quantity
        else:
            system_blocked += quantity * entry
            system_unrealized += (current - entry) * quantity

    starting = float(portfolio.get("starting_capital", config.STARTING_CAPITAL) or config.STARTING_CAPITAL)
    system_realized = float(portfolio.get("system_realized_pnl", 0) or 0)
    trading_view_realized = float(portfolio.get("trading_view_realized_pnl", 0) or 0)
    # Backward compatibility: if old state has realized P&L but no split fields,
    # treat it as system P&L.
    if system_realized == 0 and trading_view_realized == 0 and float(portfolio.get("realized_pnl", 0) or 0) != 0:
        system_realized = float(portfolio.get("realized_pnl", 0) or 0)

    portfolio["system_blocked_capital"] = round(system_blocked, 2)
    portfolio["system_unrealized_pnl"] = round(system_unrealized, 2)
    portfolio["system_realized_pnl"] = round(system_realized, 2)
    portfolio["system_current_capital"] = round(starting + system_realized, 2)
    portfolio["system_available_capital"] = round(portfolio["system_current_capital"] - system_blocked, 2)
    portfolio["system_daily_pnl"] = round(system_realized + system_unrealized, 2)

    portfolio["trading_view_blocked_capital"] = round(trading_view_blocked, 2)
    portfolio["trading_view_unrealized_pnl"] = round(trading_view_unrealized, 2)
    portfolio["trading_view_realized_pnl"] = round(trading_view_realized, 2)
    portfolio["trading_view_current_capital"] = round(starting + trading_view_realized, 2)
    portfolio["trading_view_available_capital"] = round(
        portfolio["trading_view_current_capital"] - trading_view_blocked, 2
    )
    portfolio["trading_view_daily_pnl"] = round(trading_view_realized + trading_view_unrealized, 2)

    blocked = system_blocked + trading_view_blocked
    unrealized = system_unrealized + trading_view_unrealized
    realized = system_realized + trading_view_realized
    portfolio["realized_pnl"] = round(realized, 2)
    portfolio["blocked_capital"] = round(blocked, 2)
    portfolio["available_capital"] = round(
        float(portfolio.get("current_capital", 0) or 0) - blocked, 2
    )
    portfolio["unrealized_pnl"] = round(unrealized, 2)
    portfolio["current_capital"] = round(starting + realized, 2)
    portfolio["daily_pnl"] = round(realized + unrealized, 2)
    portfolio["daily_return_pct"] = round((portfolio["daily_pnl"] / starting) * 100, 2) if starting else 0.0
    return portfolio
