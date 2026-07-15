"""Independent CLI for all enabled custom strategies."""

import argparse
from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.session_manager import connect  # noqa: E402
from strategy_engine.engine import StrategyEngine  # noqa: E402
from strategy_engine.strategy_config import TRADING_VIEW_SYSTEM_STRATEGY  # noqa: E402
from strategy_engine.reports import (  # noqa: E402
    SIGNAL_STATUSES,
    WATCH_STATUSES,
    write_strategy_reports,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run strategy engine.")
    parser.add_argument("--only-tradingview", action="store_true", help="Run only Trading View System strategy for faster live loops.")
    args = parser.parse_args(argv)

    print("Trading Assistant Strategy Engine")
    print("Reading enabled strategy configurations...")
    try:
        connect()
        registry = [TRADING_VIEW_SYSTEM_STRATEGY] if args.only_tradingview else None
        results, errors = StrategyEngine(registry=registry).run()
        paths = write_strategy_reports(results, errors)
    except (RuntimeError, ValueError) as error:
        print(f"Strategy Engine Error: {error}")
        return 1

    signal_count = sum(result.status in SIGNAL_STATUSES for result in results)
    watch_count = sum(result.status in WATCH_STATUSES for result in results)
    print(f"Confirmed strategy signals: {signal_count}")
    print(f"Strategy watchlist: {watch_count}")
    print(f"Failures / closed: {len(results) - signal_count - watch_count}")
    print(f"Strategy summary: {paths['summary']}")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

