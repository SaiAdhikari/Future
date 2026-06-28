"""Simple ATM strike selection without an option-chain dependency."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math

from option_engine.option_config import INDEX_STRIKE_INTERVALS


def strike_interval(stock_price):
    price = float(stock_price)
    if not math.isfinite(price) or price <= 0:
        raise ValueError("Stock close price must be a positive number")

    if price < 500:
        return 5
    if price < 2000:
        return 10
    return 50


def nearest_atm_strike(stock_price):
    interval = strike_interval(stock_price)

    return _round_to_interval(stock_price, interval)


def _round_to_interval(price_value, interval):

    try:
        price = Decimal(str(price_value))
        step = Decimal(interval)
        strike = (price / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as error:
        raise ValueError("Unable to calculate ATM strike") from error

    return int(strike * step)


def nearest_index_atm_strike(index_name, index_price):
    name = str(index_name).strip().upper()
    if name not in INDEX_STRIKE_INTERVALS:
        raise ValueError(f"Unsupported index: {name}")
    if not math.isfinite(float(index_price)) or float(index_price) <= 0:
        raise ValueError("Index close price must be a positive number")

    return _round_to_interval(index_price, INDEX_STRIKE_INTERVALS[name])


def suggested_option_symbol(stock, strike, option_type):
    return f"{str(stock).strip().upper()} {int(strike)} {option_type}"
