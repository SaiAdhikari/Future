"""Deterministic 20–30 minute index movement evidence engine."""

from datetime import datetime
from pathlib import Path
import time

import pandas as pd

from data.market_data import get_historical_data
from intelligence.movement_config import INDEX_CONFIG, MIN_WEIGHT_COVERAGE_RATIO


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INDEX_OPTIONS_FILE = PROJECT_ROOT / "output" / "live" / "options" / "index" / "signals.csv"

MOVEMENT_COLUMNS = (
    "Index", "Data Time", "Outlook", "Movement Score", "Evidence",
    "Confirmation", "Weighted 15m %", "Breadth Up", "Breadth Down",
    "Breadth Flat", "Spot 15m %", "Spot EMA State", "OI View",
    "Weight Coverage %", "Constituents Used", "Component Detail",
    "Current Spot",
)


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _bool(value):
    if value is None or pd.isna(value):
        return False
    if isinstance(value, str):
        return value.strip().upper() in {"TRUE", "1", "YES"}
    return bool(value)


def _clamp(value, low, high):
    return max(low, min(value, high))


def _frame(candles):
    frame = candles.copy() if isinstance(candles, pd.DataFrame) else pd.DataFrame(candles)
    if frame.empty:
        return frame
    rename = {
        "date": "Datetime", "open": "Open", "high": "High", "low": "Low",
        "close": "Close", "volume": "Volume",
    }
    frame = frame.rename(columns=rename)
    if "Datetime" in frame.columns:
        frame["Datetime"] = pd.to_datetime(frame["Datetime"], errors="coerce")
        frame = frame.dropna(subset=["Datetime"]).set_index("Datetime")
    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame[~frame.index.isna()].sort_index()
    for column in ("Open", "High", "Low", "Close", "Volume"):
        if column not in frame.columns:
            frame[column] = 0.0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["Close"])


def _latest_session(frame):
    if frame.empty:
        return frame
    latest_date = frame.index[-1].date()
    return frame[frame.index.date == latest_date]


def _return(frame, periods):
    if len(frame) <= periods:
        return 0.0
    current = float(frame.iloc[-1]["Close"])
    previous = float(frame.iloc[-1 - periods]["Close"])
    return ((current / previous) - 1) * 100 if previous else 0.0


def _ema_state(frame):
    if len(frame) < 10:
        return "UNAVAILABLE", 0
    closes = frame["Close"].astype(float)
    ema8 = closes.ewm(span=8, adjust=False).mean()
    current = closes.iloc[-1]
    rising = ema8.iloc[-1] > ema8.iloc[-3]
    if current > ema8.iloc[-1] and rising:
        return "ABOVE / RISING", 1
    if current < ema8.iloc[-1] and not rising:
        return "BELOW / FALLING", -1
    return "MIXED", 0


def _volume_ratio(frame):
    if len(frame) < 6:
        return 1.0
    baseline = frame["Volume"].iloc[-21:-1]
    median = float(baseline.median()) if not baseline.empty else 0.0
    return float(frame.iloc[-1]["Volume"]) / median if median > 0 else 1.0


def _oi_evidence(row):
    if row is None:
        return 0.0, "UNAVAILABLE"
    score = 0.0
    labels = []
    if _bool(row.get("Put Writing Confirmed")):
        score += 8
        labels.append("PUT WRITING")
    if _bool(row.get("Call Writing Confirmed")):
        score -= 8
        labels.append("CALL WRITING")

    action = str(row.get("Action", row.get("Stock Action", ""))).upper()
    option_type = str(row.get("CE/PE", "")).upper()
    build = str(row.get("OI Analysis", "")).upper()
    if "LONG BUILD-UP" in build:
        score += 4 if option_type == "CE" else -4
        labels.append(f"{option_type} LONG BUILD-UP")
    elif "SHORT BUILD-UP" in build:
        score += -4 if option_type == "CE" else 4
        labels.append(f"{option_type} SHORT BUILD-UP")

    confluence = str(row.get("OI Price Confluence", "")).upper()
    if "CONFIRMED DIRECTIONAL" in confluence and action in {"BUY", "SELL"}:
        score += 3 if action == "BUY" else -3
        labels.append("OI/PRICE CONFIRMED")
    premium = str(row.get("Premium Momentum", "")).upper()
    if action in {"BUY", "SELL"} and ("BREAKOUT" in premium or "RISING" in premium):
        score += 2 if action == "BUY" else -2
    return _clamp(score, -15, 15), ", ".join(labels) or "NEUTRAL / UNCONFIRMED"


class ZerodhaMovementProvider:
    """Thin adapter over the existing authenticated market-data layer."""

    def __init__(self, request_interval_seconds=0.4):
        self.cache = {}
        self.request_interval_seconds = request_interval_seconds
        self.last_request_at = 0.0

    def candles(self, symbol):
        if symbol not in self.cache:
            elapsed = time.monotonic() - self.last_request_at
            wait = self.request_interval_seconds - elapsed
            if wait > 0:
                time.sleep(wait)
            try:
                self.cache[symbol] = get_historical_data(symbol, interval="5minute", days=2)
            finally:
                self.last_request_at = time.monotonic()
        return self.cache[symbol]


