"""Canonical signal classification shared by scanner, reports, and options."""

from datetime import datetime
import math
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SIGNAL_REGISTRY_FILE = PROJECT_ROOT / "option_engine" / "state" / "normalized_signals.csv"

ALLOWED_SIGNAL_STAGES = {
    "WATCH",
    "EARLY MOMENTUM BUY",
    "EARLY MOMENTUM SELL",
    "MOMENTUM BUY",
    "MOMENTUM SELL",
    "PREPARE BUY",
    "PREPARE SELL",
    "CONFIRMED BUY",
    "CONFIRMED SELL",
    "LATE ENTRY",
    "EXPIRED",
    "CLOSED",
    "INVALIDATED",
    "AVOID",
}
ALLOWED_ACTIONS = {"BUY", "SELL", "WATCH", "PREPARE", "AVOID"}
ALLOWED_TRADE_STATUSES = {
    "NOT ACTIVE",
    "WAITING FOR ENTRY",
    "ACTIVE",
    "TARGET 1 HIT",
    "TARGET 2 HIT",
    "SL HIT",
    "EXPIRED",
    "CLOSED",
    "INVALIDATED",
}

NORMALIZED_FIELDS = (
    "symbol",
    "sector",
    "trend",
    "signal_stage",
    "action",
    "trade_status",
    "option_bias",
    "setup_type",
    "opportunity_score",
    "timing_score",
    "opportunity_remaining_pct",
    "confidence",
    "reason",
    "signal_created_time",
    "last_updated_time",
    "signal_age",
    "is_late_entry",
    "is_confirmed",
    "is_momentum",
    "is_watchlist",
)

REGISTRY_COLUMNS = NORMALIZED_FIELDS + (
    "direction",
    "origin_price",
    "is_tracked",
)

# Lifecycle-only thresholds. These do not alter scanner rank, trend, status,
# action, opportunity score, or any market-data calculation.
LATE_ENTRY_THRESHOLDS = {
    "LARGE_CAP": 1.20,
    "HIGH_BETA": 1.80,
    "NIFTY": 0.45,
    "BANKNIFTY": 0.75,
}
HIGH_BETA_STOCKS = {
    "BAJFINANCE", "ADANIENT", "ADANIPORTS", "TATAMOTORS", "INDUSINDBK",
    "CDSL", "M&M",
}


def _now(timestamp=None):
    if isinstance(timestamp, datetime):
        return timestamp
    if timestamp:
        return datetime.strptime(str(timestamp), "%Y-%m-%d %H:%M:%S")
    return datetime.now()


def _time_text(value):
    return value.strftime("%Y-%m-%d %H:%M:%S") if isinstance(value, datetime) else str(value)


def _parse_time(value, fallback=None):
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return fallback or datetime.now()


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _bool(value):
    if isinstance(value, str):
        return value.strip().upper() in ("TRUE", "1", "YES")
    return bool(value)


def signal_age(created_time, now=None):
    current = _now(now)
    elapsed = max(int((current - _parse_time(created_time, current)).total_seconds()), 0)
    minutes = elapsed // 60
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _load_registry():
    if not SIGNAL_REGISTRY_FILE.exists():
        return pd.DataFrame(columns=list(REGISTRY_COLUMNS))
    try:
        frame = pd.read_csv(SIGNAL_REGISTRY_FILE)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=list(REGISTRY_COLUMNS))
    for column in REGISTRY_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    return frame.loc[:, list(REGISTRY_COLUMNS)].astype(object)


def _save_registry(frame):
    SIGNAL_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    frame.loc[:, list(REGISTRY_COLUMNS)].to_csv(SIGNAL_REGISTRY_FILE, index=False)


def load_registry():
    """Return a copy of the canonical registry for synchronization/reporting."""

    return _load_registry().copy()


def _direction_from_trend(trend):
    value = str(trend).strip().upper()
    if value in ("BULLISH", "STRONG BULLISH"):
        return "BUY"
    if value in ("BEARISH", "STRONG BEARISH"):
        return "SELL"
    return ""


