"""Pure helpers for completed option-premium candles."""

from datetime import timedelta

import pandas as pd


def normalize_candles(candles):
    frame = candles.copy() if isinstance(candles, pd.DataFrame) else pd.DataFrame(candles)
    if frame.empty:
        return frame
    frame = frame.rename(
        columns={
            "date": "Datetime", "open": "Open", "high": "High",
            "low": "Low", "close": "Close", "volume": "Volume", "oi": "OI",
        }
    )
    if "Datetime" in frame.columns:
        frame["Datetime"] = pd.to_datetime(frame["Datetime"], errors="coerce")
        frame = frame.dropna(subset=["Datetime"]).set_index("Datetime")
    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame[~frame.index.isna()].sort_index()
    if getattr(frame.index, "tz", None) is not None:
        frame.index = frame.index.tz_localize(None)
    for column in ("Open", "High", "Low", "Close", "Volume", "OI"):
        if column not in frame.columns:
            frame[column] = 0.0
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
    return frame


def completed_session_candles(candles, now, timeframe_minutes=5):
    frame = completed_candles(candles, now, timeframe_minutes)
    if frame.empty:
        return frame
    now = pd.Timestamp(now).tz_localize(None) if pd.Timestamp(now).tzinfo else pd.Timestamp(now)
    return frame[frame.index.date == now.date()]


def completed_candles(candles, now, timeframe_minutes=5):
    """Return completed candles while retaining prior sessions for indicator warm-up."""
    frame = normalize_candles(candles)
    if frame.empty:
        return frame
    now = pd.Timestamp(now).tz_localize(None) if pd.Timestamp(now).tzinfo else pd.Timestamp(now)
    completed_before = now - timedelta(minutes=timeframe_minutes)
    return frame[frame.index <= completed_before]


def ema8_state(frame):
    if len(frame) < 4:
        return "UNAVAILABLE", 0.0
    ema = frame["Close"].ewm(span=8, adjust=False).mean()
    current = float(frame.iloc[-1]["Close"])
    rising = ema.iloc[-1] > ema.iloc[-3]
    if current > ema.iloc[-1] and rising:
        return "ABOVE / RISING", float(ema.iloc[-1])
    if current < ema.iloc[-1] and not rising:
        return "BELOW / FALLING", float(ema.iloc[-1])
    return "MIXED", float(ema.iloc[-1])


def volume_ratio(frame, lookback=20):
    if len(frame) < 3:
        return 1.0
    baseline = frame["Volume"].iloc[-lookback - 1:-1]
    median = float(baseline.median()) if not baseline.empty else 0.0
    return float(frame.iloc[-1]["Volume"]) / median if median > 0 else 1.0


def candle_time(value):
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    return timestamp.strftime("%Y-%m-%d %H:%M:%S")