def analyze_index(index_name, provider, option_row=None):
    config = INDEX_CONFIG[index_name]
    expected_weight = sum(config["weights"].values())
    weighted_return = 0.0
    used_weight = 0.0
    up = down = flat = 0
    volume_balance = 0.0
    constituent_errors = []

    for symbol, weight in config["weights"].items():
        try:
            session = _latest_session(_frame(provider.candles(symbol)))
        except Exception as error:
            constituent_errors.append(f"{symbol}: {error}")
            continue
        if len(session) < 7:
            constituent_errors.append(f"{symbol}: insufficient candles")
            continue
        move = _return(session, 3)
        weighted_return += weight * move
        used_weight += weight
        if move > 0.03:
            up += 1
            direction = 1
        elif move < -0.03:
            down += 1
            direction = -1
        else:
            flat += 1
            direction = 0
        if _volume_ratio(session) >= 1.2:
            volume_balance += weight * direction

    coverage_ratio = used_weight / expected_weight if expected_weight else 0.0
    constituents_used = up + down + flat
    if used_weight:
        weighted_return /= used_weight
        volume_balance /= used_weight

    try:
        spot = _latest_session(_frame(provider.candles(config["spot_symbol"])))
    except Exception:
        spot = pd.DataFrame()
    if len(spot) < 7:
        return {
            "Index": index_name, "Data Time": "-", "Outlook": "DATA INSUFFICIENT",
            "Movement Score": 0, "Evidence": "LOW", "Confirmation": "UNAVAILABLE",
            "Weighted 15m %": round(weighted_return, 3), "Breadth Up": up,
            "Breadth Down": down, "Breadth Flat": flat, "Spot 15m %": 0,
            "Spot EMA State": "UNAVAILABLE", "OI View": "UNAVAILABLE",
            "Weight Coverage %": round(used_weight, 2),
            "Constituents Used": constituents_used,
            "Component Detail": "Index spot candles unavailable",
            "Current Spot": "-", "_frame": spot,
        }

    spot_move = _return(spot, 3)
    ema_state, ema_sign = _ema_state(spot)
    oi_score, oi_view = _oi_evidence(option_row)
    constituent_score = 35 * _clamp(weighted_return / 0.35, -1, 1)
    breadth_score = 20 * ((up - down) / constituents_used) if constituents_used else 0
    spot_score = 15 * _clamp(spot_move / 0.25, -1, 1) + (5 * ema_sign)
    volume_score = 10 * _clamp(volume_balance, -1, 1)
    total = _clamp(
        constituent_score + breadth_score + spot_score + oi_score + volume_score,
        -100,
        100,
    )

    signs = [
        1 if value > 3 else -1 if value < -3 else 0
        for value in (constituent_score, breadth_score, spot_score, oi_score)
    ]
    conflicted = signs.count(1) >= 2 and signs.count(-1) >= 2
    threshold = config["direction_threshold"]
    if coverage_ratio < MIN_WEIGHT_COVERAGE_RATIO:
        outlook = "DATA INSUFFICIENT"
    elif conflicted:
        outlook = "CONFLICTED"
    elif total >= threshold:
        outlook = "BULLISH"
    elif total <= -threshold:
        outlook = "BEARISH"
    elif abs(total) < 15:
        outlook = "SIDEWAYS"
    else:
        outlook = "CONFLICTED"

    magnitude = abs(total)
    if outlook not in {"BULLISH", "BEARISH"}:
        evidence = "LOW"
    else:
        evidence = (
            "HIGH" if magnitude >= 60 and coverage_ratio >= 0.9
            else "MODERATE" if magnitude >= 35
            else "LOW"
        )
    timestamp = spot.index[-1]
    if getattr(timestamp, "tzinfo", None) is not None:
        timestamp = timestamp.tz_localize(None)
    return {
        "Index": index_name,
        "Data Time": timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        "Outlook": outlook,
        "Movement Score": round(total, 1),
        "Evidence": evidence,
        "Confirmation": "PENDING",
        "Weighted 15m %": round(weighted_return, 3),
        "Breadth Up": up,
        "Breadth Down": down,
        "Breadth Flat": flat,
        "Spot 15m %": round(spot_move, 3),
        "Spot EMA State": ema_state,
        "OI View": oi_view,
        "Weight Coverage %": round(used_weight, 2),
        "Constituents Used": constituents_used,
        "Component Detail": (
            f"Constituents {constituent_score:+.1f}; Breadth {breadth_score:+.1f}; "
            f"Spot {spot_score:+.1f}; OI {oi_score:+.1f}; Volume {volume_score:+.1f}"
        ),
        "Current Spot": round(float(spot.iloc[-1]["Close"]), 2),
        "_frame": spot,
        "_errors": constituent_errors,
    }


def load_index_option_rows(path=INDEX_OPTIONS_FILE):
    try:
        frame = pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError):
        return {}
    return {
        str(row.get("Stock", "")).upper(): row
        for _, row in frame.iterrows()
    }


def calculate_movement(provider=None, index_options_path=INDEX_OPTIONS_FILE):
    provider = provider or ZerodhaMovementProvider()
    option_rows = load_index_option_rows(index_options_path)
    records = []
    frames = {}
    errors = []
    for index_name in INDEX_CONFIG:
        result = analyze_index(index_name, provider, option_rows.get(index_name))
        frames[index_name] = result.pop("_frame", pd.DataFrame())
        errors.extend(result.pop("_errors", []))
        records.append(result)
    return pd.DataFrame(records, columns=list(MOVEMENT_COLUMNS)), frames, errors
