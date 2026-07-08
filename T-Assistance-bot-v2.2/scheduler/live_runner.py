"""Run the full live Trading Assistant refresh loop every N minutes."""

import argparse
from datetime import datetime, time, timedelta
from pathlib import Path
import subprocess
import sys
import time as sleep_time


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INTERVAL_MINUTES = 10
MARKET_STOP = time(15, 35)


def _run_command(args):
    started = datetime.now()
    label = " ".join(args)
    print(f"{started.strftime('%H:%M:%S')} Running: {label}")
    completed = subprocess.run(
        [sys.executable, *args],
        cwd=PROJECT_ROOT,
        text=True,
    )
    ended = datetime.now()
    status = "OK" if completed.returncode == 0 else f"FAILED ({completed.returncode})"
    print(f"{ended.strftime('%H:%M:%S')} {status}: {label}")
    return completed.returncode


def _run_cycle(include_strategies=True, include_performance=True, include_execution=True):
    commands = [
        ["start.py"],
        ["option_engine/run.py"],
    ]
    if include_strategies:
        commands.append(["strategy_engine/run.py"])
    commands.append(["future_predictor/run.py"])
    if include_execution:
        commands.append(["execution_engine/run.py"])
    if include_performance:
        commands.append(["performance_review/run.py"])

    failures = 0
    for command in commands:
        failures += 1 if _run_command(command) else 0
    return failures


def _seconds_until(next_run):
    return max(0, (next_run - datetime.now()).total_seconds())


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Trading Assistant every N minutes.")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_MINUTES)
    parser.add_argument("--once", action="store_true", help="Run one full cycle and exit.")
    parser.add_argument(
        "--no-strategies", action="store_true",
        help="Skip strategy_engine/run.py in the scheduled loop.",
    )
    parser.add_argument(
        "--stop-at", default=MARKET_STOP.strftime("%H:%M"),
        help="Stop time in HH:MM, default 15:35.",
    )
    parser.add_argument(
        "--skip-performance", action="store_true",
        help="Skip performance_review/run.py during scheduled cycles.",
    )
    parser.add_argument(
        "--skip-execution", action="store_true",
        help="Skip execution_engine/run.py paper execution during scheduled cycles.",
    )
    args = parser.parse_args(argv)

    stop_hour, stop_minute = (int(part) for part in args.stop_at.split(":"))
    stop_at = time(stop_hour, stop_minute)
    interval = timedelta(minutes=max(1, args.interval))

    print("Trading Assistant Live Scheduler")
    print(f"Project: {PROJECT_ROOT}")
    print(f"Interval: {interval}")
    print("First run: immediate")
    print(f"Stop at: {stop_at.strftime('%H:%M')}")
    print()

    while True:
        cycle_started = datetime.now()
        _run_cycle(
            include_strategies=not args.no_strategies,
            include_performance=not args.skip_performance,
            include_execution=not args.skip_execution,
        )
        if args.once:
            print("One cycle complete.")
            return 0
        next_run = cycle_started + interval
        if datetime.now().time() >= stop_at:
            if not args.skip_performance:
                print("Final market-close review...")
                _run_command(["performance_review/run.py"])
            print("Market stop time reached. Scheduler stopped.")
            return 0
        print(f"Next run: {next_run.strftime('%H:%M:%S')}")
        sleep_for = _seconds_until(next_run)
        if sleep_for > 0:
            sleep_time.sleep(sleep_for)


if __name__ == "__main__":
    raise SystemExit(main())
