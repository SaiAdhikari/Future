"""Unified trader intelligence report with validated source precedence."""

from datetime import datetime, time
from pathlib import Path
import re

import pandas as pd

from entry_optimizer.premium_decision import apply_premium_decisions
from option_engine.journey import enrich_journey
from option_engine.trade_tracker import load_trade_state
from reports.table_formatter import short_text, write_table


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = PROJECT_ROOT / "output" / "live"
TEXT_FILE = LIVE_DIR / "INTELLIGENCE.txt"
CSV_FILE = LIVE_DIR / "INTELLIGENCE.csv"

SOURCE_MAX_AGE_MINUTES = 10
SOURCE_SYNC_TOLERANCE_SECONDS = 15
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)

ACTIONABLE_DECISIONS = {
    "BUY NOW",
    "WAIT FOR PULLBACK",
    "WAIT FOR BREAKOUT",
}
WAIT_DECISIONS = {"WAIT FOR PULLBACK", "WAIT FOR BREAKOUT", "WATCH"}
OPEN_TRADE_STATUSES = {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}
CLOSED_TRADE_STATUSES = {"SL HIT", "TARGET 2 HIT", "EXPIRED", "CLOSED", "INVALIDATED"}

CSV_COLUMNS = (
    "Section", "Rank", "Stock/Index", "Asset Type", "Sector",
    "Signal Stage", "Action", "Trade", "Option", "Premium",
    "Ideal Entry", "Stop Loss", "Target 1", "Entry Quality",
    "Quick Target 1", "Quick Target 2", "RR Ideal", "Final Decision",
    "Lifecycle Stage", "Trade Quality", "Expected Next Stage",
    "Reason", "Trigger", "Signal Time", "Entry Time", "Movement Outlook",
    "Movement Alignment",
)
QUICK_T1_PCT = 6.0
QUICK_T2_PCT = 7.0


def _now_ist(now=None):
    return (now or datetime.now()).replace(tzinfo=None)


def _market_open(now):
    return now.weekday() < 5 and MARKET_OPEN <= now.time() <= MARKET_CLOSE


def _read_csv(path):
    try:
        return pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError, OSError, UnicodeError):
        return pd.DataFrame()


def _value(row, *names, default="-"):
    for name in names:
        value = row.get(name, "")
        if value is not None and not pd.isna(value) and str(value).strip() not in (
            "", "nan", "<NA>", "None",
        ):
            return value
    return default


def _upper(value):
    return str(value or "").strip().upper()


def _bool(value):
    if value is None or pd.isna(value):
        return False
    if isinstance(value, str):
        return value.strip().upper() in {"TRUE", "1", "YES"}
    return bool(value)


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def _quick_targets(row):
    entry = _number(_value(row, "Option Entry", "Entry", default=0), 0)
    if entry <= 0:
        entry = _number(_premium(row), 0)
    if entry <= 0:
        return "-", "-"
    return round(entry * (1 + QUICK_T1_PCT / 100), 2), round(entry * (1 + QUICK_T2_PCT / 100), 2)


def _timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime().replace(tzinfo=None)


def _file_check(name, path, now, scanner_time=None):
    if not path.exists():
        return {"Source": name, "Status": "REJECTED", "Time": "-", "Reason": "Missing file"}

    modified = datetime.fromtimestamp(path.stat().st_mtime)
    status = "VALID"
    reason = "Current run"
    if modified > now.replace(microsecond=0) and (modified - now).total_seconds() > 120:
        status, reason = "REJECTED", "File timestamp is in the future"
    elif modified.date() != now.date():
        status, reason = "REJECTED", "File is from another trading day"
    elif scanner_time is not None and modified.timestamp() + SOURCE_SYNC_TOLERANCE_SECONDS < scanner_time:
        status, reason = "REJECTED", "Older than scanner.csv; rerun required"
    elif _market_open(now) and (now - modified).total_seconds() > SOURCE_MAX_AGE_MINUTES * 60:
        status, reason = "REJECTED", f"Older than {SOURCE_MAX_AGE_MINUTES} minutes"

    return {
        "Source": name,
        "Status": status,
        "Time": modified.strftime("%Y-%m-%d %H:%M:%S"),
        "Reason": reason,
    }


def _source_checks(live_dir, now):
    project_root = live_dir.parents[1]
    paths = {
        "scanner.csv": live_dir / "scanner.csv",
        "index_summary.csv": live_dir / "index_summary.csv",
        "market_summary.txt": live_dir / "market_summary.txt",
        "sector_summary.txt": live_dir / "sector_summary.txt",
        "pre-momentum.csv": live_dir / "PRE_MOMENTUM.csv",
        "equity options.csv": live_dir / "options" / "equity" / "signals.csv",
        "index options.csv": live_dir / "options" / "index" / "signals.csv",
        "movement outlook.csv": project_root / "intelligence" / "state" / "movement_latest.csv",
    }
    scanner_time = paths["scanner.csv"].stat().st_mtime if paths["scanner.csv"].exists() else None
    checks = []
    for name, path in paths.items():
        baseline = scanner_time if name in {
            "equity options.csv", "index options.csv", "movement outlook.csv",
        } else None
        checks.append(_file_check(name, path, now, scanner_time=baseline))
    return paths, checks


def _parse_market_bias(path):
    if not path.exists():
        return "UNKNOWN"
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"Overall Market Bias:\s*([A-Z /-]+)", text)
    return match.group(1).strip() if match else "UNKNOWN"


