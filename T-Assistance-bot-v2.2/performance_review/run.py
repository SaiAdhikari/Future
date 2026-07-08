"""CLI for deterministic performance and missed-move review."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from performance_review.writer import write_performance_review  # noqa: E402


def main():
    text_file, csv_file, missed_text, missed_csv = write_performance_review()
    print(f"Performance review generated: {text_file}")
    print(f"Performance csv generated: {csv_file}")
    print(f"Missed moves generated: {missed_text}")
    print(f"Missed moves csv generated: {missed_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
