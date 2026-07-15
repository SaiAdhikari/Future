"""NIFTY option-premium EMA8 trend scalper.

OI selects CE or PE. Every entry/exit calculation is then performed on the
selected option contract's own completed 15-minute premium candles.
"""

import pandas as pd

from strategy_engine.candle_utils import candle_time, completed_candles
from strategy_engine.config_utils import effective_trade_date
from strategy_engine.models import StrategyResult
from strategy_engine.oi_tracker import update_oi_context


ACTIVE_STATUSES = {"ACTIVE", "TARGET 1 HIT"}
CLOSED_STATUSES = {"TARGET 2 HIT", "SL HIT", "INVALIDATED", "LATE / MISSED"}
NIFTY_ONLY_ERROR = (
    "NIFTY Option 8 EMA Trend Scalper is dedicated to NIFTY options only; "
    "do not use it for stocks, BANKNIFTY, or any other underlying."
)


def ema8_frame(candles, now, timeframe_minutes=15, period=8):
    """Normalize completed premium candles and attach the configurable EMA."""
    frame = completed_candles(candles, now, timeframe_minutes).copy()
    if frame.empty:
        return frame
    frame["EMA8"] = frame["Close"].ewm(span=int(period), adjust=False).mean()
    return frame


def find_ema8_setup(frame, trade_date, require_next_hold=True):
    """Return the latest completed confirmation/hold pair and a pending candle."""
    if frame.empty or "EMA8" not in frame.columns:
        return None, None
    trade_date = pd.Timestamp(trade_date).date()
    session_positions = [
        position for position, timestamp in enumerate(frame.index)
        if pd.Timestamp(timestamp).date() == trade_date
    ]
    latest_valid = None
    latest_pending = None
    for position in session_positions:
        candle = frame.iloc[position]
        green_above = (
            float(candle["Close"]) > float(candle["Open"])
            and float(candle["Close"]) > float(candle["EMA8"])
        )
        if not green_above:
            continue
        confirmation = (frame.index[position], candle)
        if not require_next_hold:
            latest_valid = (confirmation, confirmation)
            continue
        next_position = position + 1
        if next_position >= len(frame) or frame.index[next_position].date() != trade_date:
            latest_pending = confirmation
            continue
        hold = frame.iloc[next_position]
        if float(hold["Close"]) >= float(hold["EMA8"]):
            latest_valid = (confirmation, (frame.index[next_position], hold))
    return latest_valid, latest_pending


def opposite_side(option_type):
    return "PE" if option_type == "CE" else "CE"