def _parse_sectors(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) < 5 or parts[0] in {"SECTOR", "SECTOR SUMMARY"}:
            continue
        try:
            avg_rank = float(parts[1])
            avg_strength = float(parts[2])
            bullish = int(parts[3])
            bearish = int(parts[4])
        except ValueError:
            continue
        if avg_rank >= 80 and bullish > bearish:
            view = "Strong Bullish"
        elif avg_rank >= 30 and bullish > bearish:
            view = "Bullish"
        elif avg_rank <= -70 and bearish > bullish:
            view = "Strong Bearish"
        elif avg_rank <= -30 and bearish > bullish:
            view = "Weak"
        else:
            view = "Neutral"
        rows.append(
            {
                "Sector": parts[0], "Avg Rank": avg_rank,
                "Avg Strength": avg_strength, "Bullish": bullish,
                "Bearish": bearish, "View": view,
                "Bullish Stocks": parts[5] if len(parts) > 5 else "-",
                "Bearish Stocks": parts[6] if len(parts) > 6 else "-",
            }
        )
    return rows


def _validate_row_times(row, now):
    signal = _timestamp(_value(row, "premium_signal_time", "Signal Created Time", default=""))
    entry = _timestamp(_value(row, "premium_entry_time", default=""))
    updated = _timestamp(_value(row, "Last Updated Time", default=""))
    if signal is not None and signal > now:
        return False, "Signal timestamp is in the future"
    if signal is not None and entry is not None and entry < signal:
        return False, "Entry timestamp predates signal timestamp"
    if signal is not None and updated is not None and updated < signal:
        return False, "Last-updated timestamp predates signal timestamp"
    return True, "Timestamp order valid"


def _validated_options(frame, now):
    result = apply_premium_decisions(frame, now=now)
    if result.empty:
        return result
    result["Timestamp Valid"] = True
    result["Timestamp Validation"] = "Timestamp order valid"
    for index, row in result.iterrows():
        valid, reason = _validate_row_times(row, now)
        result.at[index, "Timestamp Valid"] = valid
        result.at[index, "Timestamp Validation"] = reason
        if not valid:
            result.at[index, "premium_final_decision"] = "AVOID"
            result.at[index, "premium_decision_reason"] = reason
    return result


def _validated_movement(frame, now):
    if frame.empty or "Data Time" not in frame.columns:
        return pd.DataFrame(), "Movement data time is unavailable"
    result = frame.copy()
    result["_data_time"] = pd.to_datetime(result["Data Time"], errors="coerce")
    valid = result["_data_time"].notna()
    valid &= result["_data_time"].dt.date.eq(now.date())
    valid &= result["_data_time"].le(pd.Timestamp(now) + pd.Timedelta(minutes=5))
    if _market_open(now):
        valid &= result["_data_time"].ge(
            pd.Timestamp(now) - pd.Timedelta(minutes=SOURCE_MAX_AGE_MINUTES)
        )
    omitted = int((~valid).sum())
    result = result.loc[valid].drop(columns=["_data_time"])
    if result.empty:
        return result, "Movement candles are stale or invalid"
    if omitted:
        return result, f"Current data; {omitted} stale index row(s) omitted"
    return result, "Current movement candles"


def _scanner_fallback(row):
    stage = _upper(row.get("Signal Stage"))
    if stage == "AVOID":
        decision = "AVOID"
        reason = _value(row, "Reason", default="Scanner marked AVOID")
    elif stage == "LATE ENTRY" or _bool(row.get("Is Late Entry")):
        decision = "LATE / MISSED"
        reason = _value(row, "Reason", default="Scanner marked late entry")
    elif stage.startswith("CONFIRMED"):
        decision = "AVOID"
        reason = "Confirmed scanner signal has no current selected option contract."
    else:
        decision = "WATCH"
        reason = "No current selected option contract; keep as scanner watch only."
    return {
        "Asset Type": "STOCK", "Stock": row.get("Stock", "-"),
        "Sector": row.get("Sector", "-"), "Signal Stage": stage or "WATCH",
        "Action": row.get("Action", "WATCH"), "Stock Trend": row.get("Trend", "-"),
        "Option Symbol": "-", "CE/PE": "-", "LTP": "-",
        "premium_current": "-", "premium_ideal_entry_zone": "-",
        "premium_entry_status": "DATA UNAVAILABLE", "premium_entry_quality": "-",
        "rr_ideal": "-", "Option SL": "-", "Option Target 1": "-",
        "premium_final_decision": decision, "premium_decision_reason": reason,
        "premium_entry_trigger": "-", "Signal Score": row.get("Opportunity Score", 0),
        "premium_signal_time": row.get("Signal Created Time", "-"),
        "premium_entry_time": "-", "Timestamp Valid": True,
    }


def _merge_stock_rows(scanner, options):
    stock_options = options[
        options.get("Asset Type", pd.Series("", index=options.index)).astype(str).str.upper().eq("STOCK")
    ].copy() if not options.empty else pd.DataFrame()
    scanner_map = {
        str(row.get("Stock", "")).upper(): row
        for _, row in scanner.iterrows()
    }
    records = []
    seen = set()
    for _, row in stock_options.iterrows():
        record = row.to_dict()
        stock = str(record.get("Stock", "")).upper()
        source = scanner_map.get(stock)
        if source is not None:
            record["Stock Trend"] = source.get("Trend", record.get("Stock Trend", "-"))
            record["Sector"] = source.get("Sector", record.get("Sector", "-"))
        records.append(record)
        seen.add(stock)
    for _, row in scanner.iterrows():
        stock = str(row.get("Stock", "")).upper()
        if stock not in seen:
            records.append(_scanner_fallback(row))
    return pd.DataFrame(records)


