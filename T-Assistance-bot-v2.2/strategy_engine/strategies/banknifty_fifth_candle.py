"""BANKNIFTY fifth same-colour candle breakout strategy."""

import pandas as pd

from strategy_engine.candle_utils import candle_time, completed_session_candles
from strategy_engine.config_utils import effective_trade_date
from strategy_engine.models import StrategyResult


ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {
    "TARGET 2 HIT", "SL HIT", "EXPIRED", "INVALIDATED BEFORE ENTRY",
    "SETUP RANGE TOO WIDE",
}


def find_fifth_candle_pattern(frame, option_type, count=5, after_time=None):
    """Return the latest mirrored five-candle pattern; opposite colours are ignored."""
    if frame.empty or count < 2:
        return None
    if option_type == "CE":
        same_colour = frame[frame["Close"] > frame["Open"]]
    else:
        same_colour = frame[frame["Close"] < frame["Open"]]
    if after_time is not None:
        same_colour = same_colour[same_colour.index > pd.Timestamp(after_time)]
    if len(same_colour) < count:
        return None

    latest = None
    for start in range(0, len(same_colour) - count + 1):
        window = same_colour.iloc[start:start + count]
        closes = window["Close"].astype(float).tolist()
        if option_type == "CE":
            compressed = all(closes[position] <= closes[position - 1] for position in range(1, count - 1))
            triggered = closes[-1] > closes[-2]
        else:
            compressed = all(closes[position] >= closes[position - 1] for position in range(1, count - 1))
            triggered = closes[-1] < closes[-2]
        if compressed and triggered:
            latest = window
    return latest


