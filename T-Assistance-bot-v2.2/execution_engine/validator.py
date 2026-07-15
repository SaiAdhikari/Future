"""Fail-closed eligibility checks for paper execution."""

from datetime import datetime, time

from execution_engine import config
from execution_engine.trade_state import read_csv


ENTRY_DECISIONS = {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}
ENTRY_PREMIUM_STATUSES = {
    "BUY NOW", "BREAKOUT BUY", "CONTINUATION BUY", "CONTINUATION SELL", "READY",
}
ACTIVE_STATUSES = {
    "WAITING_FOR_FILL", "ENTERED", "ACTIVE", "TARGET_1_HIT",
    "PARTIAL_EXIT", "BREAKEVEN",
}
SL_STATUSES = {"SL_HIT"}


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


def _active_trades(active_positions):
    return [
        trade for trade in active_positions
        if _upper(trade.get("status")) in ACTIVE_STATUSES
    ]


def _is_trading_view_source(source):
    return _upper(source) == _upper(
        getattr(config, "TRADING_VIEW_OBSERVATION_SOURCE", "TRADING_VIEW_SYSTEM")
    )


def _same_bucket(record, trade):
    return _is_trading_view_source(record.get("source")) == _is_trading_view_source(trade.get("source"))


def _bucket_active_trades(record, active_positions):
    if getattr(config, "COMBINED_EXECUTION_POOL", False):
        return _active_trades(active_positions)
    return [
        trade for trade in _active_trades(active_positions)
        if _same_bucket(record, trade)
    ]


def _date_value(value):
    if value in ("", None):
        return None
    try:
        return datetime.fromisoformat(str(value).replace("T", " ")).date()
    except ValueError:
        return None


def _open_risk(active_positions, record=None):
    risk = 0.0
    trades = (
        _active_trades(active_positions)
        if getattr(config, "COMBINED_EXECUTION_POOL", False)
        else (_bucket_active_trades(record, active_positions) if record else _active_trades(active_positions))
    )
    for trade in trades:
        qty = _num(trade.get("remaining_quantity"), _num(trade.get("quantity"), 0))
        entry = _num(trade.get("entry_price"), 0)
        stop = _num(trade.get("stop_loss"), 0)
        if qty > 0 and entry > stop > 0:
            risk += (entry - stop) * qty
    return risk


def _duplicate_reason(record, active_positions):
    option = _upper(record.get("option_symbol"))
    underlying = _upper(record.get("underlying"))
    cross_source = getattr(config, "CROSS_SOURCE_DUPLICATE_BLOCK", True)
    for trade in _active_trades(active_positions):
        if not cross_source and not _same_bucket(record, trade):
            continue
        active_option = _upper(trade.get("option_symbol"))
        active_underlying = _upper(trade.get("underlying"))
        if option and active_option and option == active_option:
            return "Duplicate Instrument"
        if underlying and active_underlying and underlying == active_underlying:
            return "Duplicate Instrument"
    return ""


def _same_symbol_sl_reason(record, now):
    if not getattr(config, "BLOCK_SAME_SYMBOL_AFTER_SL_TODAY", False):
        return ""
    record_is_tv = _is_trading_view_source(record.get("source"))
    underlying = _upper(record.get("underlying"))
    option = _upper(record.get("option_symbol"))
    if not underlying and not option:
        return ""
    trades = read_csv(config.PAPER_TRADES_STATE)
    if trades.empty:
        return ""
    for _, trade in trades.iterrows():
        trade_date = _date_value(trade.get("entry_time") or trade.get("signal_time"))
        if trade_date != now.date():
            continue
        status = _upper(trade.get("status"))
        if status not in SL_STATUSES:
            continue
        if (
            not getattr(config, "CROSS_SOURCE_SAME_SYMBOL_SL_BLOCK", True)
            and record_is_tv != _is_trading_view_source(trade.get("source"))
        ):
            continue
        trade_underlying = _upper(trade.get("underlying"))
        trade_option = _upper(trade.get("option_symbol"))
        if option and trade_option and option == trade_option:
            return "Same option already hit SL today"
        if underlying and trade_underlying and underlying == trade_underlying:
            return "Same symbol already hit SL today"
    return ""



