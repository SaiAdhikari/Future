"""Read-only market data helpers for tracking active paper option trades.

This module never places orders.  It only reads Zerodha quotes/candles so paper
positions can be closed when SL/targets are touched between scheduler cycles.
"""

from datetime import date, datetime, timedelta

import pandas as pd

from execution_engine import config


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime().replace(tzinfo=None)


def _num(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _load_instruments(kite):
    path = config.NFO_INSTRUMENTS_STATE
    current = path.exists() and datetime.fromtimestamp(path.stat().st_mtime).date() == date.today()
    if current:
        frame = pd.read_csv(path)
    else:
        frame = pd.DataFrame(kite.instruments("NFO"))
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(path, index=False)
    if "tradingsymbol" not in frame.columns:
        return pd.DataFrame()
    return frame


def _resolve_contract(kite, tradingsymbol):
    frame = _load_instruments(kite)
    if frame.empty:
        return None
    rows = frame[frame["tradingsymbol"].astype(str).str.upper().eq(str(tradingsymbol).upper())]
    if rows.empty:
        return None
    row = rows.iloc[0]
    token = _num(row.get("instrument_token"), 0)
    if token <= 0:
        return None
    return {
        "tradingsymbol": str(row.get("tradingsymbol")),
        "instrument_token": int(token),
    }


def active_option_snapshot(tradingsymbol, entry_time, now=None):
    """Return latest LTP plus completed 5-minute candles from entry time to now.

    Returns None if Zerodha is unavailable.  Paper execution then falls back to
    generated output files / last known premium.
    """
    now = (now or datetime.now()).replace(tzinfo=None)
    entry = _timestamp(entry_time) or now
    entry_candle_start = entry.replace(
        minute=(entry.minute // 5) * 5,
        second=0,
        microsecond=0,
    )
    from_date = max(entry_candle_start, now - timedelta(days=1))
    try:
        from data.kite_client import get_kite

        kite = get_kite()
        contract = _resolve_contract(kite, tradingsymbol)
        if not contract:
            return None
        quote_key = f"NFO:{contract['tradingsymbol']}"
        quote = kite.quote([quote_key]).get(quote_key, {})
        candles = kite.historical_data(
            instrument_token=contract["instrument_token"],
            from_date=from_date,
            to_date=now,
            interval=config.ACTIVE_OPTION_CANDLE_INTERVAL,
            continuous=False,
            oi=True,
        )
    except Exception:
        return None

    completed = []
    for candle in candles or []:
        candle_time = _timestamp(candle.get("date"))
        if not candle_time:
            continue
        candle_end = candle_time + timedelta(minutes=5)
        if candle_time >= entry_candle_start and candle_end <= now:
            completed.append({
                "time": candle_time.strftime("%Y-%m-%d %H:%M:%S"),
                "open": _num(candle.get("open"), 0),
                "high": _num(candle.get("high"), 0),
                "low": _num(candle.get("low"), 0),
                "close": _num(candle.get("close"), 0),
            })

    last_price = _num(quote.get("last_price"), 0)
    if not last_price and completed:
        last_price = _num(completed[-1].get("close"), 0)

    highs = [_num(candle.get("high"), 0) for candle in completed if _num(candle.get("high"), 0) > 0]
    lows = [_num(candle.get("low"), 0) for candle in completed if _num(candle.get("low"), 0) > 0]
    last_candle_time = completed[-1]["time"] if completed else ""

    return {
        "current": last_price,
        "high_since_entry": max(highs) if highs else 0.0,
        "low_since_entry": min(lows) if lows else 0.0,
        "last_candle_time": last_candle_time,
        "candles": completed,
        "source": "ZERODHA_COMPLETED_5M_CANDLES",
    }


def option_ltp_snapshot(tradingsymbol, now=None):
    """Return current option LTP only.

    This is intentionally lighter than historical candle fetches and is used by
    the fast paper monitor to reduce entry/exit lag. It remains read-only and
    never places orders.
    """
    now = (now or datetime.now()).replace(tzinfo=None)
    try:
        from data.kite_client import get_kite

        kite = get_kite()
        contract = _resolve_contract(kite, tradingsymbol)
        if not contract:
            return None
        quote_key = f"NFO:{contract['tradingsymbol']}"
        quote = kite.quote([quote_key]).get(quote_key, {})
    except Exception:
        return None

    last_price = _num(quote.get("last_price"), 0)
    if last_price <= 0:
        return None
    return {
        "current": last_price,
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "ZERODHA_LIVE_LTP",
    }


def recent_option_snapshot(tradingsymbol, now=None, lookback_minutes=None):
    """Return recent completed option-premium candles for pre-entry checks.

    This is read-only and fail-closed-to-neutral: if Zerodha data is not
    available, callers can still continue without using candlestick filters.
    """
    now = (now or datetime.now()).replace(tzinfo=None)
    lookback = int(lookback_minutes or getattr(config, "PATTERN_LOOKBACK_MINUTES", 45))
    from_date = now - timedelta(minutes=max(15, lookback))
    try:
        from data.kite_client import get_kite

        kite = get_kite()
        contract = _resolve_contract(kite, tradingsymbol)
        if not contract:
            return None
        quote_key = f"NFO:{contract['tradingsymbol']}"
        quote = kite.quote([quote_key]).get(quote_key, {})
        candles = kite.historical_data(
            instrument_token=contract["instrument_token"],
            from_date=from_date,
            to_date=now,
            interval=config.ACTIVE_OPTION_CANDLE_INTERVAL,
            continuous=False,
            oi=True,
        )
    except Exception:
        return None

    completed = []
    for candle in candles or []:
        candle_time = _timestamp(candle.get("date"))
        if not candle_time:
            continue
        candle_end = candle_time + timedelta(minutes=5)
        if candle_end <= now:
            completed.append({
                "time": candle_time.strftime("%Y-%m-%d %H:%M:%S"),
                "open": _num(candle.get("open"), 0),
                "high": _num(candle.get("high"), 0),
                "low": _num(candle.get("low"), 0),
                "close": _num(candle.get("close"), 0),
            })

    last_price = _num(quote.get("last_price"), 0)
    if not last_price and completed:
        last_price = _num(completed[-1].get("close"), 0)

    return {
        "current": last_price,
        "last_candle_time": completed[-1]["time"] if completed else "",
        "candles": completed,
        "source": "ZERODHA_RECENT_5M_CANDLES",
    }
