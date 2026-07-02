from pathlib import Path

from reports.table_formatter import normalized_row, write_table

OUTPUT_FILE = Path("output/live/watchlist.txt")

HEADERS = (
    "SYMBOL", "SIGNAL STAGE", "ACTION", "TRADE STATUS", "OPTION BIAS",
    "TREND", "SCORE", "GRADE", "CONF.", "REASON",
)


def _write_section(file, title, stocks):
    file.write(f"{title}\n")
    write_table(
        file,
        (normalized_row(stock, include_reason=True, parser_compatible=True) for stock in stocks),
        HEADERS,
    )


def write_watchlist(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    stocks = sorted(
        (s for s in results if s["is_watchlist"]),
        key=lambda stock: stock["opportunity_score"],
        reverse=True,
    )

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("TRADING WATCHLIST\n")
        file.write("=" * 80 + "\n")
        file.write("Early opportunities only; confirm entry conditions before trading.\n\n")
        _write_section(file, "MOMENTUM SETUPS", [s for s in stocks if s["is_momentum"]])
        _write_section(file, "PREPARE / WATCH", [s for s in stocks if not s["is_momentum"]])

    return OUTPUT_FILE
