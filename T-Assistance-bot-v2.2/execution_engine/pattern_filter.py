"""Pre-entry candlestick context for paper execution records."""

from execution_engine import config
from execution_engine.candlestick_patterns import analyse_option_premium_candles
from execution_engine.market_data import recent_option_snapshot


EXECUTABLE_DECISIONS = {"BUY NOW", "READY", "CONTINUATION BUY", "CONTINUATION SELL"}


def _upper(value):
    return str(value or "").strip().upper()


def _should_fetch(record):
    if not getattr(config, "PATTERN_CONFIRMATION_ENABLED", False):
        return False
    if _upper(record.get("queue_status")) == "EXECUTED_PAPER":
        return False
    if _upper(record.get("final_decision")) not in EXECUTABLE_DECISIONS:
        return False
    if _upper(record.get("premium_entry_status")) not in EXECUTABLE_DECISIONS:
        return False
    option = str(record.get("option_symbol") or "").strip()
    return bool(option and option != "-")


def apply_pattern_context(record, now=None):
    """Attach pattern columns to an execution queue record.

    The pattern layer is intentionally confirm/block only. It never converts a
    watchlist row into a trade.
    """
    record.setdefault("candlestick_pattern", "-")
    record.setdefault("pattern_bias", "-")
    record.setdefault("pattern_filter", "ALLOW")
    record.setdefault("pattern_confidence", "-")
    record.setdefault("pattern_note", "-")

    if not _should_fetch(record):
        return record

    snapshot = recent_option_snapshot(record.get("option_symbol"), now=now)
    analysis = analyse_option_premium_candles((snapshot or {}).get("candles") or [])
    record["candlestick_pattern"] = analysis["pattern"]
    record["pattern_bias"] = analysis["bias"]
    record["pattern_filter"] = analysis["filter"]
    record["pattern_confidence"] = analysis["confidence"]
    record["pattern_note"] = analysis["note"]
    if (snapshot or {}).get("last_candle_time"):
        record["reason"] = (
            f"{record.get('reason', '-')}; Pattern {analysis['pattern']} "
            f"on {snapshot['last_candle_time']}: {analysis['note']}"
        )
    else:
        record["reason"] = f"{record.get('reason', '-')}; {analysis['note']}"
    return record