def _detect_momentum(stock):
    """The existing option momentum rule, centralized without recalibration."""

    original_action = str(stock.get("scanner_action", stock.get("action", ""))).upper()
    if original_action in ("BUY", "SELL", "AVOID"):
        return ""

    trend = str(stock.get("trend", "")).upper()
    score = _number(stock.get("opportunity_score"))
    rs = _number(stock.get("relative_strength"))
    volume = _number(stock.get("volume_ratio"))
    close = _number(stock.get("close"))
    high = _number(stock.get("day_high"))
    low = _number(stock.get("day_low"))
    session_range = max(high - low, 0)
    range_percent = (session_range / close) * 100 if close > 0 and session_range > 0 else 0
    close_location = (close - low) / session_range if session_range > 0 else 0.5

    bullish = trend in ("BULLISH", "STRONG BULLISH") and rs > 0
    bearish = trend in ("BEARISH", "STRONG BEARISH") and rs < 0
    strong_bullish_price = range_percent >= 1.0 and close_location >= 0.70
    strong_bearish_price = range_percent >= 1.0 and close_location <= 0.30
    preferred_volume = volume >= 1.0

    if bullish and ((score >= 60 and preferred_volume) or strong_bullish_price):
        return "BUY"
    if bearish and ((score >= 60 and preferred_volume) or strong_bearish_price):
        return "SELL"
    return ""


def _desired_classification(stock):
    scanner_action = str(stock.get("scanner_action", stock.get("action", ""))).upper()
    direction = _direction_from_trend(stock.get("trend"))

    if scanner_action == "BUY":
        return "CONFIRMED BUY", "BUY", "BUY CALL", "BUY"
    if scanner_action == "SELL":
        return "CONFIRMED SELL", "SELL", "BUY PUT", "SELL"
    if scanner_action == "AVOID":
        return "AVOID", "AVOID", "AVOID OPTION", ""

    momentum = _detect_momentum(stock)
    if momentum == "BUY":
        return "MOMENTUM BUY", "BUY", "BUY CALL", "BUY"
    if momentum == "SELL":
        return "MOMENTUM SELL", "SELL", "BUY PUT", "SELL"

    if direction == "BUY" and scanner_action == "PREPARE":
        return "PREPARE BUY", "PREPARE", "WATCH CALL", "BUY"
    if direction == "SELL" and scanner_action in ("PREPARE", "OBSERVE"):
        return "PREPARE SELL", "PREPARE", "WATCH PUT", "SELL"
    return "WATCH", "WATCH", "WATCH", direction


def late_entry_threshold(symbol, asset_type="STOCK"):
    symbol = str(symbol).strip().upper()
    if str(asset_type).upper() == "INDEX" or symbol in ("NIFTY", "BANKNIFTY"):
        return LATE_ENTRY_THRESHOLDS.get(symbol, LATE_ENTRY_THRESHOLDS["LARGE_CAP"])
    category = "HIGH_BETA" if symbol in HIGH_BETA_STOCKS else "LARGE_CAP"
    return LATE_ENTRY_THRESHOLDS[category]


def _timing_metrics(symbol, direction, current_price, origin_price, asset_type="STOCK"):
    origin = _number(origin_price)
    current = _number(current_price)
    if not direction or origin <= 0 or current <= 0:
        return 100, 100.0, 0.0
    favorable = current - origin if direction == "BUY" else origin - current
    move_percent = (favorable / origin) * 100
    threshold = late_entry_threshold(symbol, asset_type)
    progress = max(move_percent, 0) / threshold if threshold > 0 else 0
    timing_score = round(max(0, min(100 - (progress * 60), 100)))
    remaining = round(max(0, min((1 - progress) * 100, 100)), 2)
    return timing_score, remaining, round(move_percent, 2)


def _late_entry(symbol, stage, direction, current_price, existing, asset_type="STOCK"):
    if not stage.startswith("CONFIRMED") or existing is None:
        return False
    previous_stage = str(existing.get("signal_stage", "")).upper()
    if not (
        previous_stage.startswith("MOMENTUM")
        or previous_stage.startswith("PREPARE")
        or previous_stage.startswith("EARLY MOMENTUM")
    ):
        return previous_stage == "LATE ENTRY"
    origin = _number(existing.get("origin_price"))
    if origin <= 0:
        return False
    favorable = current_price - origin if direction == "BUY" else origin - current_price
    return ((favorable / origin) * 100) > late_entry_threshold(symbol, asset_type)


def _trade_status_for(stage, previous_status=""):
    prior = str(previous_status).upper()
    if prior in (
        "ACTIVE", "TARGET 1 HIT", "TARGET 2 HIT", "SL HIT", "EXPIRED",
        "CLOSED", "INVALIDATED",
    ):
        return prior
    if stage.startswith("CONFIRMED"):
        return "WAITING FOR ENTRY"
    if stage == "EXPIRED":
        return "EXPIRED"
    if stage == "CLOSED":
        return "CLOSED"
    return "NOT ACTIVE"


