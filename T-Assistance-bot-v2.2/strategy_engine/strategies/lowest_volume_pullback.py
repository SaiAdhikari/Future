"""Lowest Volume Intraday Pullback strategy for scanner-selected stocks."""

from datetime import datetime

import pandas as pd

from config import SECTORS
from strategy_engine.candle_utils import candle_time, completed_candles, completed_session_candles
from strategy_engine.models import StrategyResult
from strategy_engine.strategy_config import PROJECT_ROOT


SCANNER_FILE = PROJECT_ROOT / "output" / "live" / "scanner.csv"
ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {"TARGET 2 HIT", "SL HIT", "EXPIRED", "INVALIDATED", "LATE"}


def _read_csv(path):
    try:
        return pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError, UnicodeError):
        return pd.DataFrame()


def _value(row, *names, default="-"):
    for name in names:
        value = row.get(name, "")
        if value is not None and not pd.isna(value) and str(value).strip() not in (
            "", "nan", "<NA>", "None",
        ):
            return value
    return default


def _upper(value):
    return str(value or "").strip().upper()


def _direction(row):
    stage = _upper(_value(row, "Signal Stage", default=""))
    action = _upper(_value(row, "Action", default=""))
    trend = _upper(_value(row, "Trend", default=""))
    if action == "BUY" or "BUY" in stage or "BULLISH" in trend:
        return "BUY"
    if action == "SELL" or "SELL" in stage or "BEARISH" in trend:
        return "SELL"
    return "WATCH"


def scanner_candidates(scanner):
    if scanner.empty or "Stock" not in scanner.columns:
        return []
    rows = []
    for _, row in scanner.iterrows():
        stage = _upper(_value(row, "Signal Stage", default=""))
        direction = _direction(row)
        if direction not in {"BUY", "SELL"}:
            continue
        if not any(word in stage for word in ("MOMENTUM", "PREPARE", "CONFIRMED")):
            continue
        rows.append(row.to_dict())
    return rows


def _market_sector_allows(scanner, row, direction):
    if scanner.empty:
        return True
    stock = _upper(_value(row, "Stock", default=""))
    sector = _value(row, "Sector", default=SECTORS.get(stock, "-"))
    trends = scanner.get("Trend", pd.Series(dtype=str)).astype(str).str.upper()
    market_bullish = trends.str.contains("BULLISH").sum()
    market_bearish = trends.str.contains("BEARISH").sum()
    sector_rows = scanner[
        scanner.get("Sector", pd.Series("", index=scanner.index)).astype(str).str.upper().eq(str(sector).upper())
    ]
    sector_trends = sector_rows.get("Trend", pd.Series(dtype=str)).astype(str).str.upper()
    sector_bullish = sector_trends.str.contains("BULLISH").sum()
    sector_bearish = sector_trends.str.contains("BEARISH").sum()
    if direction == "BUY":
        return market_bullish >= market_bearish or sector_bullish >= sector_bearish
    return market_bearish >= market_bullish or sector_bearish >= sector_bullish


def opening_baseline(session):
    early = session[session.index.strftime("%H:%M").isin(("09:15", "09:20", "09:25"))]
    if len(early) < 3:
        return None
    opening_high = float(early["High"].max())
    opening_low = float(early["Low"].min())
    return {
        "volume_1": float(early.iloc[0]["Volume"]),
        "volume_2": float(early.iloc[1]["Volume"]),
        "volume_3": float(early.iloc[2]["Volume"]),
        "baseline_volume": float(early["Volume"].min()),
        "opening_high": round(opening_high, 2),
        "opening_low": round(opening_low, 2),
        "opening_range": round(opening_high - opening_low, 2),
    }


def _ema_trend(frame, direction):
    if len(frame) < 55:
        return False
    ema20 = frame["Close"].ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = frame["Close"].ewm(span=50, adjust=False).mean().iloc[-1]
    return ema20 > ema50 if direction == "BUY" else ema20 < ema50


