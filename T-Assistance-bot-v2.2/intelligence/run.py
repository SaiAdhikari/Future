"""Standalone intelligence-report command using the latest validated data."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.report import write_intelligence_report


def main():
    write_intelligence_report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