def _flags(stage):
    upper = stage.upper()
    return {
        "is_late_entry": upper == "LATE ENTRY",
        "is_confirmed": upper.startswith("CONFIRMED"),
        "is_momentum": "MOMENTUM" in upper,
        "is_watchlist": (
            upper == "WATCH"
            or upper == "LATE ENTRY"
            or upper.startswith("PREPARE")
            or "MOMENTUM" in upper
        ),
    }


def _validate_record(record):
    if record["signal_stage"] not in ALLOWED_SIGNAL_STAGES:
        raise ValueError(f"Invalid signal_stage: {record['signal_stage']}")
    if record["action"] not in ALLOWED_ACTIONS:
        raise ValueError(f"Invalid action: {record['action']}")
    if record["trade_status"] not in ALLOWED_TRADE_STATUSES:
        raise ValueError(f"Invalid trade_status: {record['trade_status']}")


def normalize_results(results, timestamp=None):
    """Normalize every scanner result once and persist its lifecycle metadata."""

    current = _now(timestamp)
    updated_time = _time_text(current)
    registry = _load_registry()
    normalized = []

    for source in results:
        stock = dict(source)
        stock.setdefault("scanner_action", stock.get("action", ""))
        symbol = str(stock.get("symbol", "")).upper()
        matches = registry["symbol"].astype(str).str.upper().eq(symbol) if not registry.empty else pd.Series(dtype=bool)
        existing = registry[matches].iloc[-1].to_dict() if not registry.empty and matches.any() else None

        stage, action, option_bias, direction = _desired_classification(stock)
        current_price = _number(stock.get("close"))

        existing_status = str(existing.get("trade_status", "")).upper() if existing else ""
        existing_stage = str(existing.get("signal_stage", "")).upper() if existing else ""
        existing_direction = str(existing.get("direction", "")).upper() if existing else ""
        tracked_open = bool(
            existing
            and _bool(existing.get("is_tracked"))
            and existing_status in ("ACTIVE", "TARGET 1 HIT")
        )
        closed_signal_still_present = bool(
            existing
            and existing_stage == "CLOSED"
            and direction == existing_direction
            and stage.startswith("CONFIRMED")
        )
        pending_confirmed = bool(
            existing
            and existing_stage.startswith("CONFIRMED")
            and existing_status == "WAITING FOR ENTRY"
            and existing_direction == direction
            and stage not in ("WATCH", "AVOID")
        )

        if tracked_open:
            # A tracked trade owns its original direction and classification until
            # its locked stop/target closes it. Fresh scanner labels cannot rewrite it.
            stage = existing_stage
            action = str(existing.get("action", action)).upper()
            option_bias = str(existing.get("option_bias", option_bias))
            direction = existing_direction
        elif pending_confirmed:
            # Confirmation is a lifecycle milestone. A later weaker snapshot in
            # the same direction may update prices, but must not demote it back
            # to momentum/prepare.
            stage = existing_stage
            action = str(existing.get("action", action)).upper()
            option_bias = str(existing.get("option_bias", option_bias))
            direction = existing_direction
        elif closed_signal_still_present:
            # Do not immediately recreate the same trade while the original scanner
            # condition remains present. A reset followed by a new signal is required.
            stage = "CLOSED"
            action = str(existing.get("action", action)).upper()
            option_bias = str(existing.get("option_bias", option_bias))
            direction = existing_direction
        elif _late_entry(symbol, stage, direction, current_price, existing):
            stage, action, option_bias = "LATE ENTRY", "WATCH", "AVOID LATE ENTRY"

        same_cycle = bool(
            existing
            and str(existing.get("direction", "")).upper() == direction
            and str(existing.get("signal_stage", "")).upper() not in ("EXPIRED", "CLOSED", "AVOID")
        )
        if tracked_open or closed_signal_still_present or pending_confirmed:
            same_cycle = True
        created_time = existing.get("signal_created_time") if same_cycle else updated_time
        origin_price = existing.get("origin_price") if same_cycle else current_price
        timing_score, remaining, _ = _timing_metrics(
            symbol, direction, current_price, origin_price
        )
        previous_status = existing.get("trade_status", "") if same_cycle else ""
        trade_status = _trade_status_for(stage, previous_status)

        record = {
            "symbol": symbol,
            "sector": stock.get("sector", ""),
            "trend": stock.get("trend", ""),
            "signal_stage": stage,
            "action": action,
            "trade_status": trade_status,
            "option_bias": option_bias,
            "setup_type": stock.get("setup_type", ""),
            "opportunity_score": stock.get("opportunity_score", 0),
            "timing_score": timing_score,
            "opportunity_remaining_pct": remaining,
            "confidence": stock.get("confidence", ""),
            "reason": stock.get("reason", ""),
            "signal_created_time": created_time,
            "last_updated_time": updated_time,
            "signal_age": signal_age(created_time, current),
            **_flags(stage),
            "direction": direction,
            "origin_price": origin_price,
            "is_tracked": _bool(existing.get("is_tracked")) if same_cycle and existing else False,
        }
        _validate_record(record)

        stock.update({field: record[field] for field in NORMALIZED_FIELDS})
        normalized.append(stock)

        if existing is not None:
            state_index = registry[matches].index[-1]
            for column in REGISTRY_COLUMNS:
                registry.at[state_index, column] = record[column]
        else:
            addition = pd.DataFrame([record], columns=list(REGISTRY_COLUMNS)).astype(object)
            registry = addition if registry.empty else pd.concat([registry, addition], ignore_index=True)

    _save_registry(registry)
    return normalized


