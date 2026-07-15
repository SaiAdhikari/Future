"""Trading View System strategy translated from the user's Pine logic.

The Pine strategy gives stock/index direction.  This module converts the
direction into a selected ATM option and only emits a paper-tradable row when:

- underlying Supertrend agrees with direction;
- CMO/momentum confluence agrees;
- selected option premium itself has bullish Supertrend, because we buy options;
- session and basic liquidity/volume filters pass.

It is intentionally isolated as a strategy so its paper performance can be
measured separately before merging any idea into the main system.
"""

from datetime import datetime

import pandas as pd

from config import SECTORS, STOCKS
from strategy_engine.candle_utils import candle_time, completed_candles, normalize_candles
from strategy_engine.models import StrategyResult


ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}


def _num(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _session_ok(now, settings):
    stamp = pd.Timestamp(now)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_localize(None)
    start = datetime.strptime(settings.get("session_start", "09:30"), "%H:%M").time()
    end = datetime.strptime(settings.get("session_end", "14:45"), "%H:%M").time()
    return start <= stamp.time() <= end


def _wilder_rma(series, length):
    return series.ewm(alpha=1 / int(length), adjust=False).mean()


def _atr(frame, period=10):
    high = frame["High"].astype(float)
    low = frame["Low"].astype(float)
    close = frame["Close"].astype(float)
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return _wilder_rma(tr, period)


def _supertrend(frame, period=10, multiplier=1.5):
    if len(frame) < max(period + 2, 12):
        return None
    high = frame["High"].astype(float)
    low = frame["Low"].astype(float)
    close = frame["Close"].astype(float)
    atr = _atr(frame, period)
    hl2 = (high + low) / 2
    upper = hl2 + multiplier * atr
    lower = hl2 - multiplier * atr
    final_upper = upper.copy()
    final_lower = lower.copy()
    trend = pd.Series(index=frame.index, dtype="float64")
    st_line = pd.Series(index=frame.index, dtype="float64")
    for index in range(len(frame)):
        if index == 0 or pd.isna(atr.iloc[index]):
            trend.iloc[index] = 1
            st_line.iloc[index] = final_lower.iloc[index]
            continue
        if upper.iloc[index] < final_upper.iloc[index - 1] or close.iloc[index - 1] > final_upper.iloc[index - 1]:
            final_upper.iloc[index] = upper.iloc[index]
        else:
            final_upper.iloc[index] = final_upper.iloc[index - 1]
        if lower.iloc[index] > final_lower.iloc[index - 1] or close.iloc[index - 1] < final_lower.iloc[index - 1]:
            final_lower.iloc[index] = lower.iloc[index]
        else:
            final_lower.iloc[index] = final_lower.iloc[index - 1]
        if close.iloc[index] > final_upper.iloc[index - 1]:
            trend.iloc[index] = 1
        elif close.iloc[index] < final_lower.iloc[index - 1]:
            trend.iloc[index] = -1
        else:
            trend.iloc[index] = trend.iloc[index - 1]
        st_line.iloc[index] = final_lower.iloc[index] if trend.iloc[index] > 0 else final_upper.iloc[index]
    return {
        "trend": "BULLISH" if trend.iloc[-1] > 0 else "BEARISH",
        "previous_trend": "BULLISH" if trend.iloc[-2] > 0 else "BEARISH",
        "line": float(st_line.iloc[-1]),
        "flip_bull": trend.iloc[-1] > 0 and trend.iloc[-2] <= 0,
        "flip_bear": trend.iloc[-1] < 0 and trend.iloc[-2] >= 0,
    }


def _rsi(close, length=14):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = _wilder_rma(gain, length)
    avg_loss = _wilder_rma(loss, length)
    rs = avg_gain / avg_loss.replace(0, pd.NA)
    return (100 - (100 / (1 + rs))).fillna(50)


def _cmo(close, length=9):
    # Close-based CMO approximation of the Pine HMA CMO logic.  Direction is the
    # important part here; exact TradingView HMA internals are not required for
    # paper separation.
    delta = close.diff()
    up = delta.clip(lower=0).rolling(length).sum()
    down = (-delta.clip(upper=0)).rolling(length).sum()
    return ((up - down) * 100 / (up + down).replace(0, pd.NA)).fillna(0)


def _adx(frame, length=14):
    if len(frame) < length + 2:
        return pd.Series([0.0] * len(frame), index=frame.index)
    high = frame["High"].astype(float)
    low = frame["Low"].astype(float)
    close = frame["Close"].astype(float)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    atr = _atr(frame, length).replace(0, pd.NA)
    plus_di = 100 * _wilder_rma(plus_dm, length) / atr
    minus_di = 100 * _wilder_rma(minus_dm, length) / atr
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, pd.NA)) * 100
    return _wilder_rma(dx.fillna(0), length).fillna(0)


