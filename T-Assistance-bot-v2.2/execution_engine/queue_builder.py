"""Normalize generated signals into an execution queue."""

from datetime import datetime, timedelta
import hashlib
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
    "reason", "source_file",
)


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
    return _upper(_value(
        row,
        "premium_final_decision", "Final Decision", "Decision",
        "premium_entry_status", "Status",
        default="WATCH",
    ))


def _premium_status(row, final_decision):
    status = _upper(_value(row, "premium_entry_status", "Trigger", "premium_entry_trigger", default=""))
    if status:
        return status
    if final_decision in {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}:
        return final_decision
    return "WATCH"


def _entry_price(row):
    level_basis = _upper(_value(row, "Level Basis", default=""))
    current = _number(_value(row, "premium_current", "Current Premium", "Premium", "LTP", default=0), 0)
    entry = _number(_value(row, "Option Entry", "Entry", "entry_price", default=0), 0)
    if level_basis and level_basis != "OPTION PREMIUM" and current > 0:
        return current
    return entry or current


def _execution_levels(row):
    entry = _entry_price(row)
    if entry <= 0:
        return entry, 0.0, 0.0, 0.0
    sl_source = _number(_value(row, "Option SL", "SL", "Stop Loss", "stop_loss", default=0), 0)
    t1_source = _number(_value(row, "Option Target 1", "Target", "Target 1", "T1", "target_1", default=0), 0)
    t2_source = _number(_value(row, "Option Target 2", "Target 2", "T2", "target_2", default=0), 0)

    max_sl = round(entry * (1 - config.MAX_SINGLE_TRADE_LOSS_PCT / 100), 2)
    min_t1 = round(entry * (1 + config.TARGET_PROFIT_PCT_MIN / 100), 2)
    max_t2 = round(entry * (1 + config.TARGET_PROFIT_PCT_MAX / 100), 2)

    stop_loss = max(sl_source, max_sl) if sl_source > 0 and sl_source < entry else max_sl
    target_1 = min(t1_source, max_t2) if t1_source > entry else min_t1
    target_1 = max(target_1, min_t1)
    target_2 = min(t2_source, max_t2) if t2_source > entry else max_t2
    target_2 = max(target_2, target_1)
    return round(entry, 2), round(stop_loss, 2), round(target_1, 2), round(target_2, 2)


def _stage(row):
    return _upper(_value(row, "Signal Stage", "Stage", "Signal Type", default="-"))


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
    explicit = _value(row, "Fresh Entry Allowed", "Fresh Entry Possible", default="")
    if str(explicit).strip():
        return _yes(explicit, default=False)
    return decision in {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}


def _row_to_record(row, source, source_file, now):
    final_decision = _decision(row, source)
    premium_status = _premium_status(row, final_decision)
    generated = _timestamp(_value(
        row,
        "premium_signal_time", "Signal Created Time", "Signal Time",
        "Generated At", "Last Updated Time", default=now,
    ), now)
    data_time = _timestamp(_value(
        row,
        "Last Updated Time", "Generated At", "premium_candle_time",
        "Signal Time", "premium_signal_time", default=generated,
    ), now)
    signal_id = str(_value(
        row,
        "Signal Cycle ID", "Trade ID", "Strategy Key", "signal_id",
        default="",
    )).strip()
    option_symbol = str(_value(row, "Option Symbol", "Suggested Option", "Option", default="-")).strip()
    underlying = str(_value(row, "Stock", "Stock/Index", "Name", "Underlying", default="-")).strip().upper()
    if not signal_id:
        signal_id = f"{source}_{underlying}_{option_symbol}_{_format_time(generated)}"
    execution_id = _id(source, signal_id, option_symbol)
    entry, stop, t1, t2 = _execution_levels(row)
    stage = _stage(row)
    action = _action(row)
    received_at = _format_time(now)
    return {
        "execution_id": execution_id,
        "signal_id": signal_id,
        "source": source,
        "strategy_name": _value(row, "Strategy Name", "Source", default=source),
        "generated_at": _format_time(generated),
        "received_at": received_at,
        "valid_until": _format_time(data_time + timedelta(seconds=120)),
        "underlying": underlying,
        "option_symbol": option_symbol,
        "option_type": _option_type(row),
        "signal_stage": stage,
        "action": action,
        "final_decision": final_decision,
        "premium_entry_status": premium_status,
        "current_premium": _number(_value(row, "premium_current", "Current Premium", "Premium", "LTP", default=entry), entry),
        "entry_price": entry,
        "stop_loss": stop,
        "target_1": t1,
        "target_2": t2,
        "quantity": 0,
        "risk_amount": 0.0,
        "required_capital": 0.0,
        "priority_score": _number(_value(row, "Signal Score", "Score", "Strategy Quality", "Quality", default=0), 0),
        "market_open": False,
        "data_age_seconds": max(0, int((now - data_time).total_seconds())),
        "fresh_entry_allowed": _fresh_allowed(row, source, final_decision),
        "is_old_trade": "OLD TRADE" in _upper(final_decision) or "OLD TRADE" in _upper(_value(row, "Current Setup Status", default="")),
        "is_late_entry": _is_late(row, final_decision),
        "is_closed": _is_closed(row),
        "rejection_reason": "",
        "queue_status": "READY",
        "reason": _value(row, "Reason", "Why", "premium_decision_reason", default="-"),
        "source_file": str(source_file),
    }


def _source_specs(live_dir):
    return [
        ("INTELLIGENCE", live_dir / "INTELLIGENCE.csv"),
        ("PREDICTOR", live_dir / "PREDICTOR.csv"),
        ("OPTION_ENGINE", live_dir / "options" / "equity" / "signals.csv"),
        ("OPTION_ENGINE", live_dir / "options" / "index" / "signals.csv"),
        ("STRATEGY", live_dir / "strategies" / "strategy_signals.csv"),
        ("STRATEGY", live_dir / "strategies" / "strategy_watchlist.csv"),
    ]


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
        frame = frame.sort_values(["priority_score", "generated_at"], ascending=[False, True])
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

