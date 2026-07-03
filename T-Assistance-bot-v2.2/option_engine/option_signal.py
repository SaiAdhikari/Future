"""Convert stock scanner rows into Option Engine V1 signals."""

import math

import pandas as pd

from option_engine.intraday_rules import build_intraday_underlying_plan
from option_engine.option_config import (
    MAX_RISK_PERCENT,
    MIN_RISK_PERCENT,
    OPTION_SIGNAL_COLUMNS,
    TARGET_RISK_REWARD,
)
from option_engine.option_selector import (
    nearest_atm_strike,
    nearest_index_atm_strike,
    suggested_option_symbol,
)
from scanner.signal_normalizer import normalize_index_signal


ACTIVE_ACTIONS = {"BUY", "SELL"}


def calculate_option_signal_score(row):
    score = float(row.get("Opportunity Score", 0) or 0)
    action = str(row.get("Action", "")).strip().upper()
    status = str(row.get("Status", ""))
    confidence = str(row.get("Confidence", ""))
    reason = str(row.get("Reason", ""))

    if action in ACTIVE_ACTIONS:
        score += 10
    if "READY" in status.upper():
        score += 10
    if confidence.count("★") >= 4:
        score += 10
    if "HIGH VOLUME" in reason.upper():
        score += 5

    return round(max(0, min(score, 100)), 2)


def trade_quality(score):
    if score >= 90:
        return "EXCELLENT"
    if score >= 80:
        return "STRONG"
    if score >= 70:
        return "GOOD"
    if score >= 60:
        return "WATCH"
    return "WEAK"


def signal_confidence(score):
    """Signal-strength label, not a probability of profit."""

    if score >= 90:
        return "HIGH"
    if score >= 80:
        return "MODERATE-HIGH"
    if score >= 70:
        return "MODERATE"
    if score >= 60:
        return "LOW"
    return "VERY LOW"


def _valid_price(value):
    try:
        price = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(price) and price > 0


def _reason_with_note(reason, note):
    reason = "" if pd.isna(reason) else str(reason).strip()
    return f"{reason}; {note}" if reason else note


def calculate_underlying_levels(action, close, day_high, day_low):
    """Create underlying-price risk levels from the current session range."""

    close = float(close)
    day_high = float(day_high)
    day_low = float(day_low)

    if not all(_valid_price(value) for value in (close, day_high, day_low)):
        raise ValueError("Close, day high and day low must be positive numbers")
    if day_low > day_high:
        raise ValueError("Day low cannot be greater than day high")

    if action == "BUY":
        structural_risk = close - day_low
    elif action == "SELL":
        structural_risk = day_high - close
    else:
        raise ValueError("Risk levels require BUY or SELL action")

    fallback_risk = close * 0.01
    if not math.isfinite(structural_risk) or structural_risk <= 0:
        structural_risk = fallback_risk

    minimum_risk = close * (MIN_RISK_PERCENT / 100)
    maximum_risk = close * (MAX_RISK_PERCENT / 100)
    risk_amount = min(max(structural_risk, minimum_risk), maximum_risk)
    reward_amount = risk_amount * TARGET_RISK_REWARD

    if action == "BUY":
        stop_loss = close - risk_amount
        target = close + reward_amount
    else:
        stop_loss = close + risk_amount
        target = close - reward_amount

    return {
        "entry": round(close, 2),
        "target": round(target, 2),
        "stop_loss": round(stop_loss, 2),
        "risk_percent": round((risk_amount / close) * 100, 2),
        "reward_percent": round((reward_amount / close) * 100, 2),
        "risk_reward": f"1:{TARGET_RISK_REWARD:g}",
    }


def _split_records(records):
    if not records:
        empty = pd.DataFrame(columns=OPTION_SIGNAL_COLUMNS)
        return empty.copy(), empty.copy(), empty.copy()

    internal = pd.DataFrame(records)
    active = internal[internal["_Disposition"] == "ACTIVE"]
    watchlist = internal[internal["_Disposition"] == "WATCH"]

    columns = list(OPTION_SIGNAL_COLUMNS)
    signals = internal.loc[:, columns].reset_index(drop=True)
    active = active.loc[:, columns].reset_index(drop=True)
    watchlist = watchlist.loc[:, columns].reset_index(drop=True)

    return signals, active, watchlist