def _pa_pattern(frame):
    if len(frame) < 3:
        return "-", "NEUTRAL"
    latest = frame.iloc[-1]
    prev = frame.iloc[-2]
    third = frame.iloc[-3]
    open_, high, low, close = map(float, (latest["Open"], latest["High"], latest["Low"], latest["Close"]))
    p_open, p_high, p_low, p_close = map(float, (prev["Open"], prev["High"], prev["Low"], prev["Close"]))
    t_open, t_close = float(third["Open"]), float(third["Close"])
    candle_range = max(high - low, 0.0)
    body = abs(close - open_)
    body_pct = body / candle_range if candle_range else 0.0
    upper_wick = high - max(open_, close)
    lower_wick = min(open_, close) - low
    green = close > open_
    red = close < open_
    prev_green = p_close > p_open
    prev_red = p_close < p_open
    third_green = t_close > t_open
    third_red = t_close < t_open

    if prev_red and green and close > p_open and open_ <= p_close and body > abs(p_close - p_open):
        return "Bullish Engulfing", "BULLISH"
    if prev_green and red and close < p_open and open_ >= p_close and body > abs(p_close - p_open):
        return "Bearish Engulfing", "BEARISH"
    if lower_wick >= body * 2 and upper_wick <= body * 0.5 and body > 0:
        return "Hammer", "BULLISH"
    if upper_wick >= body * 2 and lower_wick <= body * 0.5 and body > 0:
        return "Shooting Star", "BEARISH"
    if third_red and abs(p_close - p_open) / max(p_high - p_low, 0.01) < 0.3 and green and close > (t_open + t_close) / 2:
        return "Morning Star", "BULLISH"
    if third_green and abs(p_close - p_open) / max(p_high - p_low, 0.01) < 0.3 and red and close < (t_open + t_close) / 2:
        return "Evening Star", "BEARISH"
    if green and prev_green and third_green and close > p_close > t_close and body_pct > 0.5:
        return "3 White Soldiers", "BULLISH"
    if red and prev_red and third_red and close < p_close < t_close and body_pct > 0.5:
        return "3 Black Crows", "BEARISH"
    if high < p_high and low > p_low:
        return "Inside Bar", "NEUTRAL"
    return "-", "NEUTRAL"


def _support_resistance(frame, lookback=20):
    recent = frame.tail(int(lookback))
    if recent.empty:
        return None, None
    return float(recent["Low"].min()), float(recent["High"].max())


