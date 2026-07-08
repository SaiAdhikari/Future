"""BANKNIFTY first-candle containment and third-candle breakout strategy."""

from datetime import datetime

import pandas as pd

from strategy_engine.candle_utils import candle_time, completed_session_candles
from strategy_engine.config_utils import effective_trade_date
from strategy_engine.models import StrategyResult
from strategy_engine.oi_tracker import update_oi_context


ACTIVE_STATUSES = {"ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {"TARGET 2 HIT", "SL HIT", "EXPIRED", "AMBIGUOUS BREAKOUT"}


def opening_three_candle_setup(frame):
    """Return the 09:15, 09:45 and 10:15 candles when candles 2/3 stay inside candle 1."""
    if frame.empty:
        return None
    session = frame[frame.index.strftime("%H:%M").isin(("09:15", "09:45", "10:15"))]
    if len(session) < 3:
        return None
    session = session.iloc[:3]
    if session.index.strftime("%H:%M").tolist() != ["09:15", "09:45", "10:15"]:
        return None
    first, second, third = session.iloc[0], session.iloc[1], session.iloc[2]
    contained = (
        float(second["High"]) <= float(first["High"])
        and float(second["Low"]) >= float(first["Low"])
        and float(third["High"]) <= float(first["High"])
        and float(third["Low"]) >= float(first["Low"])
    )
    return session if contained else None


def first_range_break(trigger_frame, range_high, range_low, after_time):
    candidates = trigger_frame[trigger_frame.index >= pd.Timestamp(after_time)]
    for timestamp, candle in candidates.iterrows():
        breaks_high = float(candle["High"]) >= float(range_high)
        breaks_low = float(candle["Low"]) <= float(range_low)
        if breaks_high and breaks_low:
            return "AMBIGUOUS", timestamp, candle
        if breaks_high:
            return "CE", timestamp, candle
        if breaks_low:
            return "PE", timestamp, candle
    return None, None, None


class BankNifty30MinuteBreakout:
    @staticmethod
    def _validate(config, now):
        trade_date = pd.Timestamp(effective_trade_date(config, now)).date()
        if pd.Timestamp(now).date() != trade_date:
            raise ValueError(f"Strategy is configured for {trade_date}; update trade_date before running")
        return trade_date.strftime("%Y-%m-%d")

    @staticmethod
    def _levels(third, option_type, settings, oi_context):
        buffer = float(settings["entry_buffer_points"])
        high, low = float(third["High"]), float(third["Low"])
        if option_type == "CE":
            entry, stop = high + buffer, low - buffer
            risk = entry - stop
            target_1 = entry + risk * float(settings["target_1_rr"])
            target_2_math = entry + risk * float(settings["target_2_rr"])
            aligned = oi_context["regime"] == "TRENDING BULLISH"
        else:
            entry, stop = low - buffer, high + buffer
            risk = stop - entry
            target_1 = entry - risk * float(settings["target_1_rr"])
            target_2_math = entry - risk * float(settings["target_2_rr"])
            aligned = oi_context["regime"] == "TRENDING BEARISH"
        if aligned:
            target_2 = target_2_math
            risk_reward = "1:1 / 1:2"
            target_rule = f"1:2 target allowed because {oi_context['regime']} OI momentum aligns with the breakout"
        else:
            target_2 = None
            risk_reward = "1:1"
            target_rule = f"Target capped at 1:1 because OI momentum is {oi_context['regime']}"
        return {
            "entry": round(entry, 2), "stop_loss": round(stop, 2),
            "target_1": round(target_1, 2),
            "target_2": round(target_2, 2) if target_2 is not None else None,
            "risk_reward": risk_reward, "target_rule": target_rule,
        }

    @staticmethod
    def _update_lifecycle(state, trigger_frame):
        option_type = state["option_type"]
        stop = float(state["stop_loss"])
        target_1 = float(state["target_1"])
        target_2 = state.get("target_2")
        target_2 = float(target_2) if target_2 not in (None, "") else None
        signal_candle = pd.Timestamp(state["signal_candle_time"])
        status = state["status"]
        for _, candle in trigger_frame[trigger_frame.index > signal_candle].iterrows():
            high, low = float(candle["High"]), float(candle["Low"])
            stop_hit = low <= stop if option_type == "CE" else high >= stop
            target_2_hit = target_2 is not None and (high >= target_2 if option_type == "CE" else low <= target_2)
            target_1_hit = high >= target_1 if option_type == "CE" else low <= target_1
            if stop_hit:
                status = "SL HIT"
                break
            if target_2_hit:
                status = "TARGET 2 HIT"
                break
            if target_1_hit:
                status = "TARGET 1 HIT"
        state["status"] = status
        state["action"] = "BUY" if status in ACTIVE_STATUSES else "CLOSED"
        return state

    @staticmethod
    def _result(config, state, option_ltp, now):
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
            zone=state["mother_range_level"], breakout_capacity="RANGE BREAK CONFIRMED",
            seller_view="UPPER RANGE BROKEN" if state["option_type"] == "CE" else "LOWER RANGE BROKEN",
            oi_regime=state["oi_regime"], structural_pcr=state.get("structural_pcr"),
            cumulative_flow_ratio=state.get("cumulative_flow_ratio"),
            recent_flow_ratio=state.get("recent_flow_ratio"),
            entry=state["entry"], stop_loss=state["stop_loss"],
            target_1=state["target_1"], target_2=state.get("target_2"),
            risk_reward=state["risk_reward"], target_rule=state["target_rule"],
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
        try:
            current_spot = provider.spot_price(config["spot_quote"])
            oi_context = update_oi_context(
                config, provider, state_store, runtime, current_spot, now
            )
            range_raw = provider.index_candles(
                config["spot_quote"], settings["range_timeframe"],
                settings["lookback_days"], now=now,
            )
            trigger_raw = provider.index_candles(
                config["spot_quote"], settings["trigger_timeframe"],
                settings["lookback_days"], now=now,
            )
            range_frame = completed_session_candles(range_raw, now, timeframe_minutes=30)
            trigger_frame = completed_session_candles(trigger_raw, now, timeframe_minutes=5)
        except Exception as error:
            failure = StrategyResult(
                strategy_id=config["strategy_id"], strategy_name=config["strategy_name"],
                underlying=config["underlying"], option_type="-", option_symbol="-",
                status="DATA / CONFIG FAILURE", level_basis="BANKNIFTY INDEX",
                last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
                reason=f"BANKNIFTY strategy data unavailable: {error}",
            )
            return [failure], [failure.reason]

        state = runtime.get("trade", {})
        if state.get("status") in ACTIVE_STATUSES | CLOSED_STATUSES:
            state = self._update_lifecycle(state, trigger_frame)
            try:
                option_ltp = provider.option_quotes([state["contract"]])[0]["ltp"]
            except Exception:
                option_ltp = state.get("last_option_ltp", 0)
            state["last_option_ltp"] = option_ltp
            runtime["trade"] = state
            state_store.save_runtime(payload)
            return [self._result(config, state, option_ltp, now)], []

        setup = opening_three_candle_setup(range_frame)
        if setup is None:
            runtime["range_status"] = "NO VALID THREE-CANDLE CONTAINMENT"
            state_store.save_runtime(payload)
            return [], []
        third = setup.iloc[-1]
        third_range = float(third["High"]) - float(third["Low"])
        if third_range > float(settings["max_third_candle_range_points"]):
            runtime["range_status"] = "THIRD CANDLE RANGE TOO WIDE"
            state_store.save_runtime(payload)
            return [], []

        third_close_time = setup.index[-1] + pd.Timedelta(minutes=30)
        option_type, break_time, break_candle = first_range_break(
            trigger_frame, float(third["High"]), float(third["Low"]), third_close_time
        )
        if option_type is None:
            runtime["range_status"] = "VALID — WAITING FOR THIRD-CANDLE RANGE BREAK"
            runtime["third_high"] = round(float(third["High"]), 2)
            runtime["third_low"] = round(float(third["Low"]), 2)
            state_store.save_runtime(payload)
            return [], []
        if option_type == "AMBIGUOUS":
            runtime["range_status"] = "AMBIGUOUS BREAKOUT — BOTH SIDES TOUCHED"
            state_store.save_runtime(payload)
            return [], []
        if pd.Timestamp(break_time).time() > datetime.strptime(
            settings["expire_new_entries_at"], "%H:%M"
        ).time():
            runtime["range_status"] = "BREAKOUT AFTER ENTRY CUT-OFF"
            state_store.save_runtime(payload)
            return [], []

        levels = self._levels(third, option_type, settings, oi_context)
        try:
            contract = provider.nearest_atm_contract(
                config["underlying"], float(break_candle["Close"]), option_type,
                as_of_date=trade_date,
            )
            option_ltp = provider.option_quotes([contract])[0]["ltp"]
        except Exception as error:
            return [], [f"{option_type} contract selection failed: {error}"]

        direction = "upper" if option_type == "CE" else "lower"
        state = {
            "option_type": option_type, "contract": contract, "status": "ACTIVE",
            "action": "BUY", "signal_time": candle_time(break_time + pd.Timedelta(minutes=5)),
            "signal_candle_time": candle_time(break_time),
            "mother_range_level": round(
                float(setup.iloc[0]["High"] if option_type == "CE" else setup.iloc[0]["Low"]), 2
            ),
            **levels, "oi_regime": oi_context["regime"],
            "structural_pcr": oi_context.get("structural_pcr"),
            "cumulative_flow_ratio": oi_context.get("cumulative_flow_ratio"),
            "recent_flow_ratio": oi_context.get("recent_flow_ratio"),
            "last_option_ltp": option_ltp,
            "reason": (
                f"The 09:45 and 10:15 candles stayed inside the first 30-minute range; "
                f"BANKNIFTY broke the third candle's {direction} side; {levels['target_rule']}"
            ),
        }
        state = self._update_lifecycle(state, trigger_frame)
        runtime["trade"] = state
        runtime["range_status"] = "TRIGGERED"
        state_store.save_runtime(payload)
        return [self._result(config, state, option_ltp, now)], []