def normalized_for_symbol(symbol):
    registry = _load_registry()
    matches = registry[registry["symbol"].astype(str).str.upper() == str(symbol).upper()]
    return matches.iloc[-1].to_dict() if not matches.empty else None


def normalize_index_signal(symbol, trend, action, close, score, confidence, reason, timestamp=None):
    """Persist index lifecycle/timing without touching index market calculations."""

    current = _now(timestamp)
    updated_time = _time_text(current)
    symbol = str(symbol).strip().upper()
    action = str(action).strip().upper()
    direction = action if action in ("BUY", "SELL") else ""
    scanner_direction = direction
    registry = _load_registry()
    matches = registry["symbol"].astype(str).str.upper().eq(symbol)
    existing = registry[matches].iloc[-1].to_dict() if matches.any() else None
    existing_stage = str(existing.get("signal_stage", "")).upper() if existing else ""
    existing_status = str(existing.get("trade_status", "")).upper() if existing else ""
    existing_direction = str(existing.get("direction", "")).upper() if existing else ""
    tracked_open = bool(
        existing
        and _bool(existing.get("is_tracked"))
        and existing_status in ("ACTIVE", "TARGET 1 HIT")
    )
    closed_same_signal = bool(
        existing and existing_stage == "CLOSED" and existing_direction == scanner_direction
    )
    same_cycle = bool(
        existing
        and existing_direction == scanner_direction
        and existing_stage not in ("EXPIRED", "CLOSED", "AVOID")
    ) or tracked_open or closed_same_signal
    if tracked_open:
        direction = existing_direction
        action = str(existing.get("action", direction)).upper()
    created_time = existing.get("signal_created_time") if same_cycle else updated_time
    origin_price = existing.get("origin_price") if same_cycle else close
    timing_score, remaining, move_percent = _timing_metrics(
        symbol, direction, close, origin_price, asset_type="INDEX"
    )
    stage = f"CONFIRMED {direction}" if direction else "WATCH"
    trade_status = _trade_status_for(stage, existing_status if same_cycle else "")
    option_bias = "BUY CALL" if direction == "BUY" else "BUY PUT" if direction == "SELL" else "WATCH"

    if tracked_open:
        stage = existing_stage
        trade_status = existing_status
        option_bias = str(existing.get("option_bias", option_bias))
    elif closed_same_signal:
        stage = "CLOSED"
        trade_status = existing_status
    elif direction and move_percent > late_entry_threshold(symbol, "INDEX"):
        stage = "LATE ENTRY"
        trade_status = "NOT ACTIVE"

    record = {
        "symbol": symbol,
        "sector": "INDEX",
        "trend": trend,
        "signal_stage": stage,
        "action": action if direction else "WATCH",
        "trade_status": trade_status,
        "option_bias": option_bias,
        "setup_type": "BREAKOUT" if direction == "BUY" else "BREAKDOWN" if direction == "SELL" else "",
        "opportunity_score": score,
        "timing_score": timing_score,
        "opportunity_remaining_pct": remaining,
        "confidence": confidence,
        "reason": reason,
        "signal_created_time": created_time,
        "last_updated_time": updated_time,
        "signal_age": signal_age(created_time, current),
        **_flags(stage),
        "direction": direction,
        "origin_price": origin_price,
        "is_tracked": _bool(existing.get("is_tracked")) if same_cycle and existing else False,
    }
    _validate_record(record)
    if existing is not None:
        state_index = registry[matches].index[-1]
        for column in REGISTRY_COLUMNS:
            registry.at[state_index, column] = record[column]
    else:
        registry = pd.concat(
            [registry, pd.DataFrame([record], columns=list(REGISTRY_COLUMNS)).astype(object)],
            ignore_index=True,
        )
    _save_registry(registry)
    return record