def _decision(row):
    return _upper(row.get("premium_final_decision")) or "DATA UNAVAILABLE"


def _trade(row):
    option_type = _upper(_value(row, "CE/PE", "Option Type", default=""))
    return f"BUY {option_type}" if option_type in {"CE", "PE"} else "-"


def _option(row):
    return _value(row, "Option Symbol", "Suggested Option")


def _premium(row):
    return _value(row, "premium_current", "LTP")


def _score(row):
    return _number(_value(row, "Signal Score", "Option Signal Score", default=0))


def _movement_map(movement):
    if movement.empty:
        return {}
    return {
        str(row.get("Index", "")).upper(): row
        for _, row in movement.iterrows()
    }


def _movement_index(row):
    asset_type = _upper(row.get("Asset Type"))
    stock = _upper(row.get("Stock"))
    if asset_type == "INDEX" and stock in {"NIFTY", "BANKNIFTY"}:
        return stock
    return "BANKNIFTY" if _upper(row.get("Sector")) == "BANKING" else "NIFTY"


def _movement_context(row, movement_by_index):
    movement = movement_by_index.get(_movement_index(row))
    if movement is None:
        return "UNAVAILABLE", "UNAVAILABLE"
    outlook = _upper(movement.get("Outlook")) or "UNAVAILABLE"
    confirmation = _upper(movement.get("Confirmation"))
    expansion_strength, _, _ = _movement_expansion_read(movement)
    action = _upper(_value(row, "Action", "Stock Action", default=""))
    expected = "BULLISH" if action == "BUY" else "BEARISH" if action == "SELL" else ""
    if outlook not in {"BULLISH", "BEARISH"}:
        alignment = "NEUTRAL" if outlook in {"SIDEWAYS", "CONFLICTED"} else "UNAVAILABLE"
    elif confirmation != "CONFIRMED" and expansion_strength not in {"HIGH", "MODERATE"}:
        alignment = "UNCONFIRMED"
    elif expected == outlook:
        alignment = "ALIGNED"
    elif expected:
        alignment = "CONFLICT"
    else:
        alignment = "NEUTRAL"
    label = f"{outlook} ({confirmation or 'UNAVAILABLE'})"
    return label, alignment


def _add_movement_context(frame, movement):
    if frame.empty:
        return frame
    result = frame.copy()
    lookup = _movement_map(movement)
    contexts = [
        _movement_context(row, lookup)
        for _, row in result.iterrows()
    ]
    result["Movement Outlook"] = [item[0] for item in contexts]
    result["Movement Alignment"] = [item[1] for item in contexts]
    return result


def _best_style(data_valid, market_bias, options, sectors, movement=None):
    if not data_valid:
        return "Sideways / Avoid"
    movement = movement if movement is not None else pd.DataFrame()
    if not movement.empty:
        directional = movement[
            movement.get("Outlook", pd.Series("", index=movement.index)).astype(str).str.upper().isin({"BULLISH", "BEARISH"})
        ]
        strong = [
            row for _, row in directional.iterrows()
            if _movement_expansion_read(row)[0] in {"HIGH", "MODERATE"}
        ]
        if strong:
            return "Index Trend Trade"
    index_rows = options[
        options.get("Asset Type", pd.Series("", index=options.index)).astype(str).str.upper().eq("INDEX")
    ] if not options.empty else pd.DataFrame()
    stock_rows = options[
        options.get("Asset Type", pd.Series("", index=options.index)).astype(str).str.upper().eq("STOCK")
    ] if not options.empty else pd.DataFrame()
    index_decisions = {_decision(row) for _, row in index_rows.iterrows()}
    stock_decisions = {_decision(row) for _, row in stock_rows.iterrows()}
    if "BUY NOW" in index_decisions:
        return "Index Trend Trade"
    if index_decisions & {"WAIT FOR PULLBACK", "WAIT FOR BREAKOUT"}:
        return "Option Pullback Entry"
    if "BUY NOW" in stock_decisions:
        return "Stock Momentum Trade"
    if stock_decisions & {"WAIT FOR PULLBACK", "WAIT FOR BREAKOUT"}:
        return "Option Pullback Entry"
    if market_bias == "SIDEWAYS" and any(row["View"] in {"Strong Bullish", "Strong Bearish"} for row in sectors):
        return "Sector Rotation Trade"
    return "Sideways / Avoid"


def _movement_expansion_read(row):
    outlook = _upper(row.get("Outlook")) or "UNAVAILABLE"
    evidence = _upper(row.get("Evidence"))
    confirmation = _upper(row.get("Confirmation"))
    score = abs(_number(row.get("Movement Score"), 0))
    if outlook not in {"BULLISH", "BEARISH"}:
        return "LOW", "NO DIRECTION", "Wait; no clean index expansion."
    if evidence == "HIGH" and score >= 60:
        strength = "HIGH"
    elif evidence in {"HIGH", "MODERATE"} and score >= 35:
        strength = "MODERATE"
    else:
        strength = "LOW"
    side = "PE BUYING" if outlook == "BEARISH" else "CE BUYING"
    if confirmation == "CONFIRMED":
        view = f"{outlook} EXPANSION CONFIRMED"
    elif strength in {"HIGH", "MODERATE"}:
        view = f"{outlook} EXPANSION BUILDING"
    else:
        view = f"{outlook} LEAN ONLY"
    action = (
        f"Prefer {side}; use premium entry/locked momentum"
        if strength in {"HIGH", "MODERATE"}
        else "Do not force index trade"
    )
    return strength, view, action


