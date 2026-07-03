"""CLI entry point for the independent Option Engine V1 add-on."""

from pathlib import Path
import sys

import pandas as pd


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from option_engine.option_loader import (  # noqa: E402
    OptionEngineInputError,
    load_index_output,
    load_scanner_output,
)
from option_engine.option_report import write_option_reports  # noqa: E402
from option_engine.option_signal import (  # noqa: E402
    build_index_option_signals,
    build_option_signals,
)
from core.report_sync import synchronize_normalized_reports  # noqa: E402
from reports.v23_report_manager import generate_v23_reports  # noqa: E402


def _combine(*frames):
    available = [frame for frame in frames if frame is not None and not frame.empty]
    if not available:
        return frames[0].iloc[0:0].copy()
    if len(available) == 1:
        return available[0].reset_index(drop=True)
    return pd.concat(available, ignore_index=True)


def main():
    print("Trading Assistant Option Engine V1.2")
    print("Reading scanner output...")

    try:
        scanner = load_scanner_output()
        indexes = load_index_output()
        stock_signals, stock_active, stock_watchlist = build_option_signals(scanner)
        index_signals, index_active, index_watchlist = build_index_option_signals(
            indexes
        )
        signals = _combine(index_signals, stock_signals)
        active = _combine(index_active, stock_active)
        watchlist = _combine(index_watchlist, stock_watchlist)
        write_option_reports(signals, active, watchlist)
        synchronize_normalized_reports()
        generate_v23_reports()
    except OptionEngineInputError as error:
        print(f"Option Engine Error: {error}")
        return 1

    print(f"Active index option trades: {len(index_active)}")
    print(f"Active stock option trades: {len(stock_active)}")
    print(f"Watchlist: {len(watchlist)}")
    print("Reports generated.")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
