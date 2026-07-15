"""Run the full live Trading Assistant refresh loop every N minutes."""

import argparse
from datetime import datetime, time, timedelta
from pathlib import Path
import subprocess
import sys
import threading
import time as sleep_time


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INTERVAL_MINUTES = 5
DEFAULT_OPTION_REFRESH_SECONDS = 60
DEFAULT_MONITOR_SECONDS = 10
MARKET_STOP = time(15, 35)
EXECUTION_LOCK = threading.Lock()
REFRESH_LOCK = threading.Lock()


def _is_execution_command(args):
    return bool(args) and args[0] == "execution_engine/run.py"


def _is_refresh_command(args):
    return bool(args) and args[0] in {
        "start.py",
        "option_engine/run.py",
        "future_predictor/run.py",
    }


def _run_command_unlocked(args):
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


def _run_command(args):
    if _is_execution_command(args):
        with EXECUTION_LOCK:
            return _run_command_unlocked(args)
    if _is_refresh_command(args):
        with REFRESH_LOCK:
            return _run_command_unlocked(args)
    return _run_command_unlocked(args)


def _run_option_refresh_cycle(include_execution=True):
    """Refresh option-level data without rerunning the full stock scanner."""
    failures = 0
    with REFRESH_LOCK:
        failures += 1 if _run_command_unlocked(["option_engine/run.py"]) else 0
        failures += 1 if _run_command_unlocked(["future_predictor/run.py"]) else 0
    if include_execution:
        failures += 1 if _run_command(["execution_engine/run.py"]) else 0
    return failures


def _run_cycle(
    include_strategies=True,
    include_performance=True,
    include_execution=True,
    strategies_mode="tradingview",
):
    failures = 0
    failures += 1 if _run_command(["start.py"]) else 0
    failures += _run_option_refresh_cycle(include_execution=False)

    if include_strategies:
        strategy_command = ["strategy_engine/run.py"]
        if strategies_mode == "tradingview":
            strategy_command.append("--only-tradingview")
        failures += 1 if _run_command(strategy_command) else 0

    if include_execution:
        failures += 1 if _run_command(["execution_engine/run.py"]) else 0
    if include_performance:
        failures += 1 if _run_command(["performance_review/run.py"]) else 0
    return failures


def _seconds_until(next_run):
    return max(0, (next_run - datetime.now()).total_seconds())


def _monitor_until(next_run, stop_at, include_execution=True, monitor_seconds=DEFAULT_MONITOR_SECONDS):
    """Monitor paper exits between full signal cycles.

    Kept as a fallback for one-thread mode.  In normal live mode the scheduler
    starts a background execution monitor so active trades are checked even
    while the slower signal-refresh commands are still running.
    """
    if not include_execution:
        sleep_for = _seconds_until(next_run)
        if sleep_for > 0:
            sleep_time.sleep(sleep_for)
        return

    while True:
        now = datetime.now()
        if now >= next_run or now.time() >= stop_at:
            return
        sleep_for = min(max(1, int(monitor_seconds)), _seconds_until(next_run))
        if sleep_for > 0:
            sleep_time.sleep(sleep_for)
        if datetime.now() < next_run and datetime.now().time() < stop_at:
            _run_command(["execution_engine/run.py", "--mode", "fast-monitor"])


def _background_execution_monitor(stop_event, stop_at, monitor_seconds=DEFAULT_MONITOR_SECONDS):
    """Continuously monitor active paper trades while signal refresh runs."""
    interval = max(5, int(monitor_seconds))
    print(f"Background fast execution monitor: every {interval}s")
    while not stop_event.is_set():
        if datetime.now().time() >= stop_at:
            return
        if stop_event.wait(interval):
            return
        if datetime.now().time() >= stop_at:
            return
        _run_command(["execution_engine/run.py", "--mode", "fast-monitor"])