def _sector_expansion_summary(sectors, outlook):
    if not sectors:
        return "-"
    strong_bearish = [row["Sector"] for row in sectors if row.get("View") == "Strong Bearish"]
    strong_bullish = [row["Sector"] for row in sectors if row.get("View") == "Strong Bullish"]
    bearish = [row["Sector"] for row in sectors if "Bearish" in str(row.get("View")) or row.get("View") == "Weak"]
    bullish = [row["Sector"] for row in sectors if "Bullish" in str(row.get("View"))]
    if outlook == "BEARISH":
        return f"{len(bearish)} weak sectors; strong: {', '.join(strong_bearish[:4]) or '-'}"
    if outlook == "BULLISH":
        return f"{len(bullish)} bullish sectors; strong: {', '.join(strong_bullish[:4]) or '-'}"
    return "-"


def _actionable_rows(options, data_valid):
    if not data_valid or options.empty:
        return pd.DataFrame()
    allowed = options[options["premium_final_decision"].astype(str).str.upper().isin(ACTIONABLE_DECISIONS)].copy()
    if allowed.empty:
        return allowed
    priorities = {"BUY NOW": 3, "WAIT FOR BREAKOUT": 2, "WAIT FOR PULLBACK": 1}
    allowed["_priority"] = allowed["premium_final_decision"].map(priorities).fillna(0)
    alignment_priorities = {"ALIGNED": 2, "UNCONFIRMED": 1, "NEUTRAL": 1, "UNAVAILABLE": 1, "CONFLICT": 0}
    allowed["_alignment"] = allowed.get(
        "Movement Alignment", pd.Series("UNAVAILABLE", index=allowed.index)
    ).map(alignment_priorities).fillna(1)
    allowed["_score"] = allowed.apply(_score, axis=1)
    ranked = allowed.sort_values(
        ["_priority", "_alignment", "_score"], ascending=False
    ).reset_index(drop=True)
    # Give the best CE-side and PE-side candidate equal visibility when both
    # exist. This is presentation balance only; no score or signal is changed.
    selected = []
    actions = ranked.get(
        "Action", ranked.get("Stock Action", pd.Series("", index=ranked.index))
    ).astype(str).str.upper()
    for direction in ("BUY", "SELL"):
        matches = ranked.index[actions.eq(direction)].tolist()
        if matches:
            selected.append(matches[0])
    selected.extend(index for index in ranked.index if index not in selected)
    return ranked.iloc[selected[:5]].reset_index(drop=True)


def _side(row):
    action = _upper(_value(row, "Action", "Stock Action", default=""))
    option_type = _upper(_value(row, "CE/PE", "Option Type", default=""))
    if action == "BUY" or option_type == "CE":
        return "BULLISH / CE"
    if action == "SELL" or option_type == "PE":
        return "BEARISH / PE"
    return "WATCH"


def _entry_instruction(row):
    decision = _decision(row)
    if decision in ACTIONABLE_DECISIONS:
        return _upper(_value(row, "premium_entry_status", default=decision))
    if decision == "WATCH":
        return "WATCH — NOT CONFIRMED"
    return "NO NEW ENTRY"


def _entry_detail(row, field):
    return _value(row, field) if _decision(row) in ACTIONABLE_DECISIONS else "-"


def _is_today_signal(row, now):
    signal_time = _timestamp(_value(row, "Signal Created Time", "Created At", default=""))
    return bool(signal_time and signal_time.date() == now.date())


def _trade_rows(frame, statuses, now=None, include_old=False):
    if frame.empty or "Status" not in frame.columns:
        return pd.DataFrame()
    matched = frame[frame["Status"].fillna("").astype(str).str.upper().isin(statuses)].copy()
    if now is None:
        return matched
    if include_old:
        old_open = frame[
            frame["Status"].fillna("").astype(str).str.upper().isin(OPEN_TRADE_STATUSES)
            & ~frame.apply(lambda row: _is_today_signal(row, now), axis=1)
        ].copy()
        combined = pd.concat([matched, old_open], ignore_index=True, sort=False)
        if "Trade ID" in combined.columns:
            combined = combined.drop_duplicates(subset=["Trade ID"], keep="last")
        return combined
    return matched[matched.apply(lambda row: _is_today_signal(row, now), axis=1)].copy()


def _tracked_table_rows(frame, now=None):
    now = now or datetime.now()
    for _, row in frame.iterrows():
        status = _value(row, "Status")
        if _upper(status) in OPEN_TRADE_STATUSES and not _is_today_signal(row, now):
            status = "EXPIRED / OLD TRADE"
        yield (
            _value(row, "Stock"), _value(row, "Option Symbol"),
            _value(row, "Stock Action"), _value(row, "Signal Created Time"),
            _value(row, "Entry"), _value(row, "SL"), _value(row, "Target"),
            _value(row, "Target 2"), _value(row, "Current LTP"),
            _value(row, "Current P&L %"), status,
            _value(row, "Journey Status"), _value(row, "Fresh Entry Possible"),
        )


def _alignment_text(row):
    return {
        "ALIGNED": "SUPPORTS TRADE",
        "CONFLICT": "OPPOSES TRADE",
        "NEUTRAL": "NO INDEX EDGE",
        "UNCONFIRMED": "NOT CONFIRMED",
        "UNAVAILABLE": "NO DATA",
    }.get(_upper(row.get("Movement Alignment")), "NO DATA")


