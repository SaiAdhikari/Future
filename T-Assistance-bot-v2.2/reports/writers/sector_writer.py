from pathlib import Path

from reports.table_formatter import write_table
from scanner.sectors import calculate_sector_strength


OUTPUT_FILE = Path("output/live/sector_summary.txt")


def write_sector_summary(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    sectors = calculate_sector_strength(results)

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("SECTOR SUMMARY\n")
        file.write("=" * 78 + "\n\n")
        write_table(
            file,
            (
                (
                    sector["sector"], f"{sector['avg_rank']:.1f}",
                    f"{sector['avg_strength']:.1f}", sector["bullish"], sector["bearish"],
                )
                for sector in sectors
            ),
            ("SECTOR", "AVG RANK", "AVG STRENGTH", "BULLISH", "BEARISH"),
        )

    return OUTPUT_FILE