class EMA8TrendScalper:
    @staticmethod
    def _validate_nifty_only(config):
        underlying = str(config.get("underlying", "")).upper().replace(" ", "")
        if underlying != "NIFTY":
            raise ValueError(NIFTY_ONLY_ERROR)
        settings = config.get("settings", {})
        if str(settings.get("timeframe", "")).lower() != "15minute":
            raise ValueError("NIFTY EMA8 scalper must use 15minute option premium candles.")
        if int(settings.get("timeframe_minutes", 0)) != 15:
            raise ValueError("NIFTY EMA8 scalper timeframe_minutes must be 15.")
        for key, expected_type in (("ce", "CE"), ("pe", "PE")):
            side = config.get(key, {})
            if not side.get("enabled", False):
                continue
            symbol = str(side.get("tradingsymbol", "")).upper()
            option_type = str(side.get("option_type", "")).upper()
            if option_type != expected_type:
                raise ValueError(f"NIFTY EMA8 {key.upper()} side must be option_type {expected_type}.")
            if not symbol.startswith("NIFTY") or symbol.startswith("BANKNIFTY"):
                raise ValueError(NIFTY_ONLY_ERROR)

    @staticmethod
    def _validate(config, now):
        required = ("strategy_id", "strategy_name", "underlying", "trade_date", "expiry_date")
        missing = [field for field in required if not config.get(field)]
        if missing:
            raise ValueError(f"Missing strategy configuration: {', '.join(missing)}")
        EMA8TrendScalper._validate_nifty_only(config)
        trade_date = effective_trade_date(config, now)
        if pd.Timestamp(now).date() != pd.Timestamp(trade_date).date():
            raise ValueError(
                f"Strategy is configured for {trade_date}; update trade_date before running"
            )
        if pd.Timestamp(config["expiry_date"]).date() < pd.Timestamp(trade_date).date():
            raise ValueError("Strategy expiry is before its configured trade date")
        settings = config["settings"]
        if float(settings["fixed_sl_points"]) <= 0:
            raise ValueError("fixed_sl_points must be greater than zero")
        return trade_date

    @staticmethod
    def _oi_fields(oi_context):
        return {
            "oi_regime": oi_context.get("regime", "DATA UNAVAILABLE"),
            "oi_ce": oi_context.get("oi_ce"),
            "oi_pe": oi_context.get("oi_pe"),
            "oi_ratio": oi_context.get("structural_pcr"),
            "oi_view": oi_context.get("reason", "OI view unavailable"),
            "structural_pcr": oi_context.get("structural_pcr"),
            "cumulative_flow_ratio": oi_context.get("cumulative_flow_ratio"),
            "recent_flow_ratio": oi_context.get("recent_flow_ratio"),
        }

    @classmethod
    def _result(cls, config, state, oi_context, current_premium, now):
        contract = state.get("contract", {})
        generated_at = pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S")
        return StrategyResult(
            strategy_id=config["strategy_id"], strategy_key=config["strategy_id"],
            strategy_name=config["strategy_name"], priority=int(config.get("priority", 0)),
            generated_at=generated_at, underlying=config["underlying"],
            option_type=state.get("option_type", "-"),
            option_symbol=contract.get("tradingsymbol", state.get("option_symbol", "-")),
            strike=contract.get("strike", state.get("strike")),
            expiry_date=str(contract.get("expiry", config.get("expiry_date", "-"))),
            timeframe=config["settings"]["timeframe"],
            signal_stage=state.get("signal_stage", "NO_SIGNAL"),
            status=state.get("status", "NO SIGNAL"), action=state.get("action", "NO_SIGNAL"),
            signal_time=state.get("signal_time", "-"),
            trigger_candle_time=state.get("trigger_candle_time", "-"),
            last_updated_time=generated_at, current_premium=current_premium,
            zone=state.get("ema_at_signal"), invalidation_level=state.get("invalidation_level"),
            breakout_capacity="EMA8 PREMIUM TREND",
            seller_view="OI DIRECTION GATE",
            strategy_quality=float(state.get("strategy_quality", 0.0)),
            target_achievable=state.get("target_achievable"),
            entry=state.get("entry"), stop_loss=state.get("stop_loss"),
            target_1=state.get("target_1"), target_2=state.get("target_2"),
            risk_reward=state.get("risk_reward", "-"),
            target_rule=state.get("target_rule", "-"),
            levels_provisional=state.get("levels_provisional", False),
            reason=state.get("reason", "-"),
            **cls._oi_fields(oi_context),
        )

    @classmethod
    def _non_signal(cls, config, oi_context, now, status="NO SIGNAL", reason=None):
        state = {
            "status": status,
            "action": "WATCH" if status == "DATA UNAVAILABLE" else "NO_SIGNAL",
            "signal_stage": "DATA_UNAVAILABLE" if status == "DATA UNAVAILABLE" else "NO_SIGNAL",
            "reason": reason or oi_context.get("reason", "No valid EMA8 setup"),
            "levels_provisional": True,
        }
        return cls._result(config, state, oi_context, None, now)

    @staticmethod
    def _quality(frame, confirmation_position, oi_context):
        confirmation = frame.iloc[confirmation_position]
        score = 75.0
        if confirmation_position >= 2 and confirmation["EMA8"] > frame.iloc[confirmation_position - 2]["EMA8"]:
            score += 10.0
        if float(confirmation["Volume"]) > float(frame["Volume"].iloc[max(0, confirmation_position - 8):confirmation_position].median() or 0):
            score += 5.0
        ratio = oi_context.get("structural_pcr")
        if ratio is not None:
            score += 10.0
        return min(100.0, score)

    @staticmethod
    def _infer_option_type_from_oi(regime, oi_context, settings):
        """Pick CE/PE from OI without waiting for fully persistent confirmation."""
        if regime == "TRENDING BULLISH":
            return "CE", "TRENDING OI"
        if regime == "TRENDING BEARISH":
            return "PE", "TRENDING OI"
        if regime == "BULLISH LEAN" and settings.get("allow_lean_oi_signal", True):
            return "CE", "OI LEAN"
        if regime == "BEARISH LEAN" and settings.get("allow_lean_oi_signal", True):
            return "PE", "OI LEAN"
        if regime != "DEVELOPING" or not settings.get("allow_developing_oi_signal", False):
            return None, None

        lower = float(settings.get("oi_sideways_lower", 0.8))
        upper = float(settings.get("oi_sideways_upper", 1.25))
        for field in ("recent_flow_ratio", "cumulative_flow_ratio", "structural_pcr"):
            ratio = oi_context.get(field)
            if ratio is None:
                continue
            ratio = float(ratio)
            if ratio >= upper:
                return "CE", f"EARLY OI from {field.replace('_', ' ')}"
            if ratio <= lower:
                return "PE", f"EARLY OI from {field.replace('_', ' ')}"
        return None, None

    @staticmethod
    def _validate_contract_matches_side(contract, side):
        expected = side.get("strike")
        if expected in (None, "", "-"):
            return
        actual = contract.get("strike")
        if actual in (None, "", "-"):
            return
        if abs(float(actual) - float(expected)) > 0.01:
            raise ValueError(
                f"Configured {side.get('option_type', '-')} strike mismatch: "
                f"{side.get('tradingsymbol')} resolves to strike {actual}, "
                f"but strategy_config.py says {expected}. Fix the symbol or strike."
            )

    @classmethod
    def _rotation_watch(
        cls, config, provider, option_type, oi_context, now, trade_date, reason_prefix
    ):
        """Evaluate the non-active side without opening a second locked trade."""
        settings = config["settings"]
        side = config[option_type.lower()]
        if not side.get("enabled", False):
            return None
        try:
            contract = provider.resolve_contract(
                side["tradingsymbol"], config["expiry_date"], option_type
            )
            cls._validate_contract_matches_side(contract, side)
            premium = float(provider.option_quotes([contract])[0]["ltp"])
            candles = provider.intraday_candles(
                contract, settings["timeframe"], settings["lookback_days"]
            )
            frame = ema8_frame(
                candles, now, int(settings.get("timeframe_minutes", 15)), int(settings["ema_period"])
            )
            if frame.empty or len(frame) < int(settings["ema_period"]):
                return None
        except Exception:
            return None

        setup, pending = find_ema8_setup(
            frame, trade_date, bool(settings.get("require_next_candle_hold", True))
        )
        latest = frame.iloc[-1]
        latest_time = frame.index[-1]
        ema = float(latest["EMA8"])
        close = float(latest["Close"])
        distance = ((close / ema) - 1) * 100 if ema else None
        watch_distance = float(settings.get("rotation_watch_distance_pct", 8.0))
        base = {
            "contract": contract,
            "option_type": option_type,
            "action": "WATCH",
            "ema_at_signal": round(ema, 2),
            "invalidation_level": round(ema, 2),
            "levels_provisional": True,
            "target_achievable": None,
        }

        if setup is not None:
            confirmation, hold = setup
            confirmation_time, _ = confirmation
            hold_time, hold_candle = hold
            entry = round(float(hold_candle["Close"]), 2)
            risk = float(settings["fixed_sl_points"])
            state = {
                **base,
                "status": "REVERSAL WATCH",
                "signal_stage": "EMA8_ROTATION_WATCH",
                "signal_time": candle_time(hold_time + pd.Timedelta(minutes=15)),
                "trigger_candle_time": candle_time(hold_time),
                "entry": entry,
                "stop_loss": round(entry - risk, 2),
                "target_1": round(entry + risk * float(settings["target_rr"]), 2),
                "target_2": round(entry + risk * float(settings.get("target_2_rr", 3.0)), 2),
                "risk_reward": "1:2 / 1:3",
                "target_rule": "Rotation watch only; confirm old-side exit before fresh entry",
                "strategy_quality": 70,
                "reason": (
                    f"{reason_prefix}; opposite {option_type} premium has crossed and held EMA8 "
                    f"after confirmation at {candle_time(confirmation_time)}. Watch for rotation; "
                    "do not let it overwrite the existing locked trade."
                ),
            }
            return cls._result(config, state, oi_context, round(premium, 2), now)

        if pending is not None:
            pending_time, pending_candle = pending
            state = {
                **base,
                "status": "WAITING FOR EMA8 HOLD",
                "signal_stage": "EMA8_ROTATION_WATCH",
                "signal_time": candle_time(pending_time + pd.Timedelta(minutes=15)),
                "trigger_candle_time": candle_time(pending_time),
                "ema_at_signal": round(float(pending_candle["EMA8"]), 2),
                "invalidation_level": round(float(pending_candle["EMA8"]), 2),
                "strategy_quality": 62,
                "reason": (
                    f"{reason_prefix}; opposite {option_type} premium closed above EMA8. "
                    "Wait for next completed candle to hold above EMA8."
                ),
            }
            return cls._result(config, state, oi_context, round(premium, 2), now)

        previous_close = float(frame.iloc[-2]["Close"]) if len(frame) >= 2 else close
        rising_toward_ema = close < ema and close >= previous_close
        near_ema = distance is not None and abs(distance) <= watch_distance
        if rising_toward_ema and near_ema:
            state = {
                **base,
                "status": "WAITING FOR EMA8 CROSS",
                "signal_stage": "EMA8_ROTATION_WATCH",
                "signal_time": candle_time(latest_time + pd.Timedelta(minutes=int(settings.get("timeframe_minutes", 15)))),
                "trigger_candle_time": candle_time(latest_time),
                "strategy_quality": 55,
                "reason": (
                    f"{reason_prefix}; opposite {option_type} premium is rising toward EMA8 "
                    f"({round(close, 2)} vs EMA8 {round(ema, 2)}). Watch for EMA8 cross and sustain."
                ),
            }
            return cls._result(config, state, oi_context, round(premium, 2), now)
        return None

    @staticmethod
    def _update_lifecycle(state, frame, current_premium, settings):
        trigger_time = pd.Timestamp(state["trigger_candle_time"])
        after = frame[frame.index > trigger_time]
        status = state["status"]
        for _, candle in after.iterrows():
            low, high = float(candle["Low"]), float(candle["High"])
            if low <= float(state["stop_loss"]):
                status = "SL HIT"
                break
            if high >= float(state["target_2"]):
                status = "TARGET 2 HIT"
                break
            if high >= float(state["target_1"]):
                status = "TARGET 1 HIT"
            if settings.get("use_trailing_ema_exit", True) and float(candle["Close"]) < float(candle["EMA8"]):
                status = "INVALIDATED"
                break

        # Use the latest premium for fast target/SL visibility between candle closes.
        if status in ACTIVE_STATUSES and current_premium is not None:
            if float(current_premium) <= float(state["stop_loss"]):
                status = "SL HIT"
            elif float(current_premium) >= float(state["target_2"]):
                status = "TARGET 2 HIT"
            elif float(current_premium) >= float(state["target_1"]):
                status = "TARGET 1 HIT"

        state["status"] = status
        if status in ACTIVE_STATUSES:
            state["action"] = "BUY"
        elif status in CLOSED_STATUSES:
            state["action"] = "AVOID"
            state["target_achievable"] = status.startswith("TARGET")
            if status == "INVALIDATED":
                state["signal_stage"] = "INVALIDATED"
                state["reason"] += "; a completed premium candle closed below EMA8"
        return state

    def run(self, config, provider, state_store, now):
        try:
            trade_date = self._validate(config, now)
        except (ValueError, TypeError, KeyError) as error:
            context = {"regime": "DATA UNAVAILABLE", "reason": str(error)}
            return [self._non_signal(config, context, now, "DATA / CONFIG FAILURE", str(error))], [str(error)]

        settings = config["settings"]
        payload, runtime = state_store.load_runtime(config["strategy_id"], trade_date)
        try:
            spot = provider.spot_price(config["spot_quote"])
            oi_context = update_oi_context(config, provider, state_store, runtime, spot, now)
        except Exception as error:
            oi_context = {"regime": "DATA UNAVAILABLE", "reason": f"OI data unavailable: {error}"}

        state = runtime.get("trade") or {}
        regime = oi_context.get("regime", "DATA UNAVAILABLE")
        early_oi_note = None
        rotation_results = []
        if state:
            option_type = state["option_type"]
            contract = state["contract"]
            if settings.get("show_opposite_rotation_watch", True):
                watch = self._rotation_watch(
                    config, provider, opposite_side(option_type), oi_context, now,
                    trade_date, f"Existing {option_type} trade is being tracked"
                )
                if watch is not None:
                    rotation_results.append(watch)
        else:
            option_type, early_oi_note = self._infer_option_type_from_oi(
                regime, oi_context, settings
            )
            if not option_type:
                status = "DATA UNAVAILABLE" if regime == "DATA UNAVAILABLE" else "NO SIGNAL"
                reason = (
                    f"EMA8 strategy disabled because OI regime is {regime}. "
                    "It needs trending, leaning, or clearly developing directional OI."
                )
                state_store.save_runtime(payload)
                return [self._non_signal(config, oi_context, now, status, reason)], []
            side = config[option_type.lower()]
            if not side.get("enabled", False):
                state_store.save_runtime(payload)
                return [self._non_signal(config, oi_context, now, "NO SIGNAL", f"{option_type} is disabled")], []
            try:
                contract = provider.resolve_contract(
                    side["tradingsymbol"], config["expiry_date"], option_type
                )
                self._validate_contract_matches_side(contract, side)
            except Exception as error:
                reason = f"Configured {option_type} contract unavailable: {error}"
                state_store.save_runtime(payload)
                return [self._non_signal(config, oi_context, now, "DATA UNAVAILABLE", reason)], [reason]

        try:
            premium = float(provider.option_quotes([contract])[0]["ltp"])
            candles = provider.intraday_candles(
                contract, settings["timeframe"], settings["lookback_days"]
            )
            frame = ema8_frame(
                candles, now, int(settings.get("timeframe_minutes", 15)), int(settings["ema_period"])
            )
            if frame.empty or len(frame) < int(settings["ema_period"]):
                raise ValueError("Not enough completed option-premium candles for EMA8")
        except Exception as error:
            reason = f"{option_type} premium data unavailable: {error}"
            state_store.save_runtime(payload)
            return [self._non_signal(config, oi_context, now, "DATA UNAVAILABLE", reason)], [reason]

        if state:
            state = self._update_lifecycle(state, frame, premium, settings)
            runtime["trade"] = state
            state_store.save_runtime(payload)
            return [self._result(config, state, oi_context, round(premium, 2), now), *rotation_results], []

        setup, pending = find_ema8_setup(
            frame, trade_date, bool(settings.get("require_next_candle_hold", True))
        )
        if setup is None:
            if pending is not None:
                pending_time, pending_candle = pending
                watch = {
                    "contract": contract, "option_type": option_type,
                    "status": "WAITING FOR EMA8 HOLD", "action": "WATCH",
                    "signal_stage": "WATCH_BREAKOUT",
                    "signal_time": candle_time(pending_time + pd.Timedelta(minutes=15)),
                    "trigger_candle_time": candle_time(pending_time),
                    "ema_at_signal": round(float(pending_candle["EMA8"]), 2),
                    "invalidation_level": round(float(pending_candle["EMA8"]), 2),
                    "levels_provisional": True, "strategy_quality": 60,
                    "reason": "Green option-premium candle closed above EMA8; waiting for the next completed 15-minute candle to hold EMA8",
                }
                state_store.save_runtime(payload)
                return [self._result(config, watch, oi_context, round(premium, 2), now)], []
            state_store.save_runtime(payload)
            return [], []

        (confirmation_time, confirmation), (hold_time, hold) = setup
        entry = round(float(hold["Close"]), 2)
        risk = float(settings["fixed_sl_points"])
        stop = round(entry - risk, 2)
        target_1 = round(entry + risk * float(settings["target_rr"]), 2)
        target_2 = round(entry + risk * float(settings.get("target_2_rr", 3.0)), 2)
        confirmation_position = frame.index.get_loc(confirmation_time)
        signal_time = candle_time(hold_time + pd.Timedelta(minutes=15))
        quality = self._quality(frame, confirmation_position, oi_context)
        if regime == "DEVELOPING":
            quality = min(quality, float(settings.get("early_oi_quality_cap", 78.0)))
        reason_prefix = regime
        if early_oi_note:
            reason_prefix = f"{regime} / {early_oi_note}"
        state = {
            "contract": contract, "option_type": option_type,
            "status": "ACTIVE", "action": "BUY", "signal_stage": "EMA8_BUY",
            "signal_time": signal_time, "trigger_candle_time": candle_time(hold_time),
            "entry": entry, "stop_loss": stop, "target_1": target_1, "target_2": target_2,
            "ema_at_signal": round(float(hold["EMA8"]), 2),
            "invalidation_level": round(float(hold["EMA8"]), 2),
            "risk_reward": "1:2 / 1:3",
            "target_rule": "Option premium T1 at 2R; T2 at 3R with EMA8 trailing invalidation",
            "levels_provisional": False,
            "strategy_quality": quality,
            "target_achievable": True,
            "reason": (
                f"{reason_prefix} selected {option_type}; completed green premium candle closed above EMA8 "
                f"at {candle_time(confirmation_time)}, and the next completed candle held above EMA8"
            ),
        }
        if premium >= target_1:
            state.update({
                "status": "LATE / MISSED", "action": "AVOID",
                "signal_stage": "LATE_MISSED", "target_achievable": False,
                "reason": state["reason"] + "; current premium has already reached/passed Target 1",
            })
        else:
            state = self._update_lifecycle(state, frame, premium, settings)
        runtime["trade"] = state
        state_store.save_runtime(payload)
        results = [self._result(config, state, oi_context, round(premium, 2), now)]
        if settings.get("show_opposite_rotation_watch", True):
            watch = self._rotation_watch(
                config, provider, opposite_side(option_type), oi_context, now,
                trade_date, f"Fresh {option_type} EMA8 signal was created"
            )
            if watch is not None:
                results.append(watch)
        return results, []