def _body_ok(candle, minimum_body_pct):
    high, low = float(candle["High"]), float(candle["Low"])
    if high <= low:
        return False
    body_ratio = abs(float(candle["Close"]) - float(candle["Open"])) / (high - low)
    return body_ratio >= float(minimum_body_pct)


def _is_signal_candle(candle, previous, baseline_volume, direction, minimum_body_pct):
    open_, close = float(candle["Open"]), float(candle["Close"])
    volume = float(candle["Volume"])
    prev_volume = float(previous["Volume"])
    if volume >= float(baseline_volume) or volume >= prev_volume:
        return False
    if not _body_ok(candle, minimum_body_pct):
        return False
    if direction == "BUY":
        return close < open_
    return close > open_


def find_pullback_signal(frame, baseline, direction, settings):
    if len(frame) < 5:
        return None, None
    lookback = int(settings.get("entry_valid_candles", 4)) + 1
    minimum_body_pct = float(settings.get("minimum_body_pct", 0.30))
    candidates = frame.tail(max(lookback + 1, 6))
    baseline_volume = baseline["baseline_volume"]
    for idx in range(len(candidates) - 1, 0, -1):
        timestamp = candidates.index[idx]
        candle = candidates.iloc[idx]
        previous = candidates.iloc[idx - 1]
        if _is_signal_candle(candle, previous, baseline_volume, direction, minimum_body_pct):
            return timestamp, candle
    return None, None


def _levels(candle, direction, settings):
    tick = float(settings.get("tick_size", 0.05))
    high, low = float(candle["High"]), float(candle["Low"])
    if direction == "BUY":
        entry = high + tick
        stop = low - tick
        risk = entry - stop
        target_1 = entry + risk * float(settings.get("target_1_rr", 2.0))
    else:
        entry = low - tick
        stop = high + tick
        risk = stop - entry
        target_1 = entry - risk * float(settings.get("target_1_rr", 2.0))
    return {
        "entry": round(entry, 2),
        "stop_loss": round(stop, 2),
        "target_1": round(target_1, 2),
        "target_2": None,
        "risk_reward": "1:2 + trail",
        "target_rule": "T1 is 1:2; book 50%, move SL to cost, trail rest until 15:15",
    }


def _update_lifecycle(state, frame, settings):
    signal_time = pd.Timestamp(state["signal_candle_time"])
    direction = state["direction"]
    entry = float(state["entry"])
    stop = float(state["stop_loss"])
    target_1 = float(state["target_1"])
    status = state.get("status", "WAITING FOR ENTRY")
    valid_candles = int(settings.get("entry_valid_candles", 4))
    later = frame[frame.index > signal_time]
    for index, candle in later.iterrows():
        high, low = float(candle["High"]), float(candle["Low"])
        candles_after = int((index - signal_time) / pd.Timedelta(minutes=5))
        if status == "WAITING FOR ENTRY" and candles_after > valid_candles:
            status = "EXPIRED"
            break
        if status == "WAITING FOR ENTRY":
            triggered = high >= entry if direction == "BUY" else low <= entry
            if not triggered:
                continue
            status = "ACTIVE"
        if direction == "BUY":
            if low <= stop:
                status = "SL HIT"
                break
            if high >= target_1:
                status = "TARGET 1 HIT"
        else:
            if high >= stop:
                status = "SL HIT"
                break
            if low <= target_1:
                status = "TARGET 1 HIT"
    state["status"] = status
    state["action"] = direction if status in ACTIVE_STATUSES else "CLOSED"
    return state


