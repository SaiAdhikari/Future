"""Risk and paper position sizing."""

import math

from execution_engine import config


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def apply_position_sizing(record, portfolio):
    entry = _num(record.get("entry_price"), 0)
    stop = _num(record.get("stop_loss"), 0)
    if entry <= 0 or stop <= 0 or stop >= entry:
        record["quantity"] = 0
        record["risk_amount"] = 0.0
        record["required_capital"] = 0.0
        return record
    risk_per_unit = abs(entry - stop)
    starting = _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
    max_risk = starting * config.MAX_SINGLE_TRADE_LOSS_PCT / 100
    available = _num(portfolio.get("available_capital"), 0)
    quantity_by_risk = math.floor(max_risk / risk_per_unit) if risk_per_unit > 0 else 0
    quantity_by_capital = math.floor(available / entry) if entry > 0 else 0
    quantity = max(0, min(quantity_by_risk, quantity_by_capital))
    record["quantity"] = int(quantity)
    record["risk_amount"] = round(quantity * risk_per_unit, 2)
    record["required_capital"] = round(quantity * entry, 2)
    return record

