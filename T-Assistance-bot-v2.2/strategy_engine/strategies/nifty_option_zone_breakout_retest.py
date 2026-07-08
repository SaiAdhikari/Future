"""NIFTY CE/PE premium-zone breakout and retest strategy."""

import pandas as pd

from strategy_engine.candle_utils import candle_time, completed_session_candles
from strategy_engine.models import StrategyResult
from strategy_engine.zone_utils import (
    allowed_breakout_zones,
    breakout_capacity,
    find_latest_breakout,
    is_failed_retest,
    is_valid_support_bounce,
    is_valid_retest,
    nearest_resistance,
    preferred_sideways_support,
    provisional_plan,
    seller_view,
    sideways_support_plan,
    trade_plan,
)


ACTIVE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {"TARGET 2 HIT", "SL HIT", "FAILED BREAKOUT", "EXPIRED"}


class NiftyOptionZoneBreakoutRetest:
    def _base_result(self, config, side, current, oi_context, now):
        return StrategyResult(
            strategy_id=config["strategy_id"],
            strategy_name=config["strategy_name"],
            underlying=config["underlying"],
            option_type=side["option_type"],
            option_symbol=side["tradingsymbol"],
            status="WAITING FOR BREAKOUT",
            current_premium=round(float(current), 2),
            last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
            oi_regime=oi_context.get("regime", "DATA UNAVAILABLE"),
            structural_pcr=oi_context.get("structural_pcr"),
            cumulative_flow_ratio=oi_context.get("cumulative_flow_ratio"),
            recent_flow_ratio=oi_context.get("recent_flow_ratio"),
        )

    @staticmethod
    def _stored_result(result, state):
        for field in (
            "status", "action", "signal_stage", "signal_time", "zone", "entry", "stop_loss",
            "target_1", "target_2", "risk_reward", "target_rule", "reason",
        ):
            if field in state:
                setattr(result, field, state[field])
        return result

    @staticmethod
    def _check_locked_trade(state, frame, current):
        status = state["status"]
        entry = float(state["entry"])
        stop = float(state["stop_loss"])
        target_1 = float(state["target_1"])
        target_2 = state.get("target_2")
        target_2 = float(target_2) if target_2 not in (None, "") else None
        signal_candle = pd.Timestamp(state["signal_candle_time"])
        candles = frame[frame.index > signal_candle]
        entered = status in {"ACTIVE", "TARGET 1 HIT", "TARGET 2 HIT", "SL HIT"}
        for _, candle in candles.iterrows():
            if not entered and float(candle["High"]) >= entry:
                entered = True
                status = "ACTIVE"
            if not entered:
                continue
            # Conservative ordering when a single completed candle touches both levels.
            if float(candle["Low"]) <= stop:
                status = "SL HIT"
                break
            if target_2 is not None and float(candle["High"]) >= target_2:
                status = "TARGET 2 HIT"
                break
            if float(candle["High"]) >= target_1:
                status = "TARGET 1 HIT"
        if not entered and float(current) >= entry:
            status = "ACTIVE"
        state["status"] = status
        state["action"] = "BUY" if status in ACTIVE_STATUSES else "CLOSED"
        return state

    def evaluate_side(self, config, side, contract, candles, current, oi_context, state, now):
        settings = config["settings"]
        frame = completed_session_candles(candles, now, timeframe_minutes=5)
        result = self._base_result(config, side, current, oi_context, now)
        result.reason = oi_context.get("reason", "OI data unavailable")

        if frame.empty:
            result.status = "DATA UNAVAILABLE"
            result.reason = "Completed option-premium candles are unavailable"
            return result, state

        if state.get("status") in ACTIVE_STATUSES:
            state = self._check_locked_trade(state, frame, current)
            result = self._stored_result(result, state)
            result.current_premium = round(float(current), 2)
            if result.status in ACTIVE_STATUSES and oi_context.get("regime") not in {
                state.get("entry_oi_regime"), "DEVELOPING", "TRANSITIONAL",
            }:
                result.reason = f"{state['reason']}; current OI regime changed to {oi_context.get('regime')}"
            return result, state

        if state.get("status") in CLOSED_STATUSES and not settings.get("allow_reentry_after_close", False):
            result = self._stored_result(result, state)
            result.current_premium = round(float(current), 2)
            return result, state

        oi_regime = oi_context.get("regime", "DATA UNAVAILABLE")
        zones = allowed_breakout_zones(side["option_type"], side["premium_resistance_zones"], oi_regime)
        current_close = float(frame.iloc[-1]["Close"])
        watch_zone = nearest_resistance(current_close, side["premium_resistance_zones"])
        capacity_score, capacity, capacity_reason = breakout_capacity(
            frame, watch_zone, oi_regime, side["option_type"], settings
        )
        result.zone = watch_zone
        result.distance_pct = round(((watch_zone - current_close) / current_close) * 100, 2) if watch_zone and current_close else None
        result.breakout_capacity = capacity
        result.seller_view = seller_view(capacity_score)

        if (
            oi_regime == "SIDEWAYS"
            and settings.get("sideways_prefer_second_buyer_zone", False)
            and side.get("premium_support_zones")
        ):
            support_zone = preferred_sideways_support(side["premium_support_zones"])
            result.zone = support_zone
            result.distance_pct = (
                round(((current_close - float(support_zone)) / current_close) * 100, 2)
                if support_zone and current_close else None
            )
            result.breakout_capacity = "SIDEWAYS SUPPORT"
            result.seller_view = "WAIT FOR SECOND BUYER ZONE"
            search_window = frame.tail(int(settings["max_candles_after_breakout"]) + 2)
            bounce_time = None
            bounce_candle = None
            for timestamp, candle in search_window.iterrows():
                if is_valid_support_bounce(
                    candle, support_zone, settings["retest_tolerance_pct"],
                    settings["zone_close_buffer_pct"],
                ):
                    bounce_time, bounce_candle = timestamp, candle
            if bounce_candle is None:
                result.status = "WAITING FOR SUPPORT"
                result.action = "WATCH"
                plan_entry = max(current_close, float(support_zone))
                plan = sideways_support_plan(plan_entry, support_zone, settings)
                result.entry, result.stop_loss = plan["entry"], plan["stop_loss"]
                result.target_1, result.target_2 = plan["target_1"], plan["target_2"]
                result.risk_reward, result.target_rule = plan["risk_reward"], plan["target_rule"]
                result.levels_provisional = True
                result.reason = (
                    f"Sideways OI: wait near the deeper buyer support zone {support_zone:g}; "
                    f"avoid chasing the first buyer zone. {capacity_reason}; {oi_context.get('reason', '-')}"
                )
                return result, state

            plan = sideways_support_plan(float(bounce_candle["Close"]), support_zone, settings)
            signal_time = candle_time(bounce_time + pd.Timedelta(minutes=5))
            state = {
                "status": "ACTIVE" if float(current) >= plan["entry"] else "WAITING FOR ENTRY",
                "action": "BUY", "signal_stage": "SUPPORT_BUY",
                "zone": support_zone,
                "signal_time": signal_time,
                "signal_candle_time": candle_time(bounce_time),
                "entry": plan["entry"], "stop_loss": plan["stop_loss"],
                "target_1": plan["target_1"], "target_2": plan["target_2"],
                "risk_reward": plan["risk_reward"], "target_rule": plan["target_rule"],
                "entry_oi_regime": oi_regime,
                "reason": (
                    f"{side['option_type']} premium bounced from deeper buyer support "
                    f"{support_zone:g}; {plan['target_rule']}"
                ),
            }
            state = self._check_locked_trade(state, frame, current)
            result = self._stored_result(result, state)
            result.breakout_capacity = "SIDEWAYS SUPPORT"
            result.seller_view = "SECOND BUYER ZONE TRIGGER"
            return result, state

        breakout_candle_time = None
        breakout_zone = None
        if state.get("status") == "WAITING FOR RETEST":
            breakout_candle_time = pd.Timestamp(state["breakout_candle_time"])
            breakout_zone = float(state["zone"])
        elif zones:
            search_window = frame.tail(int(settings["max_candles_after_breakout"]) + 2)
            breakout_candle_time, breakout_zone = find_latest_breakout(
                search_window, zones, float(settings["zone_close_buffer_pct"])
            )

        if breakout_candle_time is None:
            result.status = "PRE-BREAKOUT WATCH" if result.distance_pct is not None and 0 <= result.distance_pct <= float(settings["pre_breakout_watch_distance_pct"]) else "WAITING FOR BREAKOUT"
            result.reason = f"{capacity_reason}; {oi_context.get('reason', '-')}"
            if watch_zone and result.status == "PRE-BREAKOUT WATCH":
                direction_aligned = (
                    side["option_type"] == "CE" and oi_regime == "TRENDING BULLISH"
                ) or (
                    side["option_type"] == "PE" and oi_regime == "TRENDING BEARISH"
                )
                plan_regime = oi_regime if direction_aligned else "SIDEWAYS"
                plan = provisional_plan(
                    current_close, watch_zone, side["premium_support_zones"],
                    plan_regime, side["premium_resistance_zones"], settings,
                )
                result.entry, result.stop_loss = plan["entry"], plan["stop_loss"]
                result.target_1, result.target_2 = plan["target_1"], plan["target_2"]
                result.risk_reward, result.target_rule = plan["risk_reward"], plan["target_rule"]
                result.levels_provisional = True
            return result, state

        state = {
            "status": "WAITING FOR RETEST", "action": "WAIT",
            "zone": breakout_zone,
            "breakout_candle_time": candle_time(breakout_candle_time),
            "breakout_time": candle_time(breakout_candle_time + pd.Timedelta(minutes=5)),
            "reason": f"Premium closed above {breakout_zone:g}; waiting for a successful retest",
        }
        after = frame[frame.index > breakout_candle_time].head(int(settings["max_candles_after_breakout"]))
        retest_time = None
        retest_candle = None
        for timestamp, candle in after.iterrows():
            if is_valid_retest(
                candle, breakout_zone, settings["retest_tolerance_pct"],
                settings["zone_close_buffer_pct"],
            ):
                retest_time, retest_candle = timestamp, candle
                break
            if is_failed_retest(candle, breakout_zone, settings["zone_close_buffer_pct"]):
                state.update({
                    "status": "FAILED BREAKOUT", "action": "CLOSED",
                    "reason": f"Retest failed: premium closed back below flipped zone {breakout_zone:g}",
                })
                result = self._stored_result(result, state)
                return result, state

        if retest_candle is None:
            if len(after) >= int(settings["max_candles_after_breakout"]):
                state.update({
                    "status": "EXPIRED", "action": "CLOSED",
                    "reason": f"No valid retest within {settings['max_candles_after_breakout']} completed candles",
                })
            result = self._stored_result(result, state)
            return result, state

        tick = float(settings["premium_tick_size"])
        entry = float(retest_candle["High"]) + tick
        stop = min(
            breakout_zone * (1 - float(settings["zone_close_buffer_pct"]) / 100),
            float(retest_candle["Low"]) - tick,
        )
        risk_pct = ((entry - stop) / entry) * 100 if entry else 100
        if risk_pct > float(settings["max_option_risk_pct"]):
            state.update({
                "status": "EXPIRED", "action": "CLOSED",
                "reason": f"Retest risk {risk_pct:.1f}% exceeds configured maximum",
            })
            result = self._stored_result(result, state)
            return result, state

        plan = trade_plan(
            entry, stop, oi_regime, side["premium_resistance_zones"], tick=tick
        )
        signal_time = candle_time(retest_time + pd.Timedelta(minutes=5))
        state.update({
            "status": "ACTIVE" if float(current) >= plan["entry"] else "WAITING FOR ENTRY",
            "action": "BUY", "signal_time": signal_time,
            "signal_candle_time": candle_time(retest_time),
            "entry": plan["entry"], "stop_loss": plan["stop_loss"],
            "target_1": plan["target_1"], "target_2": plan["target_2"],
            "risk_reward": plan["risk_reward"], "target_rule": plan["target_rule"],
            "entry_oi_regime": oi_regime,
            "reason": (
                f"{side['option_type']} premium broke {breakout_zone:g} and held the retest; "
                f"{plan['target_rule']}"
            ),
        })
        state = self._check_locked_trade(state, frame, current)
        result = self._stored_result(result, state)
        result.breakout_capacity = capacity
        result.seller_view = seller_view(capacity_score)
        return result, state
