"""Virtual broker for paper-mode option buying."""

from datetime import datetime, timedelta

import pandas as pd

from execution_engine import config
from execution_engine.candlestick_patterns import analyse_option_premium_candles
from execution_engine.journal import append_event
from execution_engine.market_data import active_option_snapshot, option_ltp_snapshot
from execution_engine.portfolio import is_trading_view_source, recompute_portfolio
from execution_engine.queue_builder import latest_premium_lookup
from execution_engine.trade_state import read_csv, read_json, write_csv, write_json


ACTIVE_STATUSES = {"WAITING_FOR_FILL", "ENTERED", "ACTIVE", "TARGET_1_HIT", "PARTIAL_EXIT", "BREAKEVEN"}
CLOSED_STATUSES = {
    "SL_HIT", "TARGET_HIT", "TARGET1", "TARGET2", "TARGET_2_HIT",
    "CTC_EXIT", "T1_CTC_EXIT", "TIME_EXIT", "SIGNAL_INVALIDATED",
    "PATTERN_EXIT", "EARLY_EXIT", "EXITED", "CLOSED", "EXPIRED",
}
TRADE_COLUMNS = (
    "execution_id", "signal_id", "source", "strategy_name", "underlying",
    "option_symbol", "option_type", "signal_time", "signal_received_time",
    "entry_time", "delay_seconds", "exit_time", "exit_reason", "duration",
    "entry_price", "exit_price", "stop_loss", "target_1", "target_2", "quantity",
    "remaining_quantity", "capital_blocked", "realized_pnl", "unrealized_pnl",
    "current_premium", "high_since_entry", "low_since_entry", "market_data_source",
    "last_checked_candle_time", "target_1_booked", "lifecycle_status",
    "status", "result", "reason",
)


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _upper(value):
    return str(value or "").strip().upper()


def _truthy(value):
    return _upper(value) in {"TRUE", "1", "YES", "Y"}


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.to_pydatetime().replace(tzinfo=None)


def _quick_target(entry):
    pct = _num(getattr(config, "QUICK_SCALP_TARGET_PCT", 0), 0)
    if pct <= 0:
        pct = (
            _num(getattr(config, "TARGET_PROFIT_PCT_MIN", 6), 6)
            + _num(getattr(config, "TARGET_PROFIT_PCT_MAX", 7), 7)
        ) / 2
    return round(entry * (1 + pct / 100), 2)


def _normalize_quick_targets(trade):
    if not getattr(config, "FULL_EXIT_AT_TARGET_1", False):
        return trade
    entry = _num(trade.get("entry_price"), 0)
    if entry <= 0:
        return trade
    trade["target_1"] = _quick_target(entry)
    if getattr(config, "DISABLE_TARGET_2", True):
        trade["target_2"] = 0.0
    return trade


def _stop_status(trade, stop):
    entry = _num(trade.get("entry_price"), 0)
    realized = _num(trade.get("realized_pnl"), 0)
    if entry > 0 and stop >= entry and realized > 0:
        return "T1_CTC_EXIT"
    if entry > 0 and stop >= entry:
        return "CTC_EXIT"
    return "SL_HIT"


def _duration(start, end):
    started = _timestamp(start)
    ended = _timestamp(end)
    if not started or not ended:
        return "-"
    seconds = max(0, int((ended - started).total_seconds()))
    minutes, second = divmod(seconds, 60)
    return f"{minutes}m {second}s"


def load_active_positions():
    payload = read_json(config.ACTIVE_POSITIONS_STATE, {"positions": []})
    return payload.get("positions", [])


def save_active_positions(positions):
    write_json(config.ACTIVE_POSITIONS_STATE, {"positions": positions})


def load_trades():
    return read_csv(config.PAPER_TRADES_STATE, TRADE_COLUMNS)


def save_trades(frame):
    write_csv(config.PAPER_TRADES_STATE, frame.reindex(columns=list(TRADE_COLUMNS)))


