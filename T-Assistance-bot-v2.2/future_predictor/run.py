"""CLI for the deterministic future predictor report."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from future_predictor.writer import write_predictor_report  # noqa: E402


def main():
    text_file, csv_file = write_predictor_report()
    print(f"Predictor report generated: {text_file}")
    print(f"Predictor csv generated: {csv_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
