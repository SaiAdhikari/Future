"""Entry recommendation for the selected long CE/PE premium."""

from pathlib import Path

import pandas as pd

from entry_optimizer.premium_entry_config import (
    PREMIUM_BREAKOUT_ZONE_PERCENT,
    PREMIUM_EMA8_ZONE_PERCENT,
    PREMIUM_LATE_EXTENSION_PERCENT,
    PREMIUM_QUALITY_THRESHOLDS,
    PREMIUM_RESISTANCE_NEAR_PERCENT,
    PREMIUM_SUPPORT_RESISTANCE_LOOKBACK,
    PREMIUM_SUPPORT_ZONE_PERCENT,
)


PREMIUM_ENTRY_STATE_FILE = Path(__file__).resolve().parent / "state" / "premium_entries.csv"
STATE_COLUMNS = (
    "Signal Key",
    "Stock",
    "Option",
    "Signal Time",
    "First Candle Time",
    "Entry Signal Time",
    "Last Candle Time",
    "Last Status",
)

PREMIUM_FIELDS = (
    "premium_current",
    "premium_ema8",
    "premium_support",
    "premium_resistance",
    "premium_ideal_entry_zone",
    "premium_entry_style",
    "premium_entry_status",
    "premium_entry_quality",
    "rr_now",
    "rr_ideal",
    "premium_entry_note",
    "premium_signal_time",
    "premium_entry_time",
    "premium_candle_time",
    "premium_entry_trigger",
)

