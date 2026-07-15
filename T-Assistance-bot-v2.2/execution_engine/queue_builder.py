"""Normalize generated signals into an execution queue."""

from datetime import datetime, timedelta
import hashlib
import re
from pathlib import Path

import pandas as pd

from execution_engine import config
from execution_engine.trade_state import read_csv


QUEUE_FIELDS = (
    "execution_id", "signal_id", "source", "strategy_name", "generated_at",
    "received_at", "valid_until", "underlying", "option_symbol", "option_type",
    "signal_stage", "action", "final_decision", "premium_entry_status",
    "current_premium", "entry_price", "stop_loss", "target_1", "target_2",
    "quantity", "risk_amount", "required_capital", "priority_score",
    "market_open", "data_age_seconds", "fresh_entry_allowed", "is_old_trade",
    "is_late_entry", "is_closed", "rejection_reason", "queue_status",
    "candlestick_pattern", "pattern_bias", "pattern_filter",
    "pattern_confidence", "pattern_note", "trade_quality", "entry_zone",
    "premium_extension_pct", "target_room_pct", "execution_quality_note",
    "reason", "source_file",
)

SOURCE_PRIORITY = {
    "TRADING_VIEW_SYSTEM": 1,
    "STRATEGY": 1,
    "PREDICTOR": 2,
    "PRE_MOMENTUM": 3,
    "OPTION_ENGINE": 4,
    "INTELLIGENCE": 5,
    "SCANNER": 6,
}


def _value(row, *names, default="-"):
    for name in names:
        value = row.get(name, "")
        if value is not None and not pd.isna(value) and str(value).strip() not in (
            "", "nan", "None", "<NA>",
        ):
            return value
    return default


def _upper(value):
    return str(value or "").strip().upper()


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _yes(value, default=False):
    text = _upper(value)
    if text in {"YES", "TRUE", "1", "Y"}:
        return True
    if text in {"NO", "FALSE", "0", "N"}:
        return False
    return default


def _timestamp(value, now):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return now
    stamp = parsed.to_pydatetime()
    return stamp.replace(tzinfo=None)


def _format_time(value):
    return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")


