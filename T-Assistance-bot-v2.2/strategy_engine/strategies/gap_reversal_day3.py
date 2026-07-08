"""Gap Reversal Day-3 strategy for configured equity stocks only."""

from datetime import datetime
import json

import pandas as pd

from config import SECTORS, STOCKS
from strategy_engine.candle_utils import candle_time, completed_session_candles, normalize_candles
from strategy_engine.models import StrategyResult
from strategy_engine.strategy_config import STRATEGY_CACHE_DIR


GAP_CACHE_FILE = STRATEGY_CACHE_DIR / "gap_cache.json"
ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {"TARGET 2 HIT", "SL HIT", "FAILED", "INVALIDATED", "EXPIRED"}


def _timestamp(value):
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_localize(None)
    return stamp


def _read_cache(path=GAP_CACHE_FILE):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _write_cache(payload, path=GAP_CACHE_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def detect_gap_from_daily(daily_candles, minimum_gap_pct=1.0, now=None):
    """Return a Day2 gap candidate using the two latest completed daily candles."""
    frame = normalize_candles(daily_candles)
    if frame.empty:
        return None
    now = _timestamp(now or datetime.now())
    completed = frame[frame.index.date < now.date()]
    if len(completed) < 2:
        return None
    day1, day2 = completed.iloc[-2], completed.iloc[-1]
    day1_date = completed.index[-2].date().isoformat()
    day2_date = completed.index[-1].date().isoformat()
    day1_high, day1_low = float(day1["High"]), float(day1["Low"])
    day2_high, day2_low = float(day2["High"]), float(day2["Low"])
    if day1_high <= 0 or day1_low <= 0:
        return None

    if day2_low > day1_high:
        gap_pct = ((day2_low - day1_high) / day1_high) * 100
        if gap_pct >= float(minimum_gap_pct):
            return {
                "gap_type": "GAP_UP",
                "day1_date": day1_date,
                "day2_date": day2_date,
                "day2_high": round(day2_high, 2),
                "day2_low": round(day2_low, 2),
                "gap_percentage": round(gap_pct, 2),
            }
    if day2_high < day1_low:
        gap_pct = ((day1_low - day2_high) / day1_low) * 100
        if gap_pct >= float(minimum_gap_pct):
            return {
                "gap_type": "GAP_DOWN",
                "day1_date": day1_date,
                "day2_date": day2_date,
                "day2_high": round(day2_high, 2),
                "day2_low": round(day2_low, 2),
                "gap_percentage": round(gap_pct, 2),
            }
    return None


def find_day3_confirmation(intraday_candles, candidate, now):
    """Return option type, confirmation timestamp and candle after completed close confirmation."""
    frame = completed_session_candles(intraday_candles, now, timeframe_minutes=5)
    if frame.empty:
        return None, None, None
    gap_type = str(candidate.get("gap_type", "")).upper()
    day2_high = float(candidate["day2_high"])
    day2_low = float(candidate["day2_low"])
    for timestamp, candle in frame.iterrows():
        close = float(candle["Close"])
        if gap_type == "GAP_UP" and close < day2_low:
            return "PE", timestamp, candle
        if gap_type == "GAP_DOWN" and close > day2_high:
            return "CE", timestamp, candle
    return None, None, None


def _levels(option_type, candle, settings):
    buffer = float(settings.get("entry_buffer_points", 0.0))
    close, high, low = float(candle["Close"]), float(candle["High"]), float(candle["Low"])
    if option_type == "PE":
        entry = close
        stop = high + buffer
        risk = stop - entry
        target_1 = entry - risk * float(settings.get("target_1_rr", 1.0))
        target_2 = entry - risk * float(settings.get("target_2_rr", 2.0))
    else:
        entry = close
        stop = low - buffer
        risk = entry - stop
        target_1 = entry + risk * float(settings.get("target_1_rr", 1.0))
        target_2 = entry + risk * float(settings.get("target_2_rr", 2.0))
    return {
        "entry": round(entry, 2),
        "stop_loss": round(stop, 2),
        "target_1": round(target_1, 2),
        "target_2": round(target_2, 2),
        "risk_reward": "1:1 / 1:2",
        "target_rule": "T1 is 1:1 and T2 is 1:2 from confirmation candle risk",
    }


def _update_lifecycle(state, intraday_frame, candidate):
    signal_candle = pd.Timestamp(state["signal_candle_time"])
    option_type = state["option_type"]
    stop = float(state["stop_loss"])
    target_1 = float(state["target_1"])
    target_2 = float(state["target_2"])
    day2_low = float(candidate["day2_low"])
    day2_high = float(candidate["day2_high"])
    status = state.get("status", "ACTIVE")
    for _, candle in intraday_frame[intraday_frame.index > signal_candle].iterrows():
        high, low, close = float(candle["High"]), float(candle["Low"]), float(candle["Close"])
        if option_type == "PE":
            if close >= day2_low:
                status = "FAILED"
                break
            if high >= stop:
                status = "SL HIT"
                break
            if low <= target_2:
                status = "TARGET 2 HIT"
                break
            if low <= target_1:
                status = "TARGET 1 HIT"
        else:
            if close <= day2_high:
                status = "FAILED"
                break
            if low <= stop:
                status = "SL HIT"
                break
            if high >= target_2:
                status = "TARGET 2 HIT"
                break
            if high >= target_1:
                status = "TARGET 1 HIT"
    state["status"] = status
    state["action"] = "BUY" if status in ACTIVE_STATUSES else "CLOSED"
    return state


def _watch_result(config, candidate, now):
    option_type = "PE" if candidate["gap_type"] == "GAP_UP" else "CE"
    return StrategyResult(
        strategy_id=config["strategy_id"],
        strategy_name=config["strategy_name"],
        underlying=candidate["symbol"],
        option_type=option_type,
        option_symbol="-",
        priority=int(config.get("priority", 80)),
        status="PRE-BREAKOUT WATCH",
        signal_stage="WATCH_GAP_REVERSAL",
        level_basis="STOCK",
        action="WAIT",
        signal_time="-",
        last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        zone=candidate["day2_low"] if option_type == "PE" else candidate["day2_high"],
        strategy_quality=min(95.0, 60.0 + float(candidate["gap_percentage"]) * 5),
        levels_provisional=True,
        reason=(
            f"{candidate['gap_type']} of {candidate['gap_percentage']}% detected from "
            f"{candidate['day2_date']}; wait for completed 5-min close "
            f"{'below Day2 low' if option_type == 'PE' else 'above Day2 high'}."
        ),
    )


def _result(config, state, option_ltp, now):
    return StrategyResult(
        strategy_id=config["strategy_id"],
        strategy_name=config["strategy_name"],
        underlying=state["symbol"],
        option_type=state["option_type"],
        option_symbol=state["contract"]["tradingsymbol"],
        strike=state["contract"].get("strike"),
        expiry_date=str(state["contract"].get("expiry", "-")),
        priority=int(config.get("priority", 80)),
        status=state["status"],
        signal_stage="TRIGGERED" if state["status"] in ACTIVE_STATUSES else "CLOSED",
        level_basis="STOCK",
        action=state["action"],
        signal_time=state["signal_time"],
        trigger_candle_time=state["signal_candle_time"],
        last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        current_premium=round(float(option_ltp), 2),
        zone=state["zone"],
        breakout_capacity=state["gap_type"],
        seller_view="GAP UP FADE" if state["option_type"] == "PE" else "GAP DOWN RECOVERY",
        entry=state["entry"],
        stop_loss=state["stop_loss"],
        target_1=state["target_1"],
        target_2=state["target_2"],
        risk_reward=state["risk_reward"],
        target_rule=state["target_rule"],
        levels_provisional=False,
        reason=state["reason"],
    )


class GapReversalDay3:
    def run(self, config, provider, state_store, now):
        settings = config.get("settings", {})
        trade_date = pd.Timestamp(now).date().isoformat()
        payload, runtime = state_store.load_runtime(config["strategy_id"], trade_date)
        cache_payload = _read_cache()
        cache_payload.setdefault("trade_date", trade_date)
        cache_payload.setdefault("candidates", {})
        results, errors = [], []
        trades = runtime.setdefault("trades", {})

        for symbol in config.get("stocks", STOCKS):
            symbol = str(symbol).upper()
            try:
                daily = provider.equity_candles(
                    symbol, settings.get("daily_timeframe", "day"),
                    settings.get("daily_lookback_days", 8), now=now,
                )
                candidate = detect_gap_from_daily(
                    daily, settings.get("minimum_gap_pct", 1.0), now=now
                )
                if not candidate:
                    continue
                candidate.update({
                    "symbol": symbol,
                    "sector": SECTORS.get(symbol, "-"),
                    "trade_date": trade_date,
                })
                cache_payload["candidates"][symbol] = candidate
                intraday = provider.equity_candles(
                    symbol, settings.get("execution_timeframe", "5minute"),
                    settings.get("intraday_lookback_days", 3), now=now,
                )
                intraday_frame = completed_session_candles(
                    intraday, now, timeframe_minutes=int(settings.get("timeframe_minutes", 5))
                )
                if symbol in trades:
                    state = _update_lifecycle(trades[symbol], intraday_frame, candidate)
                    try:
                        option_ltp = provider.option_quotes([state["contract"]])[0]["ltp"]
                    except Exception:
                        option_ltp = state.get("last_option_ltp", 0)
                    state["last_option_ltp"] = option_ltp
                    trades[symbol] = state
                    results.append(_result(config, state, option_ltp, now))
                    continue

                option_type, signal_time, candle = find_day3_confirmation(intraday, candidate, now)
                if option_type is None:
                    results.append(_watch_result(config, candidate, now))
                    continue
                if pd.Timestamp(signal_time).time() > datetime.strptime(
                    settings.get("expire_new_entries_at", "15:00"), "%H:%M"
                ).time():
                    continue
                levels = _levels(option_type, candle, settings)
                try:
                    contract = provider.nearest_atm_contract(
                        symbol, float(candle["Close"]), option_type, as_of_date=trade_date
                    )
                    option_ltp = provider.option_quotes([contract])[0]["ltp"]
                except Exception as error:
                    errors.append(f"{symbol} {option_type} contract selection failed: {error}")
                    results.append(_watch_result(config, candidate, now))
                    continue
                state = {
                    "symbol": symbol,
                    "gap_type": candidate["gap_type"],
                    "option_type": option_type,
                    "contract": contract,
                    "status": "ACTIVE",
                    "action": "BUY",
                    "signal_time": candle_time(pd.Timestamp(signal_time) + pd.Timedelta(minutes=5)),
                    "signal_candle_time": candle_time(signal_time),
                    "zone": candidate["day2_low"] if option_type == "PE" else candidate["day2_high"],
                    **levels,
                    "last_option_ltp": option_ltp,
                    "reason": (
                        f"{candidate['gap_type']} Day3 reversal confirmed by completed 5-min close; "
                        f"SL is confirmation candle {'high' if option_type == 'PE' else 'low'}; "
                        f"{levels['target_rule']}."
                    ),
                }
                state = _update_lifecycle(state, intraday_frame, candidate)
                trades[symbol] = state
                results.append(_result(config, state, option_ltp, now))
            except Exception as error:
                errors.append(f"{symbol} gap reversal unavailable: {error}")

        runtime["trades"] = trades
        state_store.save_runtime(payload)
        _write_cache(cache_payload)
        return results, errors