def _background_option_refresh(
    stop_event,
    stop_at,
    option_seconds=DEFAULT_OPTION_REFRESH_SECONDS,
    include_execution=True,
):
    """Refresh option outputs more frequently than the stock scanner.

    Full stock scanning remains on the main 5-minute loop.  This loop keeps
    option premiums, selected contracts, future predictor, and execution queue
    fresher without rerunning start.py.
    """
    interval = max(30, int(option_seconds))
    print(f"Background option refresh: every {interval}s")
    while not stop_event.is_set():
        if datetime.now().time() >= stop_at:
            return
        if stop_event.wait(interval):
            return
        if datetime.now().time() >= stop_at:
            return
        _run_option_refresh_cycle(include_execution=include_execution)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Trading Assistant every N minutes.")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_MINUTES)
    parser.add_argument("--once", action="store_true", help="Run one full cycle and exit.")
    parser.add_argument(
        "--no-strategies", action="store_true",
        help="Skip strategy_engine/run.py in the scheduled loop.",
    )
    parser.add_argument(
        "--all-strategies", action="store_true",
        help="Run all custom strategies. Default is TradingView-only for speed.",
    )
    parser.add_argument(
        "--stop-at", default=MARKET_STOP.strftime("%H:%M"),
        help="Stop time in HH:MM, default 15:35.",
    )
    parser.add_argument(
        "--skip-performance", action="store_true",
        help="Skip performance_review/run.py completely, including market-close review.",
    )
    parser.add_argument(
        "--performance-every-cycle", action="store_true",
        help="Run performance_review/run.py every cycle. Default is market-close only for speed.",
    )
    parser.add_argument(
        "--skip-execution", action="store_true",
        help="Skip execution_engine/run.py paper execution during scheduled cycles.",
    )
    parser.add_argument(
        "--monitor-seconds",
        type=int,
        default=DEFAULT_MONITOR_SECONDS,
        help="Paper execution monitor interval between full cycles, default 30 seconds.",
    )
    parser.add_argument(
        "--option-seconds",
        type=int,
        default=DEFAULT_OPTION_REFRESH_SECONDS,
        help="Option refresh interval in seconds, default 120 seconds.",
    )
    parser.add_argument(
        "--no-background-monitor", action="store_true",
        help="Disable the continuous background paper-trade monitor.",
    )
    parser.add_argument(
        "--no-background-options", action="store_true",
        help="Disable the separate 2-minute option refresh loop.",
    )
    args = parser.parse_args(argv)

    stop_hour, stop_minute = (int(part) for part in args.stop_at.split(":"))
    stop_at = time(stop_hour, stop_minute)
    interval = timedelta(minutes=max(1, args.interval))

    print("Trading Assistant Live Scheduler")
    print(f"Project: {PROJECT_ROOT}")
    print(f"Stock/full refresh interval: {interval}")
    print(
        "Option refresh: "
        + ("disabled" if args.no_background_options else f"every {max(30, int(args.option_seconds))}s")
    )
    print(
        "Execution monitor: "
        + ("disabled" if args.skip_execution or args.no_background_monitor else f"every {max(5, int(args.monitor_seconds))}s")
    )
    print("First run: immediate")
    print(f"Stop at: {stop_at.strftime('%H:%M')}")
    print(
        "Performance review: "
        + ("disabled" if args.skip_performance else "every cycle" if args.performance_every_cycle else "market-close only")
    )
    print()

    monitor_stop = threading.Event()
    option_stop = threading.Event()
    monitor_thread = None
    option_thread = None

    background_monitor_active = (
        not args.once
        and not args.skip_execution
        and not args.no_background_monitor
    )
    background_options_active = (
        not args.once
        and not args.no_background_options
    )

    if background_monitor_active:
        monitor_thread = threading.Thread(
            target=_background_execution_monitor,
            args=(monitor_stop, stop_at, args.monitor_seconds),
            daemon=True,
        )
        monitor_thread.start()

    if background_options_active:
        option_thread = threading.Thread(
            target=_background_option_refresh,
            args=(option_stop, stop_at, args.option_seconds, not args.skip_execution),
            daemon=True,
        )
        option_thread.start()

    try:
        while True:
            cycle_started = datetime.now()
            _run_cycle(
                include_strategies=not args.no_strategies,
                include_performance=(not args.skip_performance and args.performance_every_cycle),
                include_execution=not args.skip_execution,
                strategies_mode="all" if args.all_strategies else "tradingview",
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
            print(f"Next stock/full run: {next_run.strftime('%H:%M:%S')}")
            _monitor_until(
                next_run,
                stop_at,
                include_execution=not args.skip_execution and not background_monitor_active,
                monitor_seconds=args.monitor_seconds,
            )
    finally:
        monitor_stop.set()
        option_stop.set()
        if monitor_thread is not None:
            monitor_thread.join(timeout=2)
        if option_thread is not None:
            option_thread.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