def _id(*parts):
    raw = "|".join(str(part) for part in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"EXEC_{digest}"


def _option_type(row):
    side = _upper(_value(row, "CE/PE", "Option Type", "Side", default=""))
    if "PE" in side:
        return "PE"
    if "CE" in side:
        return "CE"
    option = _upper(_value(row, "Option Symbol", "Suggested Option", "Option", default=""))
    if option.endswith("PE") or " PE" in option:
        return "PE"
    if option.endswith("CE") or " CE" in option:
        return "CE"
    return "-"


def _action(row):
    action = _upper(_value(row, "Action", "Stock Action", default=""))
    side = _upper(_value(row, "Side", default=""))
    option_type = _option_type(row)
    if action in {"BUY", "SELL"}:
        return action
    if "BEARISH" in side or option_type == "PE":
        return "SELL"
    if "BULLISH" in side or option_type == "CE":
        return "BUY"
    return "-"


def _decision(row, source):
    if source == "STRATEGY":
        status = _upper(_value(row, "Status", default=""))
        if status in {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}:
            return "READY"
    if source == "PRE_MOMENTUM":
        current = _upper(_value(row, "Current Final Action", "Final Action", default=""))
        original = _upper(_value(row, "Original Final Action", default=""))
        status = _upper(_value(row, "Momentum Status", default=""))
        if current.startswith("CONTINUATION"):
            return current
        if original.startswith("CONTINUATION") and status in {"IN PROGRESS", "WAITING FOR TRIGGER"}:
            return original
        if current in {"BUY NOW", "WAIT FOR BREAKOUT", "WAIT FOR PULLBACK"}:
            return current
        return current or original or "WATCH"
    return _upper(_value(
        row,
        "premium_final_decision", "Final Decision", "Decision",
        "premium_entry_status", "Status",
        default="WATCH",
    ))


def _premium_status(row, final_decision):
    status = _upper(_value(row, "premium_entry_status", "Trigger", "premium_entry_trigger", default=""))
    executable = {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}
    if status in executable:
        return status
    if final_decision in executable:
        return final_decision
    if status:
        return status
    return "WATCH"



def _entry_zone_bounds(value):
    text = str(value or "").strip()
    if not text or text in {"-", "nan", "None"}:
        return 0.0, 0.0
    cleaned = (
        text.replace("₹", "")
        .replace(",", "")
        .replace("–", "-")
        .replace("—", "-")
        .replace("to", "-")
        .replace("TO", "-")
    )
    nums = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", cleaned)]
    if len(nums) >= 2:
        return min(nums[0], nums[1]), max(nums[0], nums[1])
    if len(nums) == 1:
        return nums[0], nums[0]
    return 0.0, 0.0


def _quality_fields(row, current_premium, target_1):
    quality = _upper(_value(row, "Quality", "Trade Quality", "Entry Quality", default=""))
    zone_text = str(_value(row, "Entry", "Ideal Entry", "Ideal Entry Zone", default="-")).strip()
    low, high = _entry_zone_bounds(zone_text)
    extension_pct = 0.0
    if current_premium > 0 and high > 0 and current_premium > high:
        extension_pct = ((current_premium - high) / high) * 100
    room_pct = 0.0
    if current_premium > 0 and target_1 > current_premium:
        room_pct = ((target_1 - current_premium) / current_premium) * 100
    note = []
    if quality:
        note.append(f"Quality={quality}")
    if low > 0 and high > 0:
        note.append(f"Ideal zone={low:g}-{high:g}")
    if extension_pct > 0:
        note.append(f"Premium {extension_pct:.1f}% above ideal zone")
    if room_pct > 0:
        note.append(f"Room to quick target {room_pct:.1f}%")
    return quality, zone_text, round(extension_pct, 2), round(room_pct, 2), "; ".join(note) or "-"


def _entry_price(row):
    level_basis = _upper(_value(row, "Level Basis", default=""))
    current = _number(_value(
        row,
        "premium_current", "Current Premium", "Premium", "LTP",
        "Current Premium", "Current Option Premium",
        default=0,
    ), 0)
    entry = _number(_value(
        row,
        "Option Entry", "Entry", "entry_price",
        "Current Premium", "Original Premium", default=0,
    ), 0)
    if level_basis and level_basis != "OPTION PREMIUM" and current > 0:
        return current
    return entry or current


def _quick_target(entry):
    pct = float(getattr(config, "QUICK_SCALP_TARGET_PCT", 0) or 0)
    if pct <= 0:
        pct = (
            float(getattr(config, "TARGET_PROFIT_PCT_MIN", 6))
            + float(getattr(config, "TARGET_PROFIT_PCT_MAX", 7))
        ) / 2
    return round(entry * (1 + pct / 100), 2)


def _execution_basis_note(row, source):
    if source != "STRATEGY":
        return ""
    level_basis = _upper(_value(row, "Level Basis", default="OPTION PREMIUM"))
    if not level_basis or level_basis == "OPTION PREMIUM":
        return "Strategy execution basis: option premium entry."
    if "BANKNIFTY" in level_basis or "INDEX" in level_basis:
        return "Strategy execution basis: index trigger only; paper entry uses current option premium."
    if "STOCK" in level_basis:
        return "Strategy execution basis: stock trigger only; paper entry requires selected option premium."
    return f"Strategy execution basis: verify level basis {level_basis} before execution."


def _execution_levels(row, source, final_decision):
    entry = _entry_price(row)
    if entry <= 0:
        return entry, 0.0, 0.0, 0.0
    sl_source = _number(_value(row, "Option SL", "SL", "Stop Loss", "stop_loss", default=0), 0)

    max_sl = round(entry * (1 - config.MAX_SINGLE_TRADE_LOSS_PCT / 100), 2)
    stop_loss = max(sl_source, max_sl) if sl_source > 0 and sl_source < entry else max_sl
    risk = max(entry - stop_loss, 0)
    if getattr(config, "FULL_EXIT_AT_TARGET_1", False):
        target_1 = _quick_target(entry)
        target_2 = 0.0 if getattr(config, "DISABLE_TARGET_2", True) else target_1
    else:
        explicit_t1 = _number(_value(row, "Quick T1", "Current Quick T1", "Original Quick T1", default=0), 0)
        explicit_t2 = _number(_value(row, "Quick T2", "Current Quick T2", "Original Quick T2", default=0), 0)
        if source == "PRE_MOMENTUM" and explicit_t1 > entry and explicit_t2 > entry:
            target_1, target_2 = explicit_t1, explicit_t2
        else:
            target_1 = entry + (risk * getattr(config, "TARGET_1_R_MULTIPLE", 1.0))
            target_2 = entry + (risk * getattr(config, "TARGET_2_R_MULTIPLE", 1.5))
    return round(entry, 2), round(stop_loss, 2), round(target_1, 2), round(target_2, 2)


def _stage(row):
    return _upper(_value(
        row,
        "Signal Stage", "Current Signal Stage", "Original Signal Stage",
        "Stage", "Signal Type", default="-",
    ))


def _is_late(row, decision):
    text = " ".join(str(_value(row, name, default="")) for name in (
        "Current Setup Status", "Journey Status", "Status", "premium_final_decision",
        "Late Entry Reason", "Reason", "Decision",
    ))
    text = _upper(text + " " + decision)
    return any(word in text for word in ("LATE", "MISSED", "OLD TRADE", "EXPIRED"))


def _is_closed(row):
    text = _upper(" ".join(str(_value(row, name, default="")) for name in (
        "Trade Status", "Lifecycle Status", "Status", "Decision",
    )))
    return any(word in text for word in ("CLOSED", "SL HIT", "TARGET 2 HIT", "TIME_EXIT", "EXITED"))


def _fresh_allowed(row, source, decision):
    if source == "STRATEGY" and decision == "READY":
        return True
    if source == "PRE_MOMENTUM" and _upper(decision).startswith("CONTINUATION"):
        status = _upper(_value(row, "Momentum Status", default=""))
        return status in {"IN PROGRESS", "WAITING FOR TRIGGER", ""}
    explicit = _value(row, "Fresh Entry Allowed", "Fresh Entry Possible", default="")
    if str(explicit).strip():
        return _yes(explicit, default=False)
    return decision in {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}


def _data_time(row, source, source_file, generated, now):
    explicit = _value(
        row,
        "Last Updated Time", "Generated At", "premium_candle_time",
        "premium_entry_time", default="",
    )
    if str(explicit).strip():
        return _timestamp(explicit, generated)
    if source in {"PREDICTOR", "INTELLIGENCE"}:
        try:
            return datetime.fromtimestamp(Path(source_file).stat().st_mtime).replace(tzinfo=None)
        except OSError:
            return now
    return _timestamp(_value(row, "Signal Time", "premium_signal_time", default=generated), generated)


def _signal_age_seconds(generated, now):
    return max(0, int((now - generated).total_seconds()))


def _row_to_record(row, source, source_file, now):
    final_decision = _decision(row, source)
    premium_status = _premium_status(row, final_decision)
    strategy_name = _value(row, "Strategy Name", "Source", default=source)
    effective_source = source
    if source == "STRATEGY" and _upper(strategy_name) == "TRADING VIEW SYSTEM":
        effective_source = "TRADING_VIEW_SYSTEM"
    generated = _timestamp(_value(
        row,
        "premium_signal_time", "Signal Created Time", "Signal Time",
        "Momentum Created Time", "Generated At", "Last Updated Time", default=now,
    ), now)
    data_time = _data_time(row, source, source_file, generated, now)
    signal_id = str(_value(
        row,
        "Signal Cycle ID", "Momentum ID", "Trade ID", "Strategy Key", "signal_id",
        default="",
    )).strip()
    option_symbol = str(_value(row, "Option Symbol", "Suggested Option", "Option", default="-")).strip()
    underlying = str(_value(row, "Stock", "Stock/Index", "Name", "Underlying", default="-")).strip().upper()
    if source == "PRE_MOMENTUM":
        strategy_name = "PRE_MOMENTUM"
    if not signal_id:
        signal_id = f"{effective_source}_{underlying}_{option_symbol}_{_format_time(generated)}"
    execution_id = _id(effective_source, signal_id, option_symbol)
    entry, stop, t1, t2 = _execution_levels(row, source, final_decision)
    current_premium = _number(_value(
        row, "premium_current", "Current Premium", "Premium", "LTP", default=entry
    ), entry)
    trade_quality, entry_zone, premium_extension_pct, target_room_pct, quality_note = _quality_fields(
        row, current_premium, t1
    )
    stage = _stage(row)
    action = _action(row)
    received_at = _format_time(now)
    signal_age = _signal_age_seconds(generated, now)
    max_fresh_age = int(getattr(config, "MAX_FRESH_SIGNAL_AGE_SECONDS", 900))
    generated_today = generated.date() == now.date()
    reason = _value(row, "Reason", "Why", "premium_decision_reason", default="-")
    basis_note = _execution_basis_note(row, source)
    if basis_note and basis_note not in str(reason):
        reason = f"{basis_note} {reason}"
    return {
        "execution_id": execution_id,
        "signal_id": signal_id,
        "source": effective_source,
        "strategy_name": strategy_name,
        "generated_at": _format_time(generated),
        "received_at": received_at,
        "valid_until": _format_time(
            data_time + timedelta(seconds=getattr(config, "MAX_SIGNAL_DATA_AGE_SECONDS", 120))
        ),
        "underlying": underlying,
        "option_symbol": option_symbol,
        "option_type": _option_type(row),
        "signal_stage": stage,
        "action": action,
        "final_decision": final_decision,
        "premium_entry_status": premium_status,
        "current_premium": current_premium,
        "entry_price": entry,
        "stop_loss": stop,
        "target_1": t1,
        "target_2": t2,
        "quantity": 0,
        "risk_amount": 0.0,
        "required_capital": 0.0,
        "priority_score": _number(_value(
            row,
            "Pressure Score", "Current Pressure Score", "Original Pressure Score",
            "Signal Score", "Score", "Strategy Quality", "Quality", default=0,
        ), 0),
        "market_open": False,
        "data_age_seconds": max(0, int((now - data_time).total_seconds())),
        "fresh_entry_allowed": _fresh_allowed(row, source, final_decision),
        "is_old_trade": (
            not generated_today
            or (
                source != "PRE_MOMENTUM"
                and (
                    "OLD TRADE" in _upper(final_decision)
                    or "OLD TRADE" in _upper(_value(row, "Current Setup Status", default=""))
                )
            )
        ),
        "is_late_entry": _is_late(row, final_decision) or signal_age > max_fresh_age,
        "is_closed": _is_closed(row),
        "rejection_reason": "",
        "queue_status": "READY",
        "candlestick_pattern": "-",
        "pattern_bias": "-",
        "pattern_filter": "ALLOW",
        "pattern_confidence": "-",
        "pattern_note": "-",
        "trade_quality": trade_quality,
        "entry_zone": entry_zone,
        "premium_extension_pct": premium_extension_pct,
        "target_room_pct": target_room_pct,
        "execution_quality_note": quality_note,
        "reason": reason,
        "source_file": str(source_file),
    }


def _source_specs(live_dir):
    specs = [
        ("PREDICTOR", live_dir / "PREDICTOR.csv"),
        ("PRE_MOMENTUM", live_dir / "PRE_MOMENTUM.csv"),
        ("OPTION_ENGINE", live_dir / "options" / "equity" / "signals.csv"),
        ("OPTION_ENGINE", live_dir / "options" / "index" / "signals.csv"),
        ("INTELLIGENCE", live_dir / "INTELLIGENCE.csv"),
    ]
    if config.ALLOW_STRATEGY_SIGNALS:
        specs = [
            ("STRATEGY", live_dir / "strategies" / "strategy_signals.csv"),
            ("STRATEGY", live_dir / "strategies" / "strategy_watchlist.csv"),
            *specs,
        ]
    return specs


def build_queue(live_dir=config.LIVE_DIR, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    live_dir = Path(live_dir)
    records = []
    warnings = []
    for source, path in _source_specs(live_dir):
        frame = read_csv(path)
        if frame.empty:
            warnings.append(f"Missing or empty source: {path}")
            continue
        for _, row in frame.iterrows():
            record = _row_to_record(row.to_dict(), source, path, now)
            if record["option_symbol"] in {"", "-"}:
                continue
            records.append(record)
    frame = pd.DataFrame(records, columns=list(QUEUE_FIELDS))
    if not frame.empty:
        frame = frame.drop_duplicates(subset=["execution_id"], keep="first")
        frame["_source_priority"] = frame["source"].map(SOURCE_PRIORITY).fillna(99)
        frame = frame.sort_values(
            ["_source_priority", "priority_score", "generated_at"],
            ascending=[True, False, True],
        )
        frame = frame.drop(columns=["_source_priority"])
    return frame.reset_index(drop=True), warnings


def latest_premium_lookup(live_dir=config.LIVE_DIR, now=None):
    queue, _ = build_queue(live_dir=live_dir, now=now)
    lookup = {}
    if queue.empty:
        return lookup
    for _, row in queue.iterrows():
        option = str(row["option_symbol"]).upper()
        premium = _number(row["current_premium"], 0)
        if option and option != "-" and premium > 0:
            lookup[option] = premium
    return lookup