def _score_direction(frame, settings):
    if len(frame) < int(settings.get("min_candles", 60)):
        return None
    close = frame["Close"].astype(float)
    latest_close = float(close.iloc[-1])
    supertrend = _supertrend(
        frame,
        period=int(settings.get("supertrend_period", 10)),
        multiplier=float(settings.get("supertrend_multiplier", 1.5)),
    )
    if not supertrend:
        return None
    rsi = float(_rsi(close, int(settings.get("rsi_length", 14))).iloc[-1])
    cmo = float(_cmo(close, int(settings.get("cmo_length", 9))).iloc[-1])
    vol_sma = frame["Volume"].rolling(20).mean()
    vol_ratio = float(frame["Volume"].iloc[-1] / vol_sma.iloc[-1]) if vol_sma.iloc[-1] else 1.0
    vol_ok = vol_ratio >= float(settings.get("volume_multiplier", 1.2))
    adx_value = float(_adx(frame, int(settings.get("adx_length", 14))).iloc[-1])
    regime_ok = adx_value >= float(settings.get("adx_min", 15.0))
    ema = close.ewm(span=int(settings.get("ltf_ema_length", 50)), adjust=False).mean()
    ltf_bull = latest_close > float(ema.iloc[-1])
    ltf_bear = latest_close < float(ema.iloc[-1])
    support, resistance = _support_resistance(frame, int(settings.get("sr_lookback", 20)))
    near_support = support is not None and abs(latest_close - support) / latest_close < 0.003
    near_resistance = resistance is not None and abs(latest_close - resistance) / latest_close < 0.003
    breaking_resistance = resistance is not None and latest_close > resistance and float(close.iloc[-2]) <= resistance
    breaking_support = support is not None and latest_close < support and float(close.iloc[-2]) >= support
    pattern, pattern_bias = _pa_pattern(frame)

    bull_score = 0
    bear_score = 0
    reasons_bull = []
    reasons_bear = []

    if supertrend["trend"] == "BULLISH":
        bull_score += 2
        reasons_bull.append("underlying Supertrend green")
    if supertrend["trend"] == "BEARISH":
        bear_score += 2
        reasons_bear.append("underlying Supertrend red")
    if supertrend["flip_bull"]:
        bull_score += 2
        reasons_bull.append("fresh Supertrend bull flip")
    if supertrend["flip_bear"]:
        bear_score += 2
        reasons_bear.append("fresh Supertrend bear flip")
    if cmo > 0:
        bull_score += 1
        reasons_bull.append(f"CMO positive {cmo:.1f}")
    if cmo < 0:
        bear_score += 1
        reasons_bear.append(f"CMO negative {cmo:.1f}")
    if cmo > 35:
        bull_score += 1
        reasons_bull.append("strong bullish CMO")
    if cmo < -35:
        bear_score += 1
        reasons_bear.append("strong bearish CMO")
    if rsi < int(settings.get("rsi_overbought", 70)):
        bull_score += 1
    if rsi > int(settings.get("rsi_oversold", 30)):
        bear_score += 1
    if vol_ok:
        bull_score += 1
        bear_score += 1
    if regime_ok:
        bull_score += 1
        bear_score += 1
    if ltf_bull:
        bull_score += 1
        reasons_bull.append("above EMA trend filter")
    if ltf_bear:
        bear_score += 1
        reasons_bear.append("below EMA trend filter")
    if pattern_bias == "BULLISH":
        bull_score += 2
        reasons_bull.append(pattern)
    if pattern_bias == "BEARISH":
        bear_score += 2
        reasons_bear.append(pattern)
    if near_support:
        bull_score += 1
        reasons_bull.append("near support")
    if near_resistance:
        bear_score += 1
        reasons_bear.append("near resistance")
    if breaking_resistance:
        bull_score += 1
        reasons_bull.append("resistance breakout")
    if breaking_support:
        bear_score += 1
        reasons_bear.append("support breakdown")

    min_score = float(settings.get("minimum_score", 7))
    direction = None
    score = 0
    reasons = []
    option_type = "-"
    if bull_score >= min_score and bull_score > bear_score and supertrend["trend"] == "BULLISH" and cmo > 0 and ltf_bull:
        direction = "BUY"
        option_type = "CE"
        score = bull_score
        reasons = reasons_bull
    elif bear_score >= min_score and bear_score > bull_score and supertrend["trend"] == "BEARISH" and cmo < 0 and ltf_bear:
        direction = "SELL"
        option_type = "PE"
        score = bear_score
        reasons = reasons_bear
    return {
        "direction": direction,
        "option_type": option_type,
        "score": score,
        "bull_score": bull_score,
        "bear_score": bear_score,
        "reasons": reasons,
        "close": latest_close,
        "supertrend": supertrend,
        "rsi": rsi,
        "cmo": cmo,
        "vol_ratio": vol_ratio,
        "adx": adx_value,
        "pattern": pattern,
        "support": support,
        "resistance": resistance,
    }


def _option_supertrend_allows(option_type, option_frame, settings):
    option_st = _supertrend(
        option_frame,
        period=int(settings.get("option_supertrend_period", 10)),
        multiplier=float(settings.get("option_supertrend_multiplier", 1.5)),
    )
    if not option_st:
        return False, "OPTION_ST_UNAVAILABLE", "-"
    # We buy options.  For both CE and PE, the selected option premium should be
    # in bullish Supertrend.  The underlying chart is already green for CE and
    # red for PE.
    allowed = option_st["trend"] == "BULLISH"
    note = (
        f"{option_type} option premium Supertrend is green"
        if allowed else f"{option_type} option premium Supertrend is not green"
    )
    return allowed, option_st["trend"], note


