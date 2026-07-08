from pathlib import Path

from reports.table_formatter import write_table
from scanner.sectors import calculate_sector_strength


OUTPUT_FILE = Path("output/live/sector_summary.txt")


def write_sector_summary(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    sectors = calculate_sector_strength(results)
    stocks_by_sector = {}
    for stock in results:
        sector = str(stock.get("sector", ""))
        strength = float(stock.get("strength", 0) or 0)
        symbol = str(stock.get("symbol", ""))
        bucket = stocks_by_sector.setdefault(
            sector, {"bullish": [], "bearish": []}
        )
        if strength > 0:
            bucket["bullish"].append(symbol)
        elif strength < 0:
            bucket["bearish"].append(symbol)

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("SECTOR SUMMARY\n")
        file.write("=" * 78 + "\n\n")
        write_table(
            file,
            (
                (
                    sector["sector"], f"{sector['avg_rank']:.1f}",
                    f"{sector['avg_strength']:.1f}", sector["bullish"], sector["bearish"],
                    ", ".join(stocks_by_sector.get(sector["sector"], {}).get("bullish", [])) or "-",
                    ", ".join(stocks_by_sector.get(sector["sector"], {}).get("bearish", [])) or "-",
                )
                for sector in sectors
            ),
            (
                "SECTOR", "AVG RANK", "AVG STRENGTH", "BULLISH", "BEARISH",
                "BULLISH STOCKS", "BEARISH STOCKS",
            ),
        )

    return OUTPUT_FILE