class BankNiftyFifthCandleStrategy:
    @staticmethod
    def _validate(config, now):
        trade_date = pd.Timestamp(effective_trade_date(config, now)).date()
        if pd.Timestamp(now).date() != trade_date:
            raise ValueError(f"Strategy is configured for {trade_date}; update trade_date before running")
        settings = config["settings"]
        if int(settings["same_colour_candle_count"]) != 5:
            raise ValueError("This strategy requires exactly five same-colour candles")
        if not settings.get("ignore_opposite_colour_candles", False):
            raise ValueError("Current rule requires opposite-colour candles to be ignored")
        return trade_date.strftime("%Y-%m-%d")

    @staticmethod
    def _trade_levels(setup, option_type, settings):
        buffer = float(settings["entry_buffer_points"])
        high = float(setup["High"])
        low = float(setup["Low"])
        if option_type == "CE":
            entry, stop = high + buffer, low - buffer
            risk = entry - stop
            target_1 = entry + risk * float(settings["target_1_rr"])
            target_2 = entry + risk * float(settings["target_2_rr"])
        else:
            entry, stop = low - buffer, high + buffer
            risk = stop - entry
            target_1 = entry - risk * float(settings["target_1_rr"])
            target_2 = entry - risk * float(settings["target_2_rr"])
        return tuple(round(value, 2) for value in (entry, stop, target_1, target_2, risk))

    @staticmethod
    def _update_lifecycle(state, frame, current_spot, settings):
        option_type = state["option_type"]
        entry = float(state["entry"])
        stop = float(state["stop_loss"])
        target_1 = float(state["target_1"])
        target_2 = float(state["target_2"])
        setup_time = pd.Timestamp(state["setup_candle_time"])
        after = frame[frame.index > setup_time]
        status = state["status"]
        entered = status in {"ACTIVE", "TARGET 1 HIT", "TARGET 2 HIT", "SL HIT"}
        for _, candle in after.iterrows():
            high, low = float(candle["High"]), float(candle["Low"])
            if not entered:
                invalid = low <= stop if option_type == "CE" else high >= stop
                triggered = high >= entry if option_type == "CE" else low <= entry
                if invalid:
                    status = "INVALIDATED BEFORE ENTRY"
                    break
                if triggered:
                    entered, status = True, "ACTIVE"
            if not entered:
                continue
            stop_hit = low <= stop if option_type == "CE" else high >= stop
            target_2_hit = high >= target_2 if option_type == "CE" else low <= target_2
            target_1_hit = high >= target_1 if option_type == "CE" else low <= target_1
            if stop_hit:
                status = "SL HIT"
                break
            if target_2_hit:
                status = "TARGET 2 HIT"
                break
            if target_1_hit:
                status = "TARGET 1 HIT"
        if not entered and status == "WAITING FOR ENTRY":
            current_triggered = float(current_spot) >= entry if option_type == "CE" else float(current_spot) <= entry
            if current_triggered:
                status = "ACTIVE"
            elif len(after) >= int(settings["max_wait_candles"]):
                status = "EXPIRED"
        state["status"] = status
        state["action"] = "BUY" if status in ACTIVE_STATUSES else "CLOSED"
        return state

    @staticmethod
    def _result(config, state, current_spot, option_ltp, now):
        entry = float(state["entry"])
        distance = (
            ((entry - float(current_spot)) / float(current_spot)) * 100
            if state["option_type"] == "CE"
            else ((float(current_spot) - entry) / float(current_spot)) * 100
        )
        stage = (
            "TRIGGERED" if state["status"] in ACTIVE_STATUSES
            else "CLOSED" if state["status"] in CLOSED_STATUSES
            else "WATCH_BREAKOUT"
        )
        return StrategyResult(
            strategy_id=config["strategy_id"], strategy_name=config["strategy_name"],
            underlying=config["underlying"], option_type=state["option_type"],
            option_symbol=state["contract"]["tradingsymbol"], status=state["status"],
            signal_stage=stage,
            level_basis="BANKNIFTY INDEX", action=state["action"],
            signal_time=state["signal_time"],
            last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
            current_premium=round(float(option_ltp), 2),
            zone=state["fourth_close"], distance_pct=round(distance, 2),
            breakout_capacity="PATTERN CONFIRMED", seller_view="FIFTH CANDLE TRIGGER",
            oi_regime="NOT USED BY THIS STRATEGY",
            entry=state["entry"], stop_loss=state["stop_loss"],
            target_1=state["target_1"], target_2=state["target_2"],
            risk_reward="1:1 / 1:2", target_rule="BANKNIFTY index risk: T1 at 1R and T2 at 2R",
            levels_provisional=False, reason=state["reason"],
        )

    def run(self, config, provider, state_store, now):
        try:
            trade_date = self._validate(config, now)
        except (ValueError, TypeError) as error:
            failure = StrategyResult(
                strategy_id=config["strategy_id"], strategy_name=config["strategy_name"],
                underlying=config["underlying"], option_type="-", option_symbol="-",
                status="DATA / CONFIG FAILURE", level_basis="BANKNIFTY INDEX",
                last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                reason=str(error),
            )
            return [failure], [str(error)]

        settings = config["settings"]
        payload, runtime = state_store.load_runtime(config["strategy_id"], trade_date)
        runtime.setdefault("sides", {})
        try:
            raw_candles = provider.index_candles(
                config["spot_quote"], settings["timeframe"], settings["lookback_days"], now=now
            )
            frame = completed_session_candles(raw_candles, now, timeframe_minutes=5)
            current_spot = provider.spot_price(config["spot_quote"])
        except Exception as error:
            failure = StrategyResult(
                strategy_id=config["strategy_id"], strategy_name=config["strategy_name"],
                underlying=config["underlying"], option_type="-", option_symbol="-",
                status="DATA / CONFIG FAILURE", level_basis="BANKNIFTY INDEX",
                last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                reason=f"BANKNIFTY index data unavailable: {error}",
            )
            return [failure], [failure.reason]

        results, errors = [], []
        processed_value = runtime.get("last_processed_candle_time")
        if processed_value:
            process_after = pd.Timestamp(processed_value)
        elif len(frame) >= 4:
            process_after = frame.index[-4]
        else:
            process_after = pd.Timestamp.min
        for option_type in ("CE", "PE"):
            state = runtime["sides"].get(option_type, {})
            if state.get("status") in ACTIVE_STATUSES | CLOSED_STATUSES:
                state = self._update_lifecycle(state, frame, current_spot, settings)
                try:
                    quote = provider.option_quotes([state["contract"]])[0]
                    option_ltp = quote["ltp"]
                except Exception:
                    option_ltp = state.get("last_option_ltp", 0)
                state["last_option_ltp"] = option_ltp
                runtime["sides"][option_type] = state
                results.append(self._result(config, state, current_spot, option_ltp, now))
                continue

            pattern = find_fifth_candle_pattern(
                frame, option_type, int(settings["same_colour_candle_count"])
            )
            if pattern is None:
                continue
            setup_time = pattern.index[-1]
            if setup_time <= process_after:
                continue
            setup = pattern.iloc[-1]
            setup_range = float(setup["High"]) - float(setup["Low"])
            if setup_range > float(settings["max_setup_range_points"]):
                contract = {"tradingsymbol": "-"}
                entry, stop, target_1, target_2, risk = self._trade_levels(setup, option_type, settings)
                state = {
                    "option_type": option_type, "contract": contract,
                    "status": "SETUP RANGE TOO WIDE", "action": "CLOSED",
                    "signal_time": candle_time(setup_time + pd.Timedelta(minutes=5)),
                    "setup_candle_time": candle_time(setup_time),
                    "fourth_close": round(float(pattern.iloc[-2]["Close"]), 2),
                    "entry": entry, "stop_loss": stop, "target_1": target_1,
                    "target_2": target_2,
                    "reason": f"Fifth candle range {setup_range:.1f} exceeds the configured maximum",
                    "last_option_ltp": 0,
                }
                runtime["sides"][option_type] = state
                results.append(self._result(config, state, current_spot, 0, now))
                continue
            try:
                contract = provider.nearest_atm_contract(
                    config["underlying"], float(setup["Close"]), option_type,
                    as_of_date=trade_date,
                )
                option_ltp = provider.option_quotes([contract])[0]["ltp"]
            except Exception as error:
                errors.append(f"{option_type} contract selection failed: {error}")
                continue

            entry, stop, target_1, target_2, risk = self._trade_levels(setup, option_type, settings)
            direction = "bullish" if option_type == "CE" else "bearish"
            comparison = "above" if option_type == "CE" else "below"
            state = {
                "option_type": option_type, "contract": contract,
                "status": "WAITING FOR ENTRY", "action": "BUY",
                "signal_time": candle_time(setup_time + pd.Timedelta(minutes=5)),
                "setup_candle_time": candle_time(setup_time),
                "fourth_close": round(float(pattern.iloc[-2]["Close"]), 2),
                "entry": entry, "stop_loss": stop, "target_1": target_1,
                "target_2": target_2, "last_option_ltp": option_ltp,
                "reason": (
                    f"Fifth {direction} 5-minute BANKNIFTY candle closed {comparison} "
                    f"the fourth same-colour candle close; entry and SL use the fifth candle high/low"
                ),
            }
            state = self._update_lifecycle(state, frame, current_spot, settings)
            runtime["sides"][option_type] = state
            results.append(self._result(config, state, current_spot, option_ltp, now))

        if not frame.empty:
            runtime["last_processed_candle_time"] = candle_time(frame.index[-1])
        state_store.save_runtime(payload)
        return results, errors