def _symbols(config, now):
    configured = config.get("symbols") or []
    if configured:
        return [str(symbol).upper() for symbol in configured]
    settings = config.get("settings", {})
    max_symbols = int(settings.get("max_symbols", 30))
    scanner_csv = settings.get("scanner_csv")
    if scanner_csv:
        try:
            frame = pd.read_csv(scanner_csv)
            symbol_col = "Stock" if "Stock" in frame.columns else "Symbol"
            if symbol_col in frame.columns:
                if "Opportunity Score" in frame.columns:
                    frame["Opportunity Score"] = pd.to_numeric(frame["Opportunity Score"], errors="coerce").fillna(0)
                    frame = frame.sort_values("Opportunity Score", ascending=False)
                return [str(value).upper() for value in frame[symbol_col].dropna().head(max_symbols)]
        except Exception:
            pass
    return [str(symbol).upper() for symbol in STOCKS[:max_symbols]]

def _parse_time(value, default):
    try:
        return datetime.strptime(str(value), "%H:%M").time()
    except (TypeError, ValueError):
        return datetime.strptime(default, "%H:%M").time()


def _entry_cutoff_ok(now, settings):
    stamp = pd.Timestamp(now)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_localize(None)
    cutoff = _parse_time(
        settings.get("fresh_entry_cutoff", settings.get("entry_cutoff", "14:15")),
        "14:15",
    )
    return stamp.time() <= cutoff


def _target_multipliers(now, settings):
    stamp = pd.Timestamp(now)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_localize(None)
    late_start = _parse_time(settings.get("late_day_target_start", "13:45"), "13:45")
    if stamp.time() >= late_start:
        return (
            float(settings.get("late_day_target_1_r", 0.6)),
            float(settings.get("late_day_target_2_r", 1.0)),
        )
    return (
        float(settings.get("target_1_r", 1.0)),
        float(settings.get("target_2_r", 1.5)),
    )


def _option_pattern_allows(option_frame, settings):
    pattern, bias = _pa_pattern(option_frame)
    require_confirmation = bool(settings.get("require_option_premium_pattern", True))
    if bias == "BEARISH":
        return False, pattern, bias, f"option premium rejection pattern: {pattern}"
    if require_confirmation and bias != "BULLISH":
        return False, pattern, bias, f"option premium confirmation missing: {pattern}"
    return True, pattern, bias, f"option premium pattern confirms: {pattern}"


def _option_extension_allows(option_frame, settings):
    if not bool(settings.get("block_extended_candles", True)):
        return True, "extension guard disabled"
    if option_frame is None or option_frame.empty or len(option_frame) < 8:
        return True, "extension guard data unavailable"
    latest = option_frame.iloc[-1]
    close = float(latest["Close"])
    high = float(latest["High"])
    low = float(latest["Low"])
    open_ = float(latest["Open"])
    ema8 = option_frame["Close"].astype(float).ewm(span=8, adjust=False).mean().iloc[-1]
    max_ema_ext = float(settings.get("max_option_ema8_extension_pct", 8.0))
    if ema8 > 0:
        ext_pct = ((close - float(ema8)) / float(ema8)) * 100
        if ext_pct > max_ema_ext:
            return False, f"option premium extended {ext_pct:.1f}% above EMA8"
    candle_range = max(high - low, 0.0)
    if close > 0 and candle_range > 0:
        range_pct = candle_range / close * 100
        max_range = float(settings.get("max_option_candle_range_pct", 18.0))
        if range_pct > max_range:
            return False, f"option candle range too large {range_pct:.1f}%"
        body = abs(close - open_)
        upper_wick = high - max(open_, close)
        close_pos = (close - low) / candle_range
        if body > 0 and upper_wick >= body * 1.4 and close_pos < 0.7:
            return False, "option candle has rejection wick near top"
    return True, "option extension acceptable"


def _candidate_rank(signal, option_ltp, option_pattern, option_pattern_bias, settings):
    premium = float(option_ltp or 0)
    score = float(signal["score"]) * 10
    score += min(float(signal.get("vol_ratio", 1.0)), 3.0) * 6
    score += min(float(signal.get("adx", 0.0)), 45.0) * 0.6
    if option_pattern_bias == "BULLISH":
        score += 22
    if signal["option_type"] == "CE" and signal["supertrend"].get("flip_bull"):
        score += 10
    if signal["option_type"] == "PE" and signal["supertrend"].get("flip_bear"):
        score += 10
    if premium >= float(settings.get("min_option_premium", 15.0)):
        score += 8
    else:
        score -= 100
    return round(score, 2)


