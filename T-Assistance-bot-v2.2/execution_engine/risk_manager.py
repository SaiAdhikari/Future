"""Risk and paper position sizing."""

import math

from execution_engine import config


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _upper(value):
    return str(value or "").strip().upper()


def _is_trading_view(record):
    return _upper(record.get("source")) == _upper(
        getattr(config, "TRADING_VIEW_OBSERVATION_SOURCE", "TRADING_VIEW_SYSTEM")
    )


def _quick_target(entry):
    pct = _num(getattr(config, "QUICK_SCALP_TARGET_PCT", 0), 0)
    if pct <= 0:
        pct = (
            _num(getattr(config, "TARGET_PROFIT_PCT_MIN", 6), 6)
            + _num(getattr(config, "TARGET_PROFIT_PCT_MAX", 7), 7)
        ) / 2
    return round(entry * (1 + pct / 100), 2)


def apply_position_sizing(record, portfolio):
    entry = _num(record.get("entry_price"), 0)
    stop = _num(record.get("stop_loss"), 0)
    effective_entry = round(entry * (1 + config.SLIPPAGE_PCT / 100), 2)
    if entry <= 0 or stop <= 0 or stop >= effective_entry:
        record["quantity"] = 0
        record["risk_amount"] = 0.0
        record["required_capital"] = 0.0
        return record
    risk_per_unit = abs(effective_entry - stop)
    original_t1 = _num(record.get("target_1"), 0)
    original_t2 = _num(record.get("target_2"), 0)
    record["entry_price"] = effective_entry
    if getattr(config, "FULL_EXIT_AT_TARGET_1", False):
        record["target_1"] = _quick_target(effective_entry)
        record["target_2"] = 0.0 if getattr(config, "DISABLE_TARGET_2", True) else record["target_1"]
    elif (
        getattr(config, "USE_EXPLICIT_TARGETS_FOR_PRE_MOMENTUM", True)
        and _upper(record.get("source")) == "PRE_MOMENTUM"
        and original_t1 > effective_entry
        and original_t2 > effective_entry
    ):
        record["target_1"] = round(original_t1, 2)
        record["target_2"] = round(original_t2, 2)
    else:
        record["target_1"] = round(
            effective_entry
            + risk_per_unit * getattr(config, "TARGET_1_R_MULTIPLE", 1.0),
            2,
        )
        record["target_2"] = round(
            effective_entry
            + risk_per_unit * getattr(config, "TARGET_2_R_MULTIPLE", 1.5),
            2,
        )
    starting = _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
    capital_per_trade = _num(
        getattr(config, "CAPITAL_PER_TRADE", 0),
        starting / max(1, config.MAX_ACTIVE_TRADES),
    )
    if capital_per_trade <= 0:
        capital_per_trade = starting / max(1, config.MAX_ACTIVE_TRADES)
    percent_risk = capital_per_trade * config.MAX_SINGLE_TRADE_LOSS_PCT / 100
    max_risk = min(
        percent_risk,
        _num(getattr(config, "MAX_SINGLE_TRADE_RISK", percent_risk), percent_risk),
    )
    available_field = (
        "available_capital"
        if getattr(config, "COMBINED_EXECUTION_POOL", False)
        else (
            "trading_view_available_capital"
            if _is_trading_view(record)
            else "system_available_capital"
        )
    )
    available = _num(portfolio.get(available_field), _num(portfolio.get("available_capital"), 0))
    max_capital = min(available, capital_per_trade)
    quantity_by_risk = math.floor(max_risk / risk_per_unit) if risk_per_unit > 0 else 0
    quantity_by_capital = math.floor(max_capital / effective_entry) if effective_entry > 0 else 0
    quantity = max(0, min(quantity_by_risk, quantity_by_capital))
    record["quantity"] = int(quantity)
    record["risk_amount"] = round(quantity * risk_per_unit, 2)
    record["required_capital"] = round(quantity * effective_entry, 2)
    return record