def _execution_quality_reason(record):
    if not getattr(config, "EXECUTION_QUALITY_FILTERS_ENABLED", True):
        return ""
    source = _upper(record.get("source"))
    gated_sources = {
        _upper(item) for item in getattr(config, "SYSTEM_EXECUTION_QUALITY_SOURCES", set())
    }
    if source not in gated_sources:
        return ""

    reasons = []
    text_blob = " ".join(
        _upper(record.get(name))
        for name in (
            "final_decision", "premium_entry_status", "signal_stage", "reason",
            "execution_quality_note",
        )
    )
    if getattr(config, "SYSTEM_BLOCK_MOVE_ALREADY_EXTENDED", True) and (
        "MOVE ALREADY EXTENDED" in text_blob or "LATE" in text_blob or "MISSED" in text_blob
    ):
        reasons.append("Execution quality rejected: move already extended / late")

    allowed_qualities = {
        _upper(item) for item in getattr(config, "SYSTEM_ALLOWED_TRADE_QUALITIES", set())
    }
    quality = _upper(record.get("trade_quality"))
    if quality and allowed_qualities and quality not in allowed_qualities:
        reasons.append(f"Execution quality rejected: trade quality {quality}")

    entry_zone = str(record.get("entry_zone") or "").strip()
    missing_zone = entry_zone in {"", "-", "nan", "None"}
    if getattr(config, "SYSTEM_REJECT_MISSING_ENTRY_ZONE", False) and missing_zone:
        reasons.append("Execution quality rejected: premium entry zone missing")

    extension = _num(record.get("premium_extension_pct"), 0)
    max_extension = _num(getattr(config, "SYSTEM_MAX_PREMIUM_ABOVE_IDEAL_ZONE_PCT", 0), 0)
    if max_extension > 0 and extension > max_extension:
        reasons.append(
            f"Execution quality rejected: premium {extension:.1f}% above ideal zone"
        )

    room = _num(record.get("target_room_pct"), 0)
    min_room = _num(getattr(config, "SYSTEM_MIN_TARGET_ROOM_PCT", 0), 0)
    if min_room > 0 and room > 0 and room < min_room:
        reasons.append(
            f"Execution quality rejected: only {room:.1f}% room to quick target"
        )

    return _reason_join(reasons)



def _parse_hhmm(value, default):
    text = str(value or default)
    try:
        hour, minute = (int(part) for part in text.split(":", 1))
        return time(hour, minute)
    except Exception:
        hour, minute = (int(part) for part in default.split(":", 1))
        return time(hour, minute)


def _generated_at(record, now):
    try:
        return datetime.fromisoformat(str(record.get("generated_at", "")).replace("T", " "))
    except ValueError:
        return now


def _combined_pool_enabled():
    return bool(getattr(config, "COMBINED_EXECUTION_POOL", False))