def _result(
    config,
    symbol,
    signal,
    contract,
    option_ltp,
    status,
    action,
    now,
    reason,
    option_st="-",
    settings=None,
):
    settings = settings or {}
    premium = round(float(option_ltp), 2)
    stop_pct = float(settings.get("quick_stop_loss_pct", 5.5))
    stop = round(premium * (1 - stop_pct / 100), 2)
    risk = premium - stop
    quick_pct = float(settings.get("quick_target_pct", 6.0))
    target_1 = round(premium * (1 + quick_pct / 100), 2)
    target_2 = None
    direction_label = "LONG / CE" if signal["option_type"] == "CE" else "SHORT / PE"
    signal_time = candle_time(signal["trigger_time"])
    risk_reward = f"Quick {quick_pct:g}%" if action == "BUY" else "-"
    target_rule = (
        f"Option premium quick target={quick_pct:g}%; SL={stop_pct:g}%; "
        "no target 2; execution engine still applies slippage/risk cap."
    )
    return StrategyResult(
        strategy_id=config["strategy_id"],
        strategy_name=config["strategy_name"],
        strategy_key=f"{config['strategy_id']}_{symbol}_{signal['option_type']}_{signal_time}",
        underlying=symbol,
        option_type=signal["option_type"],
        option_symbol=contract["tradingsymbol"] if contract else "-",
        strike=contract.get("strike") if contract else None,
        expiry_date=str(contract.get("expiry", "-")) if contract else "-",
        priority=int(config.get("priority", 95)),
        status=status,
        signal_stage="TRADING_VIEW_BUY" if action == "BUY" else "WATCH_TRADING_VIEW",
        level_basis="OPTION PREMIUM",
        action=action,
        signal_time=signal_time if action == "BUY" else "-",
        trigger_candle_time=signal_time,
        last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        current_premium=premium if premium > 0 else None,
        zone=round(signal["support"] if signal["option_type"] == "CE" else signal["resistance"], 2)
        if signal.get("support") and signal.get("resistance") else None,
        breakout_capacity=direction_label,
        seller_view=f"Underlying ST={signal['supertrend']['trend']} | Option ST={option_st}",
        entry=premium if action == "BUY" else None,
        stop_loss=stop if action == "BUY" else None,
        target_1=target_1 if action == "BUY" else None,
        target_2=target_2 if action == "BUY" else None,
        risk_reward=risk_reward,
        target_rule=target_rule,
        strategy_quality=min(100.0, 55.0 + float(signal["score"]) * 5),
        confluence_count=int(signal["score"]),
        levels_provisional=action != "BUY",
        reason=reason,
    )


