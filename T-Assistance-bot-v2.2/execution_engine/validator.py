"""Fail-closed eligibility checks for paper execution."""

from datetime import datetime, time

from execution_engine import config


ENTRY_DECISIONS = {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}
ENTRY_PREMIUM_STATUSES = {
    "BUY NOW", "BREAKOUT BUY", "CONTINUATION BUY", "CONTINUATION SELL", "READY",
}
ACTIVE_STATUSES = {"WAITING_FOR_FILL", "ACTIVE", "TARGET_1_HIT", "PARTIAL_EXIT"}


def _upper(value):
    return str(value or "").strip().upper()


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _market_open(now):
    cutoff_hour, cutoff_minute = (int(part) for part in config.NO_NEW_ENTRY_AFTER.split(":"))
    start = time(9, 15)
    end = time(cutoff_hour, cutoff_minute)
    return now.weekday() < 5 and start <= now.time() <= end


def _reason_join(reasons):
    return "; ".join(reason for reason in reasons if reason)


def validate_signal(record, portfolio, active_positions, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    reasons = []
    source = _upper(record.get("source"))
    stage = _upper(record.get("signal_stage"))
    action = _upper(record.get("action"))
    decision = _upper(record.get("final_decision"))
    premium_status = _upper(record.get("premium_entry_status"))

    if not _market_open(now):
        reasons.append("Market closed or no-new-entry time reached")
    data_age = record.get("data_age_seconds", 999999)
    if data_age in ("", None):
        data_age = 999999
    if int(data_age) > 120:
        reasons.append("Source data is stale")
    if record.get("is_old_trade"):
        reasons.append("Old trade / do not fresh enter")
    if record.get("is_closed"):
        reasons.append("Signal is already closed")
    if record.get("is_late_entry"):
        reasons.append("Late / missed / expired signal")
    if not record.get("fresh_entry_allowed"):
        reasons.append("Fresh entry is not allowed")
    if premium_status not in ENTRY_PREMIUM_STATUSES:
        reasons.append(f"Premium entry status is not executable: {premium_status or '-'}")
    if decision not in ENTRY_DECISIONS:
        reasons.append(f"Final decision is not executable: {decision or '-'}")
    if not record.get("option_symbol") or record.get("option_symbol") == "-":
        reasons.append("Option symbol missing")
    for field in ("entry_price", "stop_loss", "target_1"):
        if _num(record.get(field), 0) <= 0:
            reasons.append(f"{field} missing or invalid")
    if action not in {"BUY", "SELL"}:
        reasons.append("Action must be BUY or SELL")

    if source == "OPTION_ENGINE":
        if "MOMENTUM" in stage and not config.ALLOW_MOMENTUM_SIGNALS:
            reasons.append("Momentum signals are disabled for execution")
        if "PREPARE" in stage and not config.ALLOW_PREPARE_SIGNALS:
            reasons.append("Prepare signals are disabled for execution")
        if "CONFIRMED" in stage and not config.ALLOW_CONFIRMED_SIGNALS:
            reasons.append("Confirmed signals are disabled for execution")
        if not any(word in stage for word in ("CONFIRMED", "LATE ENTRY")) and not (
            "MOMENTUM" in stage and config.ALLOW_MOMENTUM_SIGNALS
        ):
            reasons.append("Option signal is not confirmed")
    elif source == "STRATEGY":
        if not config.ALLOW_STRATEGY_SIGNALS:
            reasons.append("Strategy signals are disabled for execution")
        if action != "BUY":
            reasons.append("Strategy result is not a valid BUY execution")
    elif source in {"INTELLIGENCE", "PREDICTOR"}:
        if not config.ALLOW_INTELLIGENCE_SIGNALS:
            reasons.append("Intelligence/Predictor signals are disabled")
        if "MOMENTUM" in str(record.get("source", "")).upper() and not config.ALLOW_MOMENTUM_SIGNALS:
            reasons.append("Momentum source is disabled")
    else:
        reasons.append(f"Unsupported source: {source}")

    open_count = sum(1 for trade in active_positions if _upper(trade.get("status")) in ACTIVE_STATUSES)
    if open_count >= config.MAX_ACTIVE_TRADES:
        reasons.append("Existing active trade already running")
    if int(portfolio.get("trades_today", 0) or 0) >= config.MAX_TRADES_PER_DAY:
        reasons.append("Max trades per day reached")
    starting = _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
    daily_pnl = _num(portfolio.get("daily_pnl"), 0)
    if starting > 0 and daily_pnl <= -starting * config.MAX_DAILY_LOSS_PCT / 100:
        reasons.append("Max daily loss reached")
    if _num(record.get("required_capital"), 0) > _num(portfolio.get("available_capital"), 0):
        reasons.append("Required capital exceeds available capital")

    return not reasons, _reason_join(reasons)


def queue_status_for_rejection(reason):
    text = _upper(reason)
    if "ACTIVE TRADE" in text:
        return "ALREADY_ACTIVE"
    if "STALE" in text or "EXPIRED" in text:
        return "EXPIRED"
    if "LATE" in text or "MISSED" in text or "OLD TRADE" in text:
        return "MISSED"
    return "REJECTED"