ALLOWED_PREMIUM_ENTRY_STATUSES = {
    "BUY NOW",
    "WAIT FOR EMA8 PULLBACK",
    "WAIT NEAR PREMIUM SUPPORT",
    "WAIT FOR PREMIUM BREAKOUT",
    "LATE / CHASING",
    "DATA UNAVAILABLE",
}


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _time(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return "-" if pd.isna(parsed) else parsed.strftime("%Y-%m-%d %H:%M:%S")


def _not_before_signal(signal_time, candidate_time):
    signal = pd.to_datetime(signal_time, errors="coerce")
    candidate = pd.to_datetime(candidate_time, errors="coerce")
    if pd.isna(signal):
        return _time(candidate_time)
    if pd.isna(candidate) or candidate < signal:
        return _time(signal_time)
    return _time(candidate_time)


def _price(value):
    number = _number(value)
    if number is None:
        return "-"
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _zone_text(low, high):
    return f"{_price(low)}–{_price(high)}"


def _quality(distance):
    for threshold, stars in PREMIUM_QUALITY_THRESHOLDS:
        if distance <= threshold:
            return stars
    return "★☆☆☆☆"


def _distance_to_zone(current, low, high):
    if low <= current <= high:
        return 0.0
    nearest = low if current < low else high
    return abs(current - nearest) / current * 100 if current > 0 else 100.0


def _rr(entry, stop, target):
    if None in (entry, stop, target) or entry <= stop or target <= entry:
        return "-"
    return f"1:{(target - entry) / (entry - stop):.1f}"


def _candles_frame(candles):
    if not candles:
        return pd.DataFrame()
    frame = pd.DataFrame(candles).copy()
    required = {"date", "high", "low", "close"}
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    for column in ("high", "low", "close"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["date", "high", "low", "close"]).sort_values("date")


def _levels(frame, current):
    latest_date = frame.iloc[-1]["date"].date()
    session = frame[frame["date"].dt.date == latest_date]
    if len(session) < 3:
        return None
    closes = pd.concat(
        [session["close"].reset_index(drop=True), pd.Series([current])],
        ignore_index=True,
    )
    ema8 = float(closes.ewm(span=8, adjust=False).mean().iloc[-1])
    reference = session.iloc[:-1].tail(PREMIUM_SUPPORT_RESISTANCE_LOOKBACK)
    if reference.empty:
        reference = session.tail(PREMIUM_SUPPORT_RESISTANCE_LOOKBACK)
    support = float(reference["low"].min())
    resistance = float(reference["high"].max())
    return session, ema8, support, resistance


def _recommend(current, ema8, support, resistance):
    ema_low = ema8 * (1 - PREMIUM_EMA8_ZONE_PERCENT / 100)
    ema_high = ema8 * (1 + PREMIUM_EMA8_ZONE_PERCENT / 100)
    support_low = support
    support_high = support * (1 + PREMIUM_SUPPORT_ZONE_PERCENT / 100)
    breakout_low = resistance * 1.001
    breakout_high = resistance * (1 + PREMIUM_BREAKOUT_ZONE_PERCENT / 100)

    ema_extension = ((current - ema8) / ema8) * 100 if ema8 > 0 else 100
    support_extension = ((current - support) / support) * 100 if support > 0 else 100
    near_resistance = (
        current < resistance
        and ((resistance - current) / current) * 100 <= PREMIUM_RESISTANCE_NEAR_PERCENT
    )
    broke_resistance = current >= breakout_low

    if ema_extension > PREMIUM_LATE_EXTENSION_PERCENT and support_extension > PREMIUM_LATE_EXTENSION_PERCENT:
        trigger = "EMA8" if abs(current - ema8) <= abs(current - support) else "PREMIUM SUPPORT"
        zone = (ema_low, ema_high) if trigger == "EMA8" else (support_low, support_high)
        return (
            "LATE / CHASING", "LATE / CHASING", trigger, zone,
            "Premium is far above EMA8 and support. Do not chase; wait for a pullback.",
        )
    if near_resistance:
        return (
            "WAIT FOR PREMIUM BREAKOUT", "WAIT FOR PREMIUM BREAKOUT",
            "PREMIUM RESISTANCE", (breakout_low, breakout_high),
            "Premium is close to resistance. Wait for it to trade above the breakout zone.",
        )
    if current < min(ema_low, support_low):
        return (
            "WAIT FOR PREMIUM BREAKOUT", "WAIT FOR PREMIUM BREAKOUT",
            "EMA8 RECLAIM", (ema_low, ema_high),
            "Premium is below EMA8 and support. Wait for strength to return; do not buy a falling premium.",
        )
    if ema_low <= current <= ema_high and not broke_resistance:
        return (
            "BUY NOW", "BUY NOW", "EMA8", (ema_low, ema_high),
            "Premium is near EMA8 and is not extended.",
        )
    if support_low <= current <= support_high:
        return (
            "BUY NOW", "BUY NOW", "PREMIUM SUPPORT", (support_low, support_high),
            "Premium is trading near its recent support zone.",
        )
    if broke_resistance and current <= breakout_high and ema_extension <= PREMIUM_LATE_EXTENSION_PERCENT:
        return (
            "BUY NOW", "BUY NOW", "PREMIUM BREAKOUT", (breakout_low, breakout_high),
            "Premium has entered the breakout zone without becoming overextended.",
        )

    ema_distance = abs(current - ema8) / current * 100
    support_distance = abs(current - support) / current * 100
    if ema_distance <= support_distance:
        direction = "above" if current > ema_high else "below"
        return (
            "WAIT FOR EMA8 PULLBACK", "WAIT FOR EMA8 PULLBACK", "EMA8",
            (ema_low, ema_high),
            f"Premium is {direction} its preferred EMA8 zone. Wait for price to return to the zone.",
        )
    return (
        "WAIT NEAR PREMIUM SUPPORT", "WAIT NEAR PREMIUM SUPPORT",
        "PREMIUM SUPPORT", (support_low, support_high),
        "Premium is away from support. Wait near the support zone instead of chasing.",
    )


def _load_state():
    if not PREMIUM_ENTRY_STATE_FILE.exists():
        return pd.DataFrame(columns=list(STATE_COLUMNS))
    try:
        frame = pd.read_csv(PREMIUM_ENTRY_STATE_FILE)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=list(STATE_COLUMNS))
    for column in STATE_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    for index, row in frame.iterrows():
        stored_entry = row.get("Entry Signal Time", "")
        if stored_entry is not None and not pd.isna(stored_entry) and str(stored_entry).strip():
            frame.at[index, "Entry Signal Time"] = _not_before_signal(
                row.get("Signal Time", ""), stored_entry
            )
    return frame.loc[:, list(STATE_COLUMNS)].astype(object)