def _movement_read(row):
    outlook = _upper(row.get("Outlook")) or "UNAVAILABLE"
    confirmation = _upper(row.get("Confirmation"))
    strength, view, action = _movement_expansion_read(row)
    evidence = _upper(row.get("Evidence"))
    confidence = (
        "HIGH" if confirmation == "CONFIRMED" and evidence == "HIGH"
        else "MODERATE" if confirmation == "CONFIRMED"
        else strength if strength in {"HIGH", "MODERATE"}
        else "LOW"
    )
    if strength in {"HIGH", "MODERATE"}:
        meaning = action
    elif confirmation == "CONFIRMED" and outlook == "BULLISH":
        meaning = "CE bias; use premium entry section"
    elif confirmation == "CONFIRMED" and outlook == "BEARISH":
        meaning = "PE bias; use premium entry section"
    elif outlook == "SIDEWAYS":
        meaning = "Avoid index trend trade; prefer stock-specific setups"
    elif outlook == "CONFLICTED":
        meaning = "Wait; constituents and index do not agree"
    else:
        meaning = "No reliable near-term index edge"
    return outlook, confidence, meaning


def _csv_record(row, section, rank="-"):
    quick_t1, quick_t2 = _quick_targets(row)
    return {
        "Section": section, "Rank": rank,
        "Stock/Index": _value(row, "Stock"),
        "Asset Type": _value(row, "Asset Type"), "Sector": _value(row, "Sector"),
        "Signal Stage": _value(row, "Signal Stage", "Signal Type"),
        "Action": _value(row, "Action", "Stock Action"), "Trade": _trade(row),
        "Option": _option(row), "Premium": _premium(row),
        "Ideal Entry": _value(row, "premium_ideal_entry_zone"),
        "Stop Loss": _value(row, "Option SL", "SL"),
        "Target 1": _value(row, "Option Target 1", "Target"),
        "Entry Quality": _value(row, "premium_entry_quality"),
        "Quick Target 1": quick_t1,
        "Quick Target 2": quick_t2,
        "RR Ideal": _value(row, "rr_ideal"), "Final Decision": _decision(row),
        "Lifecycle Stage": _value(row, "signal_lifecycle_stage"),
        "Trade Quality": _value(row, "signal_trade_quality"),
        "Expected Next Stage": _value(row, "signal_expected_next_stage"),
        "Reason": _value(row, "premium_decision_reason"),
        "Trigger": _value(row, "premium_entry_trigger", "Trade Trigger"),
        "Signal Time": _value(row, "premium_signal_time", "Signal Created Time"),
        "Entry Time": _value(row, "premium_entry_time"),
        "Movement Outlook": _value(row, "Movement Outlook"),
        "Movement Alignment": _value(row, "Movement Alignment"),
    }


def _csv_record_from_radar(row, section, rank="-"):
    final_decision = _upper(_value(row, "Current Final Action", "Final Action", default="WATCH"))
    original_decision = _upper(_value(row, "Original Final Action", default=""))
    if final_decision.startswith("MARKET CLOSED") and original_decision:
        final_decision = final_decision
    option = _value(row, "Current Option", "Original Option", "Option")
    premium = _value(row, "Current Premium", "Original Premium", "Premium")
    ideal = _value(row, "Current Ideal Entry", "Original Ideal Entry", "Ideal Entry")
    quick_t1 = _value(row, "Current Quick T1", "Original Quick T1", "Quick T1")
    quick_t2 = _value(row, "Current Quick T2", "Original Quick T2", "Quick T2")
    direction = _upper(_value(row, "Direction", default=""))
    return {
        "Section": section, "Rank": rank,
        "Stock/Index": _value(row, "Stock"), "Asset Type": "STOCK",
        "Sector": _value(row, "Sector"),
        "Signal Stage": _value(row, "Current Signal Stage", "Original Signal Stage", "Signal Stage"),
        "Action": direction if direction in {"BUY", "SELL"} else "-",
        "Trade": "BUY CE" if direction == "BUY" else "BUY PE" if direction == "SELL" else "-",
        "Option": option, "Premium": premium, "Ideal Entry": ideal,
        "Stop Loss": "-", "Target 1": quick_t1, "Entry Quality": _value(row, "Current Trade Quality", "Trade Quality"),
        "Quick Target 1": quick_t1, "Quick Target 2": quick_t2,
        "RR Ideal": "-", "Final Decision": final_decision,
        "Lifecycle Stage": _value(row, "Current Stage", "Current Stage"),
        "Trade Quality": _value(row, "Current Trade Quality", "Trade Quality"),
        "Expected Next Stage": _value(row, "Current Expected Next Stage", "Expected Next Stage"),
        "Reason": _value(row, "Journey Note", "Trader Note", "Evidence"),
        "Trigger": _value(row, "Trigger Level"),
        "Signal Time": _value(row, "Momentum Created Time", "Signal Time"),
        "Entry Time": "-",
        "Movement Outlook": "-",
        "Movement Alignment": "-",
    }


