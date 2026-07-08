"""Independent command-line entry point for Option Engine V2."""

import logging
from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.session_manager import connect  # noqa: E402
from core.report_sync import synchronize_normalized_reports  # noqa: E402
from intelligence.movement_state import refresh_movement_state  # noqa: E402
from reports.v23_report_manager import generate_v23_reports  # noqa: E402
from future_predictor.writer import write_predictor_report  # noqa: E402
from option_engine.option_config import OPTION_LOG_FILE  # noqa: E402
from option_engine.option_loader import (  # noqa: E402
    OptionEngineInputError,
    load_index_output,
    load_scanner_output,
)
from option_engine.v2_engine import OptionEngineV2  # noqa: E402
from option_engine.v2_report import write_v2_reports  # noqa: E402
from option_engine.zerodha_provider import ZerodhaOptionProvider  # noqa: E402


def _configure_logging():
    OPTION_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=OPTION_LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main():
    _configure_logging()
    print("Trading Assistant Option Engine V2")
    print("Reading scanner output...")

    try:
        scanner = load_scanner_output()
        input_errors = []
        try:
            indexes = load_index_output()
        except OptionEngineInputError as error:
            indexes = None
            input_errors.append(str(error))

        selected = OptionEngineV2._build_stock_candidates(scanner)
        selected_indexes = OptionEngineV2._build_index_candidates(indexes)
        selected_count = len(selected) + len(selected_indexes)

        if selected_count:
            print("Connecting to Zerodha...")
            connect()

        provider = ZerodhaOptionProvider() if selected_count else None
        engine = OptionEngineV2(provider)
        results, errors = engine.run(scanner, indexes)
        errors = input_errors + errors
        _, history = write_v2_reports(results, errors)
        synchronize_normalized_reports()
        try:
            movement, _, movement_errors = refresh_movement_state()
            available = int(movement["Outlook"].astype(str).ne("DATA INSUFFICIENT").sum())
            movement_status = f"{available}/{len(movement)} indexes updated"
            if movement_errors:
                movement_status += f" ({len(movement_errors)} constituent data warnings)"
        except Exception as error:
            movement_status = f"unavailable ({error})"
        generate_v23_reports()
        predictor_file, _ = write_predictor_report()
    except (OptionEngineInputError, RuntimeError, ValueError) as error:
        print(f"Option Engine Error: {error}")
        return 1

    if results.empty:
        confirmed_count = 0
        momentum_count = 0
        watch_count = 0
    else:
        active = results["Active"].fillna(False).astype(bool)
        momentum = results["Signal Bucket"].fillna("").astype(str).str.upper().str.startswith(
            "MOMENTUM"
        )
        confirmed_count = int((active & ~momentum).sum())
        momentum_count = int(momentum.sum())
        watch_count = len(results) - confirmed_count - momentum_count
    print(f"Stock option candidates: {len(selected)}")
    print(f"Indexes selected by market summary: {len(selected_indexes)}")
    print(f"Confirmed option trades: {confirmed_count}")
    print(f"Momentum setups: {momentum_count}")
    print(f"Watch / avoid: {watch_count}")
    print(f"Data errors: {len(errors)}")
    print(f"Movement intelligence: {movement_status}")
    print(f"Predictor: {predictor_file}")
    print(f"History: {history}")
    print("Reports generated.")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