def _entry_time(stock, option, signal_time, candle_time, status, existing_entry_time=""):
    signal_time = _time(signal_time)
    key = f"{str(stock).upper()}|{str(option).upper()}|{signal_time}"
    state = _load_state()
    matches = state["Signal Key"].astype(str).eq(key)
    if matches.any():
        index = state[matches].index[-1]
        stored_entry = state.at[index, "Entry Signal Time"]
        entry_time = "" if pd.isna(stored_entry) else str(stored_entry).strip()
        if entry_time:
            entry_time = _not_before_signal(signal_time, entry_time)
    else:
        entry_time = ""
        state = pd.concat(
            [
                state,
                pd.DataFrame(
                    [{
                        "Signal Key": key,
                        "Stock": stock,
                        "Option": option,
                        "Signal Time": signal_time,
                        "First Candle Time": candle_time,
                        "Entry Signal Time": "",
                        "Last Candle Time": candle_time,
                        "Last Status": status,
                    }],
                    columns=list(STATE_COLUMNS),
                ).astype(object),
            ],
            ignore_index=True,
        )
        index = state.index[-1]
    if existing_entry_time and not pd.isna(existing_entry_time) and not entry_time:
        parsed_existing = _time(existing_entry_time)
        if parsed_existing != "-":
            entry_time = parsed_existing
    if status == "BUY NOW" and not entry_time:
        entry_time = _not_before_signal(signal_time, candle_time)
    state.at[index, "Entry Signal Time"] = entry_time
    state.at[index, "Last Candle Time"] = candle_time
    state.at[index, "Last Status"] = status
    PREMIUM_ENTRY_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state.loc[:, list(STATE_COLUMNS)].to_csv(PREMIUM_ENTRY_STATE_FILE, index=False)
    return entry_time or "-"


def _unavailable(current, signal_time, note):
    return {
        "premium_current": current,
        "premium_ema8": "-",
        "premium_support": "-",
        "premium_resistance": "-",
        "premium_ideal_entry_zone": "-",
        "premium_entry_style": "DATA UNAVAILABLE",
        "premium_entry_status": "DATA UNAVAILABLE",
        "premium_entry_quality": "★☆☆☆☆",
        "rr_now": "-",
        "rr_ideal": "-",
        "premium_entry_note": note,
        "premium_signal_time": _time(signal_time),
        "premium_entry_time": "-",
        "premium_candle_time": "-",
        "premium_entry_trigger": "-",
    }


def optimize_premium_entry(
    stock,
    option_symbol,
    current_premium,
    candles,
    signal_time,
    stop_loss,
    target,
    existing_entry_time="",
):
    """Analyze the selected CE/PE premium without changing engine decisions."""

    current = _number(current_premium)
    frame = _candles_frame(candles)
    if current is None or current <= 0:
        return _unavailable(current_premium, signal_time, "Current option premium is unavailable.")
    if frame.empty:
        return _unavailable(current, signal_time, "Option premium candles are unavailable.")
    levels = _levels(frame, current)
    if levels is None:
        return _unavailable(current, signal_time, "Not enough option premium candles yet.")

    session, ema8, support, resistance = levels
    style, status, trigger, zone, note = _recommend(
        current, ema8, support, resistance
    )
    if status not in ALLOWED_PREMIUM_ENTRY_STATUSES:
        raise ValueError(f"Unsupported premium entry status: {status}")
    zone_low, zone_high = zone
    distance = _distance_to_zone(current, zone_low, zone_high)
    ideal = (zone_low + zone_high) / 2
    candle_time = _time(session.iloc[-1]["date"])
    entry_time = _entry_time(
        stock,
        option_symbol,
        _time(signal_time),
        candle_time,
        status,
        existing_entry_time,
    )
    stop = _number(stop_loss)
    target_value = _number(target)
    return {
        "premium_current": round(current, 2),
        "premium_ema8": round(ema8, 2),
        "premium_support": round(support, 2),
        "premium_resistance": round(resistance, 2),
        "premium_ideal_entry_zone": _zone_text(zone_low, zone_high),
        "premium_entry_style": style,
        "premium_entry_status": status,
        "premium_entry_quality": _quality(distance),
        "rr_now": _rr(current, stop, target_value),
        "rr_ideal": _rr(ideal, stop, target_value),
        "premium_entry_note": note,
        "premium_signal_time": _time(signal_time),
        "premium_entry_time": entry_time,
        "premium_candle_time": candle_time,
        "premium_entry_trigger": trigger,
    }