def write_intelligence_report(live_dir=LIVE_DIR, now=None, announce=True):
    """Create one validated intelligence view from scanner, options, and movement evidence."""

    live_dir = Path(live_dir)
    now = _now_ist(now)
    text_file = live_dir / "INTELLIGENCE.txt"
    csv_file = live_dir / "INTELLIGENCE.csv"
    paths, checks = _source_checks(live_dir, now)
    check_map = {check["Source"]: check for check in checks}
    required_sources = {
        "scanner.csv", "index_summary.csv", "market_summary.txt",
        "sector_summary.txt", "equity options.csv", "index options.csv",
    }
    rejected = [
        check for check in checks
        if check["Source"] in required_sources and check["Status"] != "VALID"
    ]
    data_valid = not rejected

    scanner = _read_csv(paths["scanner.csv"]) if check_map["scanner.csv"]["Status"] == "VALID" else pd.DataFrame()
    indexes = _read_csv(paths["index_summary.csv"]) if check_map["index_summary.csv"]["Status"] == "VALID" else pd.DataFrame()
    sectors = _parse_sectors(paths["sector_summary.txt"]) if check_map["sector_summary.txt"]["Status"] == "VALID" else []
    option_checks_valid = (
        check_map["equity options.csv"]["Status"] == "VALID"
        and check_map["index options.csv"]["Status"] == "VALID"
    )
    if option_checks_valid:
        option_frames = [
            frame for frame in (
                _read_csv(paths["equity options.csv"]),
                _read_csv(paths["index options.csv"]),
            )
            if not frame.empty
        ]
        options = (
            pd.concat(option_frames, ignore_index=True, sort=False)
            if option_frames else pd.DataFrame()
        )
        options = _validated_options(options, now)
    else:
        options = pd.DataFrame()

    market_bias = (
        _parse_market_bias(paths["market_summary.txt"])
        if check_map["market_summary.txt"]["Status"] == "VALID"
        else "UNKNOWN"
    )
    movement = pd.DataFrame()
    if check_map["movement outlook.csv"]["Status"] == "VALID":
        movement, movement_reason = _validated_movement(
            _read_csv(paths["movement outlook.csv"]), now
        )
        check_map["movement outlook.csv"]["Reason"] = movement_reason
        if movement.empty:
            check_map["movement outlook.csv"]["Status"] = "REJECTED"
    stock_rows = _merge_stock_rows(scanner, options) if not scanner.empty else pd.DataFrame()
    radar = (
        _read_csv(paths["pre-momentum.csv"])
        if check_map["pre-momentum.csv"]["Status"] == "VALID"
        else pd.DataFrame()
    )
    index_rows = options[
        options.get("Asset Type", pd.Series("", index=options.index)).astype(str).str.upper().eq("INDEX")
    ].copy() if not options.empty else pd.DataFrame()
    options = _add_movement_context(options, movement)
    stock_rows = _add_movement_context(stock_rows, movement)
    index_rows = _add_movement_context(index_rows, movement)
    actionable = _actionable_rows(options, data_valid)
    waitlist = options[
        options["premium_final_decision"].astype(str).str.upper().isin(WAIT_DECISIONS)
    ].copy() if not options.empty else pd.DataFrame()
    avoid = options[
        ~options["premium_final_decision"].astype(str).str.upper().isin(ACTIONABLE_DECISIONS | {"WATCH"})
    ].copy() if not options.empty else pd.DataFrame()
    try:
        trades = enrich_journey(load_trade_state())
    except Exception:
        trades = pd.DataFrame()
    active_trades = _trade_rows(trades, OPEN_TRADE_STATUSES, now=now)
    closed_trades = _trade_rows(
        trades, CLOSED_TRADE_STATUSES, now=now, include_old=True
    )

    best_style = _best_style(data_valid, market_bias, options, sectors, movement=movement)
    index_map = {
        str(row.get("Index", "")).upper(): row
        for _, row in indexes.iterrows()
    }

    text_file.parent.mkdir(parents=True, exist_ok=True)
    with text_file.open("w", encoding="utf-8") as file:
        data_label = (
            "VALID" if data_valid and _market_open(now)
            else "VALID — MARKET CLOSED REVIEW" if data_valid
            else "REJECTED — NO FRESH TRADE DECISIONS"
        )
        file.write("TRADING ASSISTANT — INTELLIGENCE\n")
        file.write("=" * 110 + "\n")
        file.write(f"Generated: {now.strftime('%Y-%m-%d %H:%M:%S')}\n")
        file.write(f"Data Status: {data_label}\n\n")

        nifty = index_map.get("NIFTY", {})
        bank = index_map.get("BANKNIFTY", {})

        file.write("MARKET EXPANSION ALERT — INDEX MOMENTUM\n")
        file.write(
            "This is the early market-wide read. It highlights broad CE/PE pressure before/while momentum expands.\n\n"
        )
        write_table(
            file,
            ((_value(row, "Index"), _value(row, "Outlook"),
              _movement_expansion_read(row)[0],
              _movement_expansion_read(row)[1],
              f"{_value(row, 'Breadth Up')}/{_value(row, 'Breadth Down')}",
              short_text(_value(row, "OI View"), 28),
              _sector_expansion_summary(sectors, _upper(row.get("Outlook"))),
              _movement_expansion_read(row)[2],
              _value(row, "Data Time"))
             for _, row in movement.iterrows()),
            ("Index", "Direction", "Strength", "Next 20–30 Min View",
             "Breadth Up/Down", "OI Pressure", "Sector Pressure",
             "Trader Action", "Data Time"),
        )

        file.write("1. TOP 5 ACTIONABLE IDEAS — START HERE\n")
        file.write("FINAL ACTION is the instruction. BUY NOW means enter only near the shown premium zone.\n\n")
        write_table(
            file,
            ((rank, _value(row, "Stock"), _side(row), _decision(row),
              _value(row, "signal_lifecycle_stage"),
              _value(row, "signal_trade_quality"),
              _value(row, "signal_expected_next_stage"),
              _option(row), _premium(row), _value(row, "premium_ideal_entry_zone"),
              _value(row, "Option SL", "SL"), *_quick_targets(row),
              _alignment_text(row),
              short_text(_value(row, "premium_decision_reason"), 58))
             for rank, (_, row) in enumerate(actionable.iterrows(), 1)),
            ("Rank", "Stock/Index", "Side", "FINAL ACTION", "Lifecycle",
             "Quality", "Next Stage", "Option", "Premium", "Ideal Entry",
             "SL", "Quick T1", "Quick T2", "Market Support", "Why"),
        )
        file.write("PRE-MOMENTUM WATCH — PREPARE BEFORE FULL MOVE\n")
        if radar.empty:
            radar_visible = radar
        else:
            radar_visible = radar[
                radar.get("Radar Status", pd.Series("", index=radar.index)).astype(str).str.upper().isin(
                    {
                        "BUY NOW", "CONTINUATION BUY", "CONTINUATION SELL",
                        "FRESH BREAKOUT", "READY TO BREAKOUT",
                        "READY TO TRIGGER", "WAIT FOR RETEST",
                    }
                )
            ].head(8)
        write_table(
            file,
            ((_value(row, "Stock"), _value(row, "Direction"),
              _value(row, "Radar Status"), _value(row, "Final Action"),
              _value(row, "Option"), _value(row, "Premium"),
              _value(row, "Ideal Entry"), _value(row, "Pressure Score"),
              short_text(_value(row, "Trader Note", "Evidence"), 58))
             for _, row in radar_visible.iterrows()),
            ("Stock", "Side", "Radar", "Final Action", "Option", "Premium",
             "Ideal Entry", "Pressure", "Why"),
        )
        file.write("LOCKED MOMENTUM — ORIGINAL SIGNALS DO NOT CHANGE\n")
        locked_radar = radar.iloc[0:0] if radar.empty else radar[
            radar.get("Momentum ID", pd.Series("", index=radar.index)).astype(str).ne("")
        ].head(12)
        write_table(
            file,
            ((_value(row, "Stock"), _value(row, "Direction"),
              _value(row, "Original Radar Status", "Radar Status"),
              _value(row, "Original Final Action", "Final Action"),
              _value(row, "Momentum Created Time", "Signal Time"),
              _value(row, "Original Option", "Option"),
              _value(row, "Original Premium", "Premium"),
              _value(row, "Current Premium", "Premium"),
              _value(row, "Momentum Status"),
              short_text(_value(row, "Journey Note", "Trader Note"), 58))
             for _, row in locked_radar.iterrows()),
            ("Stock", "Side", "Original Momentum", "Original Action",
             "Signal Time", "Option", "Orig Premium", "Current Premium",
             "Status", "Journey"),
        )
        file.write("PRE-MOMENTUM BLOCKED — PRESSURE EXISTS BUT NOT ACTIONABLE\n")
        blocked_radar = radar.iloc[0:0] if radar.empty else radar[
            radar.get("Radar Status", pd.Series("", index=radar.index)).astype(str).str.upper().eq(
                "BLOCKED BY OPTION GATE"
            )
        ].head(8)
        write_table(
            file,
            ((_value(row, "Stock"), _value(row, "Direction"),
              _value(row, "Radar Status"), _value(row, "Final Action"),
              _value(row, "Option"), _value(row, "Premium"),
              _value(row, "Pressure Score"),
              short_text(_value(row, "Trader Note", "Evidence"), 64))
             for _, row in blocked_radar.iterrows()),
            ("Stock", "Side", "Radar", "Final Action", "Option", "Premium",
             "Pressure", "Why Blocked"),
        )

        file.write("2. ACTIVE TRACKED TRADES — DO NOT TREAT AS FRESH\n")
        write_table(
            file,
            _tracked_table_rows(active_trades, now),
            ("Stock", "Option", "Action", "Signal Time", "Entry", "SL",
             "T1", "T2", "Current", "P&L %", "Status", "Journey", "Fresh?"),
        )

        file.write("3. CLOSED / EXPIRED SIGNALS\n")
        write_table(
            file,
            _tracked_table_rows(closed_trades, now),
            ("Stock", "Option", "Action", "Signal Time", "Entry", "SL",
             "T1", "T2", "Current", "P&L %", "Status", "Journey", "Fresh?"),
        )

        file.write("4. MARKET SNAPSHOT\n")
        write_table(
            file,
            ((market_bias, _value(nifty, "Change"), _value(nifty, "Trend"),
              _value(bank, "Change"), _value(bank, "Trend"), best_style),),
            ("Market Bias", "NIFTY Change", "NIFTY Trend", "BANKNIFTY Change", "BANKNIFTY Trend", "Best Style"),
        )

        file.write("5. SECTOR STRENGTH — BULLISH AND BEARISH\n")
        write_table(
            file,
            ((rank, row["Sector"], row["Avg Rank"], row["Avg Strength"],
              row["Bullish"], row["Bearish"], row["View"],
              row.get("Bullish Stocks", "-"), row.get("Bearish Stocks", "-"))
             for rank, row in enumerate(sectors, 1)),
            ("Rank", "Sector", "Avg Rank", "Avg Strength", "Bullish", "Bearish",
             "View", "Bullish Stocks", "Bearish Stocks"),
        )

        file.write("6. NEAR-TERM INDEX GUIDE — NEXT 20–30 MINUTES\n")
        file.write("Purpose: confirms CE/PE market support only. It is not an entry signal; premium entry decides when to buy.\n\n")
        write_table(
            file,
            ((_value(row, "Index"), *_movement_read(row)[:2],
              f"{_value(row, 'Breadth Up')}/{_value(row, 'Breadth Down')}",
              short_text(_value(row, "OI View"), 30),
              _movement_read(row)[2], _value(row, "Data Time"))
             for _, row in movement.iterrows()),
            ("Index", "Near-Term Read", "Confidence", "Breadth Up/Down",
             "OI Support", "Trader Meaning", "Data Time"),
        )

        file.write("7. INDEX OPTION OUTLOOK\n")
        write_table(
            file,
            ((_value(row, "Stock"), _side(row), _decision(row), _option(row),
              _premium(row), _entry_instruction(row),
              _entry_detail(row, "premium_ideal_entry_zone"),
              _alignment_text(row),
              short_text(_value(row, "premium_decision_reason"), 58))
             for _, row in index_rows.iterrows()),
            ("Index", "Side", "FINAL ACTION", "Option", "Premium",
             "Entry Instruction", "Ideal Entry", "Market Support", "Why"),
        )

        file.write("8. STOCK TRADE INTELLIGENCE\n")
        file.write("Read left to right: FINAL ACTION first; stage and market support only explain it.\n\n")
        visible_stocks = stock_rows[
            ~stock_rows["Signal Stage"].astype(str).str.upper().eq("AVOID")
        ] if not stock_rows.empty else stock_rows
        write_table(
            file,
            ((_decision(row), _value(row, "Stock"), _value(row, "Sector"),
              _side(row), _value(row, "Signal Stage", "Signal Type"),
              _value(row, "signal_lifecycle_stage"),
              _value(row, "signal_trade_quality"),
              _value(row, "signal_expected_next_stage"),
              _option(row), _premium(row), _entry_instruction(row),
              _entry_detail(row, "premium_ideal_entry_zone"),
              _entry_detail(row, "rr_ideal"), _alignment_text(row),
              short_text(_value(row, "premium_decision_reason"), 55))
             for _, row in visible_stocks.iterrows()),
            ("FINAL ACTION", "Stock", "Sector", "Side", "Setup Stage",
             "Lifecycle", "Quality", "Next Stage", "Option", "Premium",
             "Entry Instruction", "Ideal Entry", "RR", "Market Support", "Why"),
        )

        file.write("9. WAITLIST\n")
        write_table(
            file,
            ((_value(row, "Stock"), _option(row), short_text(_value(row, "premium_decision_reason"), 58),
              _value(row, "premium_ideal_entry_zone"), _premium(row),
              _value(row, "premium_entry_trigger", "Trade Trigger")) for _, row in waitlist.iterrows()),
            ("Stock", "Option", "Why Waiting", "Ideal Entry", "Current Premium", "Trigger"),
        )

        file.write("10. AVOID / LATE ENTRIES\n")
        write_table(
            file,
            ((_value(row, "Stock"), _decision(row), _premium(row),
              _value(row, "premium_ideal_entry_zone"),
              short_text(_value(row, "premium_decision_reason", "Timestamp Validation"), 70))
             for _, row in avoid.iterrows()),
            ("Stock", "Reason", "Current Premium", "Ideal Entry", "Note"),
        )

        file.write("11. DATA FRESHNESS — CHECK ONLY IF SOMETHING LOOKS WRONG\n")
        write_table(
            file,
            ((check["Source"], check["Status"], check["Time"], check["Reason"]) for check in checks),
            ("Source", "Status", "File Time", "Reason"),
        )

    csv_records = []
    for rank, (_, row) in enumerate(actionable.iterrows(), 1):
        csv_records.append(_csv_record(row, "TOP 5 ACTIONABLE IDEAS", rank=rank))
    for _, row in waitlist.iterrows():
        csv_records.append(_csv_record(row, "WAITLIST"))

    timestamp_valid = (
        options.empty
        or options.get("Timestamp Valid", pd.Series(True, index=options.index)).fillna(False).astype(bool).all()
    )
    csv_fallback_valid = data_valid and timestamp_valid

    # Keep INTELLIGENCE.csv machine-usable even when no final BUY NOW rows
    # exist. These rows preserve the locked momentum signal time/action and let
    # execution/review distinguish visible momentum from actual fresh entries.
    if csv_fallback_valid and not radar.empty:
        radar_priority = radar[
            radar.get("Momentum ID", pd.Series("", index=radar.index)).astype(str).ne("")
            | radar.get("Radar Status", pd.Series("", index=radar.index)).astype(str).str.upper().isin(
                {"CONTINUATION BUY", "CONTINUATION SELL", "FRESH BREAKOUT", "READY TO BREAKOUT", "READY TO TRIGGER"}
            )
        ].head(12)
        for rank, (_, row) in enumerate(radar_priority.iterrows(), 1):
            csv_records.append(_csv_record_from_radar(row, "LOCKED PRE-MOMENTUM", rank=rank))

    if csv_fallback_valid and not csv_records and not stock_rows.empty:
        visible = stock_rows[
            ~stock_rows["Signal Stage"].astype(str).str.upper().eq("AVOID")
        ].head(10)
        for rank, (_, row) in enumerate(visible.iterrows(), 1):
            csv_records.append(_csv_record(row, "STOCK INTELLIGENCE", rank=rank))
    pd.DataFrame(csv_records, columns=list(CSV_COLUMNS)).to_csv(csv_file, index=False)

    if announce:
        try:
            display_path = text_file.relative_to(PROJECT_ROOT)
        except ValueError:
            display_path = text_file
        print(f"Intelligence report generated: {display_path}")
    return text_file, csv_file
