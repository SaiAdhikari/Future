"""
==================================================
Trading Assistant V2.2
Market Data Engine
==================================================
"""

from datetime import datetime
from datetime import timedelta

import pandas as pd

from data.kite_client import get_kite
from data.instruments import InstrumentManager


_kite = None
_instrument_manager = None


def _clients():
    global _kite, _instrument_manager

    if _kite is None:
        _kite = get_kite()

    if _instrument_manager is None:
        _instrument_manager = InstrumentManager()

    return _kite, _instrument_manager


def get_historical_data(
    symbol,
    interval="5minute",
    days=30
):

    kite, instrument_manager = _clients()

    token = instrument_manager.token(symbol)

    to_date = datetime.now()

    from_date = to_date - timedelta(days=days)

    candles = kite.historical_data(
        instrument_token=token,
        from_date=from_date,
        to_date=to_date,
        interval=interval
    )

    df = pd.DataFrame(candles)

    if df.empty:
        raise Exception(
            f"No data returned for {symbol}"
        )

    df.rename(
        columns={
            "date": "Datetime",
            "open": "Open",
            "high": "High",
            "low": "Low",
            "close": "Close",
            "volume": "Volume"
        },
        inplace=True
    )

    df.set_index(
        "Datetime",
        inplace=True
    )

    return df


def test_connection():
    kite, _ = _clients()
    return kite.profile()
