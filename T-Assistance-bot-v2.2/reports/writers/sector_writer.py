from pathlib import Path

from scanner.sectors import calculate_sector_strength


OUTPUT_FILE = Path("output/live/sector_summary.txt")


def write_sector_summary(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    sectors = calculate_sector_strength(results)

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("SECTOR SUMMARY\n")
        file.write("=" * 78 + "\n")
        file.write(
            f"{'Sector':<22}{'Avg Rank':>12}{'Avg Strength':>16}"
            f"{'Bullish':>12}{'Bearish':>12}\n"
        )
        for sector in sectors:
            file.write(
                f"{sector['sector']:<22}{sector['avg_rank']:>12.1f}"
                f"{sector['avg_strength']:>16.1f}{sector['bullish']:>12}"
                f"{sector['bearish']:>12}\n"
            )

    return OUTPUT_FILE
