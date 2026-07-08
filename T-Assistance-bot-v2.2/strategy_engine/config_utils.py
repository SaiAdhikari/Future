"""Small helpers for user-editable strategy configuration."""

from copy import deepcopy

import pandas as pd


AUTO_TRADE_DATE_VALUES = {"AUTO", "TODAY", "CURRENT", "CURRENT_DAY"}


def effective_trade_date(config, now):
    """Return the concrete trade date for a strategy config.

    Strategy configs are intentionally user-editable.  Using ``AUTO`` keeps the
    date from becoming stale while still allowing a fixed YYYY-MM-DD date for
    deliberate replay/testing.
    """
    value = config.get("trade_date")
    if value is None or str(value).strip() == "":
        raise ValueError("Missing strategy configuration: trade_date")
    if str(value).strip().upper() in AUTO_TRADE_DATE_VALUES:
        return pd.Timestamp(now).strftime("%Y-%m-%d")
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def normalized_strategy_config(config, now):
    """Return a copy of config with AUTO trade_date replaced by the run date."""
    result = deepcopy(config)
    result["trade_date"] = effective_trade_date(result, now)
    return result