def _upsert_trade(trade):
    frame = load_trades().astype(object)
    if frame.empty:
        frame = pd.DataFrame(columns=list(TRADE_COLUMNS))
    mask = frame["execution_id"].astype(str).eq(str(trade["execution_id"]))
    row = {column: trade.get(column, "") for column in TRADE_COLUMNS}
    if mask.any():
        for column, value in row.items():
            frame.loc[mask, column] = value
    else:
        new_row = pd.DataFrame([row], columns=list(TRADE_COLUMNS)).astype(object)
        if frame.empty or frame.dropna(how="all").empty:
            frame = new_row
        else:
            frame = pd.concat([frame, new_row], ignore_index=True)
    save_trades(frame)


def _force_exit_time(now):
    hour, minute = (int(part) for part in config.FORCE_EXIT_TIME.split(":"))
    return now.time() >= now.replace(hour=hour, minute=minute, second=0, microsecond=0).time()


def enter_paper_trade(signal, portfolio, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    entry = _num(signal.get("entry_price"), 0)
    quantity = int(float(signal.get("quantity", 0) or 0))
    slippage_entry = round(entry, 2)
    signal_time = signal.get("generated_at") or now.strftime("%Y-%m-%d %H:%M:%S")
    received_time = signal.get("received_at") or signal_time
    delay_seconds = max(
        0,
        int((now - (_timestamp(received_time) or now)).total_seconds()),
    )
    trade = {
        "execution_id": signal["execution_id"],
        "signal_id": signal["signal_id"],
        "source": signal["source"],
        "strategy_name": signal.get("strategy_name", signal["source"]),
        "underlying": signal["underlying"],
        "option_symbol": signal["option_symbol"],
        "option_type": signal["option_type"],
        "signal_time": signal_time,
        "signal_received_time": received_time,
        "entry_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "delay_seconds": delay_seconds,
        "exit_time": "",
        "exit_reason": "",
        "duration": "",
        "entry_price": slippage_entry,
        "exit_price": "",
        "stop_loss": round(_num(signal.get("stop_loss"), 0), 2),
        "target_1": round(_num(signal.get("target_1"), 0), 2),
        "target_2": round(_num(signal.get("target_2"), 0), 2),
        "quantity": quantity,
        "remaining_quantity": quantity,
        "capital_blocked": round(quantity * slippage_entry, 2),
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "high_since_entry": slippage_entry,
        "low_since_entry": slippage_entry,
        "market_data_source": "PAPER_ENTRY",
        "last_checked_candle_time": "",
        "target_1_booked": False,
        "lifecycle_status": "ENTERED",
        "status": "ACTIVE",
        "result": "OPEN",
        "reason": signal.get("reason", "-"),
        "current_premium": slippage_entry,
    }
    trade = _normalize_quick_targets(trade)
    positions = load_active_positions()
    positions.append(trade)
    save_active_positions(positions)
    _upsert_trade(trade)
    if is_trading_view_source(trade.get("source")):
        portfolio["trading_view_trades_today"] = int(
            portfolio.get("trading_view_trades_today", 0) or 0
        ) + 1
        if getattr(config, "TRADING_VIEW_COUNTS_TOWARD_DAILY_LIMIT", False):
            portfolio["trades_today"] = int(portfolio.get("trades_today", 0) or 0) + 1
    else:
        portfolio["trades_today"] = int(portfolio.get("trades_today", 0) or 0) + 1
    portfolio = recompute_portfolio(portfolio, positions)
    append_event(now.strftime("%Y-%m-%d %H:%M:%S"), "ENTERED", trade, "Virtual paper trade entered")
    return trade, portfolio


def _realize(trade, exit_price, exit_qty):
    entry = _num(trade.get("entry_price"), 0)
    pnl = (exit_price - entry) * exit_qty
    trade["realized_pnl"] = round(_num(trade.get("realized_pnl"), 0) + pnl, 2)
    trade["remaining_quantity"] = int(float(trade.get("remaining_quantity", 0) or 0) - exit_qty)
    return round(pnl, 2)


def _close_trade(trade, status, exit_price, now, portfolio, message):
    remaining = int(float(trade.get("remaining_quantity", 0) or 0))
    exit_pnl = 0.0
    if remaining > 0:
        exit_pnl = _realize(trade, exit_price, remaining)
    trade["exit_price"] = round(exit_price, 2)
    trade["exit_time"] = now.strftime("%Y-%m-%d %H:%M:%S")
    trade["exit_reason"] = status
    trade["duration"] = _duration(trade.get("entry_time"), trade.get("exit_time"))
    trade["status"] = status
    trade["lifecycle_status"] = "CLOSED"
    total_pnl = _num(trade.get("realized_pnl"), 0)
    if total_pnl > 0:
        trade["result"] = "WIN"
    elif total_pnl < 0:
        trade["result"] = "LOSS"
    else:
        trade["result"] = "BREAKEVEN"
    if is_trading_view_source(trade.get("source")):
        portfolio["trading_view_realized_pnl"] = round(
            _num(portfolio.get("trading_view_realized_pnl"), 0) + exit_pnl, 2
        )
    else:
        portfolio["system_realized_pnl"] = round(
            _num(portfolio.get("system_realized_pnl"), 0) + exit_pnl, 2
        )
    portfolio["realized_pnl"] = round(
        _num(portfolio.get("system_realized_pnl"), 0)
        + _num(portfolio.get("trading_view_realized_pnl"), 0),
        2,
    )
    portfolio["current_capital"] = round(
        _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
        + _num(portfolio.get("realized_pnl"), 0),
        2,
    )
    append_event(now.strftime("%Y-%m-%d %H:%M:%S"), status, trade, message)
    return trade, portfolio


def _new_completed_candles(trade, snapshot):
    candles = (snapshot or {}).get("candles") or []
    last_checked = _timestamp(trade.get("last_checked_candle_time"))
    fresh = []
    for candle in candles:
        candle_time = _timestamp(candle.get("time"))
        if not candle_time:
            continue
        if last_checked and candle_time <= last_checked:
            continue
        fresh.append(candle)
    return fresh


def _book_target_1(trade, exit_price, now, portfolio):
    remaining = int(float(trade.get("remaining_quantity", 0) or 0))
    exit_qty = max(1, remaining // 2)
    exit_pnl = _realize(trade, exit_price, exit_qty)
    trade["target_1_booked"] = True
    trade["status"] = "BREAKEVEN"
    trade["lifecycle_status"] = "BREAKEVEN"
    trade["stop_loss"] = trade["entry_price"]
    if is_trading_view_source(trade.get("source")):
        portfolio["trading_view_realized_pnl"] = round(
            _num(portfolio.get("trading_view_realized_pnl"), 0) + exit_pnl, 2
        )
    else:
        portfolio["system_realized_pnl"] = round(
            _num(portfolio.get("system_realized_pnl"), 0) + exit_pnl, 2
        )
    portfolio["realized_pnl"] = round(
        _num(portfolio.get("system_realized_pnl"), 0)
        + _num(portfolio.get("trading_view_realized_pnl"), 0),
        2,
    )
    portfolio["current_capital"] = round(
        _num(portfolio.get("starting_capital"), config.STARTING_CAPITAL)
        + _num(portfolio.get("realized_pnl"), 0),
        2,
    )
    append_event(
        now.strftime("%Y-%m-%d %H:%M:%S"),
        "PARTIAL_EXIT",
        trade,
        "Target 1 hit by completed candle high; booked 50%; SL moved to breakeven",
    )
    return trade, portfolio


def _move_stop_to_cost(trade, now, reason):
    entry = _num(trade.get("entry_price"), 0)
    stop = _num(trade.get("stop_loss"), 0)
    if entry <= 0 or stop >= entry:
        return trade
    trade["stop_loss"] = round(entry, 2)
    trade["status"] = "BREAKEVEN"
    trade["lifecycle_status"] = "BREAKEVEN"
    append_event(
        now.strftime("%Y-%m-%d %H:%M:%S"),
        "BREAKEVEN",
        trade,
        reason,
    )
    return trade



def _trade_age_minutes(trade, now):
    started = _timestamp(trade.get("entry_time"))
    if not started:
        return 0.0
    return max(0.0, (now - started).total_seconds() / 60)


def _early_danger_exit_price(trade, current, high_since_entry):
    if not getattr(config, "EARLY_DANGER_EXIT_ENABLED", False):
        return 0.0
    entry = _num(trade.get("entry_price"), 0)
    if entry <= 0:
        return 0.0
    favorable_pct = _num(getattr(config, "EARLY_DANGER_MIN_FAVORABLE_MOVE_PCT", 3.0), 3.0)
    danger_loss_pct = _num(getattr(config, "EARLY_DANGER_EXIT_LOSS_PCT", 3.0), 3.0)
    if high_since_entry >= entry * (1 + favorable_pct / 100):
        return 0.0
    danger_price = round(entry * (1 - danger_loss_pct / 100), 2)
    if current <= danger_price:
        return danger_price
    return 0.0


def _apply_completed_candle_exits(trade, snapshot, now, portfolio):
    """Apply worst-case BUY exits using completed 5-minute candles."""
    closed = False
    fresh_candles = _new_completed_candles(trade, snapshot)
    for index, candle in enumerate(fresh_candles):
        candle_time = candle.get("time", "")
        trade["last_checked_candle_time"] = candle_time
        high = _num(candle.get("high"), 0)
        low = _num(candle.get("low"), 0)
        stop = _num(trade.get("stop_loss"), 0)
        target_1 = _num(trade.get("target_1"), 0)
        target_2 = _num(trade.get("target_2"), 0)
        entry = _num(trade.get("entry_price"), 0)

        # Worst-case rule: if SL and target are both inside the same BUY candle,
        # assume SL happened first.
        if stop > 0 and low <= stop:
            status = _stop_status(trade, stop)
            trade, portfolio = _close_trade(
                trade, status, stop, now, portfolio,
                f"{status.replace('_', ' ')} by completed 5-minute candle low at {candle_time}",
            )
            closed = True
            break
        breakeven_trigger = round(
            entry * (1 + getattr(config, "MOVE_SL_TO_COST_PROFIT_PCT", 0) / 100),
            2,
        )
        if breakeven_trigger > entry and high >= breakeven_trigger:
            trade = _move_stop_to_cost(
                trade,
                now,
                f"Premium moved {config.MOVE_SL_TO_COST_PROFIT_PCT}% in favor; SL moved to cost",
            )
        if target_1 > 0 and high >= target_1 and not _truthy(trade.get("target_1_booked")):
            if getattr(config, "FULL_EXIT_AT_TARGET_1", False):
                trade, portfolio = _close_trade(
                    trade, "TARGET_HIT", target_1, now, portfolio,
                    f"Quick target hit by completed 5-minute candle high at {candle_time}",
                )
                closed = True
                break
            trade, portfolio = _book_target_1(trade, target_1, now, portfolio)
        if (
            not getattr(config, "DISABLE_TARGET_2", False)
            and target_2 > 0
            and high >= target_2
        ):
            trade, portfolio = _close_trade(
                trade, "TARGET2", target_2, now, portfolio,
                f"Target 2 hit by completed 5-minute candle high at {candle_time}",
            )
            closed = True
            break
        if getattr(config, "PATTERN_EXIT_ENABLED", False):
            analysis = analyse_option_premium_candles(fresh_candles[:index + 1])
            min_profit = entry * (1 + getattr(config, "PATTERN_EXIT_MIN_PROFIT_PCT", 0) / 100)
            close = _num(candle.get("close"), 0)
            if analysis["filter"] == "BLOCK" and close >= min_profit:
                trade, portfolio = _close_trade(
                    trade,
                    "PATTERN_EXIT",
                    close,
                    now,
                    portfolio,
                    f"Exited on option premium {analysis['pattern']} at {candle_time}",
                )
                closed = True
                break
    return trade, portfolio, closed


def _apply_live_ltp_exits(trade, current, now, portfolio):
    """Close/move active BUY option trades using current live LTP.

    Completed candles still run first. This layer reduces paper-trade lag after
    the latest completed candle by reacting to current option premium.
    """
    if not getattr(config, "LIVE_LTP_EXIT_ENABLED", False):
        return trade, portfolio, False
    current = _num(current, 0)
    if current <= 0:
        return trade, portfolio, False

    stop = _num(trade.get("stop_loss"), 0)
    target_1 = _num(trade.get("target_1"), 0)
    target_2 = _num(trade.get("target_2"), 0)
    entry = _num(trade.get("entry_price"), 0)

    if stop > 0 and current <= stop:
        status = _stop_status(trade, stop)
        trade, portfolio = _close_trade(
            trade,
            status,
            stop,
            now,
            portfolio,
            f"{status.replace('_', ' ')} by live option LTP",
        )
        return trade, portfolio, True

    breakeven_trigger = round(
        entry * (1 + getattr(config, "MOVE_SL_TO_COST_PROFIT_PCT", 0) / 100),
        2,
    )
    if breakeven_trigger > entry and current >= breakeven_trigger:
        trade = _move_stop_to_cost(
            trade,
            now,
            f"Live premium moved {config.MOVE_SL_TO_COST_PROFIT_PCT}% in favor; SL moved to cost",
        )

    if target_1 > 0 and current >= target_1 and not _truthy(trade.get("target_1_booked")):
        if getattr(config, "FULL_EXIT_AT_TARGET_1", False):
            trade, portfolio = _close_trade(
                trade,
                "TARGET_HIT",
                target_1,
                now,
                portfolio,
                "Quick target hit by live option LTP",
            )
            return trade, portfolio, True
        trade, portfolio = _book_target_1(trade, target_1, now, portfolio)

    if (
        not getattr(config, "DISABLE_TARGET_2", False)
        and target_2 > 0
        and current >= target_2
    ):
        trade, portfolio = _close_trade(
            trade,
            "TARGET2",
            target_2,
            now,
            portfolio,
            "Target 2 hit by live option LTP",
        )
        return trade, portfolio, True

    return trade, portfolio, False


def _latest_completed_candle_start(now):
    slot_start = now.replace(
        minute=(now.minute // 5) * 5,
        second=0,
        microsecond=0,
    )
    return slot_start - timedelta(minutes=5)


def _entry_candle_start(trade):
    entry = _timestamp(trade.get("entry_time"))
    if not entry:
        return None
    return entry.replace(
        minute=(entry.minute // 5) * 5,
        second=0,
        microsecond=0,
    )


def _should_fetch_completed_candles(trade, now):
    """Fetch historical 5-minute candles only when a new completed candle exists.

    The fast monitor may run every 10 seconds. Historical data does not need to
    be fetched every tick; LTP is enough between candle completions.
    """
    entry_slot = _entry_candle_start(trade)
    if not entry_slot:
        return False
    latest_completed = _latest_completed_candle_start(now)
    if latest_completed < entry_slot:
        return False
    last_checked = _timestamp(trade.get("last_checked_candle_time"))
    return not last_checked or last_checked < latest_completed


def update_active_positions(portfolio, live_dir=config.LIVE_DIR, now=None):
    now = (now or datetime.now()).replace(tzinfo=None)
    positions = load_active_positions()
    if not positions:
        portfolio = recompute_portfolio(portfolio, [])
        return [], [], portfolio
    premiums = latest_premium_lookup(live_dir=live_dir, now=now)
    updated = []
    closed = []
    for trade in positions:
        trade = _normalize_quick_targets(trade)
        status = _upper(trade.get("status"))
        if status not in ACTIVE_STATUSES:
            closed.append(trade)
            continue
        option = str(trade.get("option_symbol", "")).upper()
        snapshot = None
        ltp_snapshot = None
        if getattr(config, "TRACK_ACTIVE_OPTION_WITH_MARKET_DATA", True):
            if _should_fetch_completed_candles(trade, now):
                snapshot = active_option_snapshot(option, trade.get("entry_time"), now=now)
            if not snapshot:
                ltp_snapshot = option_ltp_snapshot(option, now=now)
        fallback_current = _num(
            premiums.get(option, trade.get("current_premium", trade.get("entry_price"))),
            0,
        )
        current = (
            _num((snapshot or {}).get("current"), 0)
            or _num((ltp_snapshot or {}).get("current"), 0)
            or fallback_current
        )
        previous_high = _num(trade.get("high_since_entry"), _num(trade.get("entry_price"), current))
        previous_low = _num(trade.get("low_since_entry"), _num(trade.get("entry_price"), current))
        snapshot_high = _num((snapshot or {}).get("high_since_entry"), 0) or current
        snapshot_low = _num((snapshot or {}).get("low_since_entry"), 0) or current
        high_since_entry = max(previous_high, snapshot_high, current)
        low_since_entry = min(previous_low, snapshot_low, current)
        trade["current_premium"] = round(current, 2)
        trade["high_since_entry"] = round(high_since_entry, 2)
        trade["low_since_entry"] = round(low_since_entry, 2)
        trade["market_data_source"] = (
            (snapshot or {}).get("source")
            or (ltp_snapshot or {}).get("source")
            or "GENERATED_OUTPUT_OR_LAST_KNOWN"
        )
        remaining = int(float(trade.get("remaining_quantity", 0) or 0))
        entry = _num(trade.get("entry_price"), 0)
        trade["unrealized_pnl"] = round((current - entry) * remaining, 2)

        if snapshot:
            trade, portfolio, was_closed = _apply_completed_candle_exits(
                trade, snapshot, now, portfolio
            )
            if was_closed:
                closed.append(trade)
                _upsert_trade(trade)
                continue

            trade, portfolio, was_closed = _apply_live_ltp_exits(
                trade, current, now, portfolio
            )
            if was_closed:
                closed.append(trade)
                _upsert_trade(trade)
                continue

        early_exit_price = 0.0
        if _trade_age_minutes(trade, now) >= _num(getattr(config, "EARLY_DANGER_CHECK_MINUTES", 10), 10):
            early_exit_price = _early_danger_exit_price(trade, current, high_since_entry)
        if early_exit_price > 0:
            trade, portfolio = _close_trade(
                trade,
                "EARLY_EXIT",
                early_exit_price,
                now,
                portfolio,
                "Early danger exit: no +3% follow-through within 10 minutes and premium weakened",
            )
            closed.append(trade)
        elif _force_exit_time(now):
            trade, portfolio = _close_trade(trade, "TIME_EXIT", current, now, portfolio, "Force exit time reached")
            closed.append(trade)
        elif not snapshot and low_since_entry <= _num(trade.get("stop_loss"), 0):
            stop = _num(trade.get("stop_loss"), current)
            status = _stop_status(trade, stop)
            trade, portfolio = _close_trade(
                trade,
                status,
                stop,
                now,
                portfolio,
                f"Paper {status.replace('_', ' ')} by option candle low",
            )
            closed.append(trade)
        elif not snapshot and high_since_entry >= _num(trade.get("target_1"), 0) and not _truthy(trade.get("target_1_booked")):
            if getattr(config, "FULL_EXIT_AT_TARGET_1", False):
                trade, portfolio = _close_trade(
                    trade,
                    "TARGET_HIT",
                    _num(trade.get("target_1"), current),
                    now,
                    portfolio,
                    "Paper quick target hit by option candle high",
                )
                closed.append(trade)
            else:
                trade, portfolio = _book_target_1(
                    trade, _num(trade.get("target_1"), current), now, portfolio
                )
                updated.append(trade)
        elif (
            not snapshot
            and not getattr(config, "DISABLE_TARGET_2", False)
            and high_since_entry >= _num(trade.get("target_2"), 0)
            and _num(trade.get("target_2"), 0) > 0
        ):
            trade, portfolio = _close_trade(
                trade,
                "TARGET2",
                _num(trade.get("target_2"), current),
                now,
                portfolio,
                "Paper Target 2 hit by option candle high",
            )
            closed.append(trade)
        else:
            updated.append(trade)
        _upsert_trade(trade)
    save_active_positions(updated)
    portfolio = recompute_portfolio(portfolio, updated)
    return updated, closed, portfolio