def _result(config, state, current_price, now):
    return StrategyResult(
        strategy_id=config["strategy_id"],
        strategy_name=config["strategy_name"],
        underlying=state["symbol"],
        option_type="STOCK",
        option_symbol=state["symbol"],
        priority=int(config.get("priority", 85)),
        status=state["status"],
        signal_stage="PULLBACK_ENTRY" if state["status"] in ACTIVE_STATUSES else "CLOSED",
        level_basis="STOCK",
        action=state["action"],
        signal_time=state["signal_time"],
        trigger_candle_time=state["signal_candle_time"],
        last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        current_premium=round(float(current_price), 2),
        zone=state.get("baseline_volume"),
        breakout_capacity="LOW VOLUME PULLBACK",
        seller_view=state["direction"],
        entry=state["entry"],
        stop_loss=state["stop_loss"],
        target_1=state["target_1"],
        target_2=state.get("target_2"),
        risk_reward=state["risk_reward"],
        target_rule=state["target_rule"],
        strategy_quality=state.get("strategy_quality", 75.0),
        levels_provisional=False,
        reason=state["reason"],
    )


class LowestVolumeIntradayPullback:
    def run(self, config, provider, state_store, now):
        scanner = _read_csv(config.get("scanner_file", SCANNER_FILE))
        candidates = scanner_candidates(scanner)
        trade_date = pd.Timestamp(now).date().isoformat()
        payload, runtime = state_store.load_runtime(config["strategy_id"], trade_date)
        baselines = runtime.setdefault("baselines", {})
        trades = runtime.setdefault("trades", {})
        settings = config.get("settings", {})
        results, errors = [], []

        for row in candidates:
            symbol = _upper(_value(row, "Stock", default=""))
            direction = _direction(row)
            if not symbol or direction not in {"BUY", "SELL"}:
                continue
            if not _market_sector_allows(scanner, row, direction):
                continue
            try:
                raw = provider.equity_candles(
                    symbol, settings.get("timeframe", "5minute"),
                    settings.get("lookback_days", 5), now=now,
                )
                frame = completed_candles(raw, now, timeframe_minutes=5)
                session = completed_session_candles(raw, now, timeframe_minutes=5)
                if session.empty:
                    continue
                baseline = baselines.get(symbol) or opening_baseline(session)
                if baseline is None:
                    continue
                baselines[symbol] = baseline
                trade_key = f"{symbol}_{direction}"
                if trade_key in trades:
                    state = trades[trade_key]
                    if not _ema_trend(frame, direction) and state.get("status") == "WAITING FOR ENTRY":
                        state["status"] = "INVALIDATED"
                        state["action"] = "CLOSED"
                    else:
                        state = _update_lifecycle(state, session, settings)
                    trades[trade_key] = state
                    results.append(_result(config, state, session.iloc[-1]["Close"], now))
                    continue
                if not _ema_trend(frame, direction):
                    continue
                signal_time, candle = find_pullback_signal(session, baseline, direction, settings)
                if signal_time is None:
                    continue
                levels = _levels(candle, direction, settings)
                state = {
                    "symbol": symbol,
                    "direction": direction,
                    "status": "WAITING FOR ENTRY",
                    "action": direction,
                    "signal_time": candle_time(pd.Timestamp(signal_time) + pd.Timedelta(minutes=5)),
                    "signal_candle_time": candle_time(signal_time),
                    "baseline_volume": baseline["baseline_volume"],
                    **levels,
                    "strategy_quality": min(
                        95.0,
                        65.0 + float(_value(row, "Opportunity Score", default=0)) * 0.2,
                    ),
                    "reason": (
                        f"{direction} scanner setup; latest pullback candle volume is below "
                        f"opening baseline and previous candle; EMA20/EMA50 trend aligned; "
                        f"entry valid for {settings.get('entry_valid_candles', 4)} candles."
                    ),
                }
                state = _update_lifecycle(state, session, settings)
                trades[trade_key] = state
                results.append(_result(config, state, session.iloc[-1]["Close"], now))
            except Exception as error:
                errors.append(f"{symbol} low-volume pullback unavailable: {error}")

        runtime["baselines"] = baselines
        runtime["trades"] = trades
        state_store.save_runtime(payload)
        return results, errors
