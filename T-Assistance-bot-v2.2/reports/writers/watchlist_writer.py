from pathlib import Path

from reports.table_formatter import normalized_row, write_table

OUTPUT_FILE = Path("output/live/watchlist.txt")

HEADERS = (
    "SYMBOL", "SIGNAL STAGE", "ACTION", "TRADE STATUS", "OPTION BIAS",
    "TREND", "SCORE", "GRADE", "CONF.", "REASON", "Underlying Style",
    "Underlying Zone", "Stock Price", "Distance %", "Underlying Quality",
    "Underlying Status", "RR Now", "RR Pullback",
)


def _watchlist_row(stock):
    return normalized_row(
        stock, include_reason=True, parser_compatible=True
    ) + [
        stock.get("entry_style", "-"),
        stock.get("ideal_entry_zone", "-"),
        stock.get("current_price", stock.get("close", "-")),
        stock.get("entry_distance_pct", "-"),
        stock.get("entry_quality", "-"),
        stock.get("entry_status", "-"),
        stock.get("rr_now", "-"),
        stock.get("rr_after_pullback", "-"),
    ]


def _write_section(file, title, stocks):
    file.write(f"{title}\n")
    write_table(
        file,
        (_watchlist_row(stock) for stock in stocks),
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
        file.write("Entry columns are underlying stock-price references, not option entry advice.\n\n")
        _write_section(file, "MOMENTUM SETUPS", [s for s in stocks if s["is_momentum"]])
        _write_section(file, "PREPARE / WATCH", [s for s in stocks if not s["is_momentum"]])

    return OUTPUT_FILE
