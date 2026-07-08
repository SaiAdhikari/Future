"""Independent CLI for all enabled custom strategies."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.session_manager import connect  # noqa: E402
from strategy_engine.engine import StrategyEngine  # noqa: E402
from strategy_engine.reports import (  # noqa: E402
    SIGNAL_STATUSES,
    WATCH_STATUSES,
    write_strategy_reports,
)


def main():
    print("Trading Assistant Strategy Engine")
    print("Reading enabled strategy configurations...")
    try:
        connect()
        results, errors = StrategyEngine().run()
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