class TradingViewSystem:
    def run(self, config, provider, state_store, now):
        settings = config.get("settings", {})
        results, errors = [], []
        if not _session_ok(now, settings):
            return [], []
        timeframe = settings.get("timeframe", "5minute")
        timeframe_minutes = int(settings.get("timeframe_minutes", 5))
        lookback_days = int(settings.get("lookback_days", 5))
        show_watchlist = settings.get("show_watchlist", True)
        min_premium = float(settings.get("min_option_premium", 15.0))
        entry_cutoff_ok = _entry_cutoff_ok(now, settings)
        max_buy_per_batch = max(1, int(settings.get("max_buy_signals_per_batch", 1)))

        candidates = []

        for symbol in _symbols(config, now):
            try:
                raw = provider.equity_candles(symbol, timeframe, lookback_days, now=now)
                frame = completed_candles(raw, now, timeframe_minutes=timeframe_minutes)
                frame = frame[frame.index.date <= pd.Timestamp(now).date()]
                signal = _score_direction(frame, settings)
                if not signal or not signal.get("direction"):
                    continue
                signal["trigger_time"] = frame.index[-1] + pd.Timedelta(minutes=timeframe_minutes)
                contract = provider.nearest_atm_contract(
                    symbol, signal["close"], signal["option_type"], as_of_date=now
                )
                option_quote = provider.option_quotes([contract])[0]
                option_ltp = float(option_quote["ltp"] or 0)
                option_raw = provider.intraday_candles(
                    contract, timeframe, lookback_days
                )
                option_frame = completed_candles(
                    option_raw, now, timeframe_minutes=timeframe_minutes
                )
                option_allowed, option_st, option_note = _option_supertrend_allows(
                    signal["option_type"], option_frame, settings
                )
                pattern_ok, option_pattern, option_pattern_bias, option_pattern_note = _option_pattern_allows(
                    option_frame, settings
                )
                extension_ok, extension_note = _option_extension_allows(option_frame, settings)
                reason = (
                    f"TradingView confluence {signal['score']} "
                    f"(bull={signal['bull_score']}, bear={signal['bear_score']}); "
                    f"{'; '.join(signal['reasons'][:5])}; "
                    f"RSI={signal['rsi']:.1f}, CMO={signal['cmo']:.1f}, "
                    f"ADX={signal['adx']:.1f}, Vol={signal['vol_ratio']:.2f}x; "
                    f"{option_note}; {option_pattern_note}; {extension_note}."
                )
                watch_reason = None
                if not entry_cutoff_ok:
                    watch_reason = (
                        "TradingView skipped fresh entry: late session cutoff reached; "
                        "watch only, no new paper BUY."
                    )
                elif option_ltp < min_premium:
                    watch_reason = (
                        f"TradingView skipped fresh entry: option premium below minimum "
                        f"{option_ltp:.2f} < {min_premium:.2f}."
                    )
                elif not option_allowed:
                    watch_reason = "TradingView skipped fresh entry: option premium Supertrend is not green."
                elif not pattern_ok:
                    watch_reason = f"TradingView skipped fresh entry: {option_pattern_note}."
                elif not extension_ok:
                    watch_reason = f"TradingView skipped fresh entry: {extension_note}."
                elif signal["option_type"] == "CE" and signal["rsi"] > float(settings.get("max_bull_rsi_for_entry", 82.0)):
                    watch_reason = (
                        f"TradingView skipped fresh entry: bullish RSI overextended "
                        f"{signal['rsi']:.1f}."
                    )
                elif signal["option_type"] == "PE" and signal["rsi"] < float(settings.get("min_bear_rsi_for_entry", 18.0)):
                    watch_reason = (
                        f"TradingView skipped fresh entry: bearish RSI overextended "
                        f"{signal['rsi']:.1f}."
                    )

                if watch_reason:
                    if show_watchlist:
                        results.append(_result(
                            config, symbol, signal, contract, option_ltp,
                            "REVERSAL WATCH", "WAIT", now,
                            f"{reason} {watch_reason}",
                            option_st=option_st,
                            settings=settings,
                        ))
                    continue

                rank = _candidate_rank(signal, option_ltp, option_pattern, option_pattern_bias, settings)
                candidates.append({
                    "rank": rank,
                    "symbol": symbol,
                    "signal": signal,
                    "contract": contract,
                    "option_ltp": option_ltp,
                    "reason": (
                        f"{reason} TradingView batch rank={rank}; "
                        "eligible for one-best-per-candle selection."
                    ),
                    "option_st": option_st,
                })
            except Exception as error:
                errors.append(f"{symbol}: Trading View System failed: {error}")
                continue

        candidates = sorted(
            candidates,
            key=lambda item: (
                item["rank"],
                float(item["signal"].get("score", 0)),
                float(item["signal"].get("vol_ratio", 0)),
                float(item["option_ltp"]),
            ),
            reverse=True,
        )
        selected = candidates[:max_buy_per_batch]
        skipped = candidates[max_buy_per_batch:]
        selected_symbols = ", ".join(item["symbol"] for item in selected) or "-"

        for item in selected:
            results.append(_result(
                config, item["symbol"], item["signal"], item["contract"], item["option_ltp"],
                "WAITING FOR ENTRY", "BUY", now,
                f"{item['reason']} Selected as best TradingView candidate for this candle batch.",
                option_st=item["option_st"],
                settings=settings,
            ))

        if show_watchlist:
            for item in skipped:
                results.append(_result(
                    config, item["symbol"], item["signal"], item["contract"], item["option_ltp"],
                    "REVERSAL WATCH", "WAIT", now,
                    (
                        f"{item['reason']} TradingView batch skipped: only "
                        f"{max_buy_per_batch} BUY allowed per candle batch; selected={selected_symbols}."
                    ),
                    option_st=item["option_st"],
                    settings=settings,
                ))

        return results, errors