def update_trade_contract(
    symbol,
    action,
    trade_status,
    close_stage=False,
    timestamp=None,
    signal_stage=None,
    option_bias=None,
):
    """Update only canonical trade lifecycle fields after option tracking."""

    status = str(trade_status).upper()
    status = "TARGET 2 HIT" if status in ("TARGET HIT", "TARGET 2 HIT") else status
    if status not in ALLOWED_TRADE_STATUSES:
        status = "ACTIVE" if status in ("RUNNING", "ENTRY TRIGGERED", "OPEN") else "NOT ACTIVE"

    registry = _load_registry()
    matches = registry["symbol"].astype(str).str.upper().eq(str(symbol).upper())
    if not matches.any():
        return None
    index = registry[matches].index[-1]
    current = _now(timestamp)
    registry.at[index, "trade_status"] = status
    registry.at[index, "last_updated_time"] = _time_text(current)
    registry.at[index, "signal_age"] = signal_age(registry.at[index, "signal_created_time"], current)
    registry.at[index, "is_tracked"] = status in ("ACTIVE", "TARGET 1 HIT")
    locked_stage = str(signal_stage or "").strip().upper()
    locked_action = str(action).strip().upper()
    if (
        status in ("ACTIVE", "TARGET 1 HIT")
        and locked_stage in ALLOWED_SIGNAL_STAGES
        and locked_stage.startswith("CONFIRMED")
    ):
        registry.at[index, "signal_stage"] = locked_stage
        if locked_action in ("BUY", "SELL"):
            registry.at[index, "action"] = locked_action
            registry.at[index, "direction"] = locked_action
        registry.at[index, "option_bias"] = (
            str(option_bias).strip().upper()
            if option_bias
            else "BUY CALL" if locked_action == "BUY" else "BUY PUT"
        )
        for field, value in _flags(locked_stage).items():
            registry.at[index, field] = value
    if close_stage or status in ("TARGET 2 HIT", "SL HIT", "CLOSED", "INVALIDATED"):
        registry.at[index, "signal_stage"] = "CLOSED"
        registry.at[index, "action"] = str(action).upper() if str(action).upper() in ("BUY", "SELL") else registry.at[index, "action"]
        registry.at[index, "is_confirmed"] = False
        registry.at[index, "is_momentum"] = False
        registry.at[index, "is_watchlist"] = False
    _save_registry(registry)
    return registry.loc[index].to_dict()


def apply_registry_to_frame(frame):
    """Refresh normalized CSV-style columns from the canonical registry."""

    if frame is None or frame.empty:
        return frame
    output = frame.copy()
    registry = _load_registry()
    title_columns = {
        "signal_stage": "Signal Stage",
        "action": "Action",
        "trade_status": "Trade Status",
        "option_bias": "Option Bias",
        "timing_score": "Timing Score",
        "opportunity_remaining_pct": "Opportunity Remaining %",
        "signal_created_time": "Signal Created Time",
        "last_updated_time": "Last Updated Time",
        "signal_age": "Signal Age",
        "is_late_entry": "Is Late Entry",
        "is_confirmed": "Is Confirmed",
        "is_momentum": "Is Momentum",
        "is_watchlist": "Is Watchlist",
    }
    for target in title_columns.values():
        if target not in output.columns:
            output[target] = ""
    for index, row in output.iterrows():
        symbol = str(row.get("Stock", row.get("symbol", ""))).upper()
        match = registry[registry["symbol"].astype(str).str.upper() == symbol]
        if match.empty:
            continue
        record = match.iloc[-1]
        for source, target in title_columns.items():
            output.at[index, target] = record[source]
    return output