def build_option_signals(scanner):
    records = []

    for _, row in scanner.iterrows():
        action = str(row["Action"]).strip().upper()
        signal_stage = str(row["Signal Stage"]).strip().upper()
        trade_status = str(row["Trade Status"]).strip().upper()
        canonical_bias = str(row["Option Bias"]).strip().upper()
        if action == "AVOID":
            continue

        stock = str(row["Stock"]).strip().upper()
        close = row["Close"]
        score = calculate_option_signal_score(row)
        quality = trade_quality(score)
        confidence = signal_confidence(score)
        reason = "" if pd.isna(row["Reason"]) else str(row["Reason"])

        option_type = "CE" if action == "BUY" else "PE" if action == "SELL" else ""
        option_bias = canonical_bias
        suggested_option = ""
        atm_strike = pd.NA
        disposition = "WATCH"
        levels = {
            "entry": pd.NA,
            "target": pd.NA,
            "stop_loss": pd.NA,
            "risk_percent": pd.NA,
            "reward_percent": pd.NA,
            "risk_reward": "",
        }

        confirmed = signal_stage in ("CONFIRMED BUY", "CONFIRMED SELL")
        if confirmed and action in ACTIVE_ACTIONS and _valid_price(close):
            atm_strike = nearest_atm_strike(close)
            if score >= 60:
                try:
                    levels = build_intraday_underlying_plan(
                        "STOCK",
                        stock,
                        action,
                        close,
                        row["Day High"],
                        row["Day Low"],
                    )
                except ValueError as error:
                    reason = _reason_with_note(reason, str(error))
                else:
                    suggested_option = suggested_option_symbol(
                        stock,
                        atm_strike,
                        option_type,
                    )
                    reason = _reason_with_note(
                        reason,
                        levels["note"],
                    )
                    disposition = "ACTIVE"
            else:
                reason = _reason_with_note(reason, "Option signal score below 60")
        elif confirmed and action in ACTIVE_ACTIONS:
            reason = _reason_with_note(reason, "Missing or invalid stock close price")
        elif not confirmed:
            reason = _reason_with_note(reason, f"Canonical signal stage {signal_stage} is not confirmed")

        records.append(
            {
                "Asset Type": "STOCK",
                "Stock": stock,
                "Sector": row["Sector"],
                "Signal Stage": signal_stage,
                "Action": action,
                "Trade Status": trade_status,
                "Option Bias": option_bias,
                "Stock Action": action,
                "Stock Trend": row["Trend"],
                "Stock Close": close,
                "Suggested Option": suggested_option,
                "Option Type": option_type,
                "ATM Strike": atm_strike,
                "Option Signal Score": score,
                "Trade Quality": quality,
                "Signal Confidence": confidence,
                "Underlying Entry": levels["entry"],
                "Underlying Target": levels["target"],
                "Underlying Stop Loss": levels["stop_loss"],
                "Risk %": levels["risk_percent"],
                "Reward %": levels["reward_percent"],
                "Risk Reward": levels["risk_reward"],
                "Reason": reason,
                "_Disposition": disposition,
            }
        )

    return _split_records(records)


def calculate_index_signal_score(trend, change):
    trend = str(trend).strip().upper()
    base_scores = {
        "STRONG BULLISH": 85,
        "BULLISH": 70,
        "SIDEWAYS": 35,
        "BEARISH": 70,
        "STRONG BEARISH": 85,
    }
    base = base_scores.get(trend, 0)

    try:
        magnitude_bonus = min(abs(float(change)) * 5, 10)
    except (TypeError, ValueError):
        magnitude_bonus = 0

    return round(min(base + magnitude_bonus, 100), 2)


def build_index_option_signals(indexes):
    records = []

    for _, row in indexes.iterrows():
        index_name = str(row["Index"]).strip().upper()
        trend = str(row["Trend"]).strip().upper()
        change = row["Change"]
        close = row["Close"]
        score = calculate_index_signal_score(trend, change)
        quality = trade_quality(score)
        confidence = signal_confidence(score)

        if trend in ("BULLISH", "STRONG BULLISH"):
            action = "BUY"
            option_type = "CE"
            option_bias = "BUY CALL"
        elif trend in ("BEARISH", "STRONG BEARISH"):
            action = "SELL"
            option_type = "PE"
            option_bias = "BUY PUT"
        else:
            action = "WATCH"
            option_type = ""
            option_bias = "WATCH"

        suggested_option = ""
        atm_strike = pd.NA
        disposition = "WATCH"
        levels = {
            "entry": pd.NA,
            "target": pd.NA,
            "stop_loss": pd.NA,
            "risk_percent": pd.NA,
            "reward_percent": pd.NA,
            "risk_reward": "",
        }
        reason = f"Index trend {trend}; day change {float(change):+.2f}%"
        lifecycle = normalize_index_signal(
            index_name,
            trend,
            action,
            close,
            score,
            confidence,
            reason,
        )
        effective_action = lifecycle["action"]
        effective_option_type = (
            "CE" if effective_action == "BUY"
            else "PE" if effective_action == "SELL"
            else ""
        )

        if (
            lifecycle["signal_stage"].startswith("CONFIRMED")
            and effective_action in ACTIVE_ACTIONS
            and score >= 60
            and _valid_price(close)
        ):
            try:
                atm_strike = nearest_index_atm_strike(index_name, close)
                levels = build_intraday_underlying_plan(
                    "INDEX",
                    index_name,
                    effective_action,
                    close,
                    row["Day High"],
                    row["Day Low"],
                )
            except (TypeError, ValueError) as error:
                reason = _reason_with_note(reason, str(error))
            else:
                suggested_option = suggested_option_symbol(
                    index_name,
                    atm_strike,
                    effective_option_type,
                )
                reason = _reason_with_note(
                    reason,
                    levels["note"],
                )
                disposition = "ACTIVE"

        records.append(
            {
                "Asset Type": "INDEX",
                "Stock": index_name,
                "Sector": "INDEX",
                "Signal Stage": lifecycle["signal_stage"],
                "Action": lifecycle["action"],
                "Trade Status": lifecycle["trade_status"],
                "Option Bias": lifecycle["option_bias"],
                "Stock Action": effective_action,
                "Stock Trend": trend,
                "Stock Close": close,
                "Suggested Option": suggested_option,
                "Option Type": effective_option_type,
                "ATM Strike": atm_strike,
                "Option Signal Score": score,
                "Trade Quality": quality,
                "Signal Confidence": confidence,
                "Underlying Entry": levels["entry"],
                "Underlying Target": levels["target"],
                "Underlying Stop Loss": levels["stop_loss"],
                "Risk %": levels["risk_percent"],
                "Reward %": levels["reward_percent"],
                "Risk Reward": levels["risk_reward"],
                "Reason": reason,
                "_Disposition": disposition,
            }
        )

    return _split_records(records)
