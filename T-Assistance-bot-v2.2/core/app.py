"""Top-level Trading Assistant workflow."""

import logging
from pathlib import Path

from config import STOCKS
from core.report_manager import generate_reports
from core.session_manager import connect
from scanner.engine import run_scanner
from scanner.market import get_market_summary, get_nifty_change


LOG_FILE = Path("output/logs/app.log")


def configure_logging():
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def run():
    configure_logging()

    print("Trading Assistant V2.2\n")
    connect()
    print("Connected to Zerodha")

    market_results = get_market_summary()
    print("Market Summary Ready")

    print(f"Scanning {len(STOCKS)} Stocks...")
    results = run_scanner(
        stocks=STOCKS,
        nifty_change=get_nifty_change(market_results),
    )

    generate_reports(results, market_results)
    print("Reports Generated")
    print("Done.")

    return results