def validate_signal(record, portfolio, active_positions, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    reasons = []
    source = _upper(record.get("source"))
    stage = _upper(record.get("signal_stage"))
    action = _upper(record.get("action"))
    decision = _upper(record.get("final_decision"))
    premium_status = _upper(record.get("premium_entry_status"))
    pattern_filter = _upper(record.get("pattern_filter"))
    pattern = _upper(record.get("candlestick_pattern"))

    if not _market_open(now):
        reasons.append("Market Closed")
    data_age = record.get("data_age_seconds", 999999)
    if data_age in ("", None):
        data_age = 999999
    max_age = int(getattr(config, "MAX_SIGNAL_DATA_AGE_SECONDS", 120))
    if int(data_age) > max_age:
        reasons.append(f"Signal Expired: data age {int(data_age)}s > {max_age}s")
    if record.get("is_old_trade"):
        reasons.append("Old trade / do not fresh enter")
    if record.get("is_closed"):
        reasons.append("Signal is already closed")
    if record.get("is_late_entry"):
        reasons.append("Late Entry")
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
    min_premium = _num(getattr(config, "MIN_OPTION_PREMIUM_FOR_EXECUTION", 0), 0)
    entry_price = _num(record.get("entry_price"), 0)
    low_premium_allowed_sources = {
        _upper(item) for item in getattr(config, "LOW_PREMIUM_ALLOWED_SOURCES", set())
    }
    low_premium_allowed = (
        source in low_premium_allowed_sources
        and decision in {"CONTINUATION BUY", "CONTINUATION SELL"}
        and entry_price >= _num(getattr(config, "LOW_PREMIUM_MOMENTUM_MIN_PREMIUM", 0), 0)
        and _num(record.get("priority_score"), 0) >= _num(
            getattr(config, "LOW_PREMIUM_MOMENTUM_MIN_PRESSURE_SCORE", 0), 0
        )
    )
    if min_premium > 0 and entry_price < min_premium and not low_premium_allowed:
        reasons.append(
            f"Option premium below minimum execution threshold: "
            f"{entry_price:.2f} < {min_premium:.2f}"
        )
    if action not in {"BUY", "SELL"}:
        reasons.append("Action must be BUY or SELL")
    quality_reason = _execution_quality_reason(record)
    if quality_reason:
        reasons.append(quality_reason)
    generated_at = _generated_at(record, now)
    if is_trading_view := _is_trading_view_source(record.get("source")):
        tv_cutoff = _parse_hhmm(getattr(config, "TRADING_VIEW_NO_NEW_ENTRY_AFTER", "13:00"), "13:00")
        if now.time() >= tv_cutoff:
            reasons.append("TradingView fresh entries disabled after 13:00")
    elif source in {"PREDICTOR", "PRE_MOMENTUM", "INTELLIGENCE", "OPTION_ENGINE"}:
        system_cutoff = _parse_hhmm(getattr(config, "SYSTEM_NO_NEW_ENTRY_AFTER", "11:30"), "11:30")
        if now.time() >= system_cutoff:
            reasons.append("System fresh entries disabled after 11:30")
        max_system_delay = int(getattr(config, "SYSTEM_MAX_SIGNAL_DELAY_SECONDS", 0) or 0)
        if max_system_delay > 0 and (now - generated_at).total_seconds() > max_system_delay:
            reasons.append(
                f"System signal too old for quality entry: "
                f"{int((now - generated_at).total_seconds())}s > {max_system_delay}s"
            )
        min_system_premium = _num(getattr(config, "SYSTEM_MIN_OPTION_PREMIUM_FOR_ENTRY", 0), 0)
        if min_system_premium > 0 and entry_price < min_system_premium:
            reasons.append(
                f"System option premium below quality threshold: "
                f"{entry_price:.2f} < {min_system_premium:.2f}"
            )
    if getattr(config, "PATTERN_CONFIRMATION_ENABLED", False) and pattern_filter == "BLOCK":
        reasons.append(f"Option premium rejection pattern: {pattern or '-'}")
    if (
        getattr(config, "PATTERN_CONFIRMATION_ENABLED", False)
        and getattr(config, "REQUIRE_PATTERN_CONFIRMATION_FOR_ENTRY", False)
        and pattern_filter != "CONFIRM"
    ):
        reasons.append(
            f"Option premium confirmation missing: {pattern or '-'} "
            f"({pattern_filter or '-'})"
        )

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
    elif source in {"STRATEGY", "TRADING_VIEW_SYSTEM"}:
        if not config.ALLOW_STRATEGY_SIGNALS:
            reasons.append("Strategy signals are disabled for execution")
        allowed_names = {
            _upper(name)
            for name in getattr(config, "ALLOWED_STRATEGY_NAMES_FOR_PAPER", set())
        }
        strategy_name = _upper(record.get("strategy_name"))
        if allowed_names and strategy_name not in allowed_names:
            reasons.append(f"Strategy is not enabled for paper execution: {strategy_name or '-'}")
        if action != "BUY":
            reasons.append("Strategy result is not a valid BUY execution")
    elif source in {"INTELLIGENCE", "PREDICTOR", "PRE_MOMENTUM"}:
        if source == "PRE_MOMENTUM":
            if not getattr(config, "ALLOW_PRE_MOMENTUM_SIGNALS", True):
                reasons.append("Pre-momentum signals are disabled")
        elif not config.ALLOW_INTELLIGENCE_SIGNALS:
            reasons.append("Intelligence/Predictor signals are disabled")
        if "MOMENTUM" in str(record.get("source", "")).upper() and not config.ALLOW_MOMENTUM_SIGNALS:
            reasons.append("Momentum source is disabled")
    else:
        reasons.append(f"Unsupported source: {source}")

    is_trading_view = _is_trading_view_source(record.get("source"))
    open_count = len(_bucket_active_trades(record, active_positions))
    duplicate = _duplicate_reason(record, active_positions)
    if duplicate:
        reasons.append(duplicate)
    same_symbol_sl = _same_symbol_sl_reason(record, now)
    if same_symbol_sl:
        reasons.append(same_symbol_sl)
    max_active = (
        int(config.MAX_ACTIVE_TRADES)
        if _combined_pool_enabled()
        else (
            int(getattr(config, "MAX_ACTIVE_TRADING_VIEW_TRADES", config.MAX_ACTIVE_TRADES))
            if is_trading_view else int(config.MAX_ACTIVE_TRADES)
        )
    )
    if open_count >= max_active:
        reasons.append("Already Active")
    if (
        not is_trading_view
        or getattr(config, "TRADING_VIEW_COUNTS_TOWARD_DAILY_LIMIT", False)
    ) and int(portfolio.get("trades_today", 0) or 0) >= config.MAX_TRADES_PER_DAY:
        reasons.append("Max trades per day reached")
    realized = (
        _num(portfolio.get("realized_pnl"), 0)
        if _combined_pool_enabled()
        else _num(
            portfolio.get("trading_view_realized_pnl" if is_trading_view else "system_realized_pnl"),
            _num(portfolio.get("realized_pnl"), 0),
        )
    )
    daily_limit = _num(getattr(config, "MAX_DAILY_REALIZED_LOSS", 0), 0)
    counts_risk = (
        not is_trading_view
        or getattr(config, "TRADING_VIEW_COUNTS_TOWARD_SYSTEM_RISK", False)
    )
    if counts_risk and daily_limit > 0 and realized <= -daily_limit:
        reasons.append("DAILY LOSS LIMIT REACHED")
    open_risk = _open_risk(active_positions, record)
    if counts_risk and daily_limit > 0 and (realized - open_risk) <= -daily_limit:
        reasons.append("DAILY LOSS LIMIT REACHED including open risk")
    profit_target = _num(getattr(config, "DAILY_PROFIT_TARGET_AMOUNT", 0), 0)
    if profit_target <= 0:
        profit_target = (
            _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
            * _num(getattr(config, "DAILY_PROFIT_TARGET_PCT", 0), 0)
            / 100
        )
    if counts_risk and profit_target > 0 and realized >= profit_target:
        reasons.append("DAILY PROFIT TARGET REACHED")
    available_field = (
        "available_capital"
        if _combined_pool_enabled()
        else ("trading_view_available_capital" if is_trading_view else "system_available_capital")
    )
    if _num(record.get("required_capital"), 0) > _num(
        portfolio.get(available_field), _num(portfolio.get("available_capital"), 0)
    ):
        reasons.append("Capital Not Available")

    return not reasons, _reason_join(reasons)


def queue_status_for_rejection(reason):
    text = _upper(reason)
    if "ACTIVE" in text or "DUPLICATE INSTRUMENT" in text:
        return "ALREADY_ACTIVE"
    if "STALE" in text or "EXPIRED" in text:
        return "EXPIRED"
    if "LATE" in text or "MISSED" in text or "OLD TRADE" in text:
        return "MISSED"
    return "REJECTED"
