"""Append-only paper execution journal."""

import pandas as pd

from execution_engine import config
from execution_engine.trade_state import read_csv, write_csv


JOURNAL_COLUMNS = (
    "timestamp", "event", "execution_id", "underlying", "option_symbol",
    "status", "signal_time", "entry_time", "delay_seconds", "exit_time",
    "exit_reason", "duration", "message",
)


def append_event(timestamp, event, trade_or_signal, message="-"):
    frame = read_csv(config.TRADE_JOURNAL_STATE, JOURNAL_COLUMNS)
    row = {
        "timestamp": timestamp,
        "event": event,
        "execution_id": trade_or_signal.get("execution_id", "-"),
        "underlying": trade_or_signal.get("underlying", "-"),
        "option_symbol": trade_or_signal.get("option_symbol", "-"),
        "status": trade_or_signal.get("status", trade_or_signal.get("queue_status", "-")),
        "signal_time": trade_or_signal.get("signal_time", trade_or_signal.get("generated_at", "-")),
        "entry_time": trade_or_signal.get("entry_time", "-"),
        "delay_seconds": trade_or_signal.get("delay_seconds", "-"),
        "exit_time": trade_or_signal.get("exit_time", "-"),
        "exit_reason": trade_or_signal.get("exit_reason", "-"),
        "duration": trade_or_signal.get("duration", "-"),
        "message": message,
    }
    frame = pd.concat([frame, pd.DataFrame([row])], ignore_index=True)
    write_csv(config.TRADE_JOURNAL_STATE, frame)
