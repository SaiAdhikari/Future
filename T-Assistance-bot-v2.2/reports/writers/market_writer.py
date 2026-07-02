# ==================================================
# SECTION 1 - WRITE MARKET SUMMARY
# ==================================================

from pathlib import Path
import csv

from reports.table_formatter import write_table

OUTPUT_FILE = Path("output/live/market_summary.txt")
INDEX_OUTPUT_FILE = Path("output/live/index_summary.csv")


def calculate_market_bias(index_results):
    changes = [value["change"] for value in index_results.values()]

    if not changes:
        return "UNKNOWN"

    average_change = sum(changes) / len(changes)
    if average_change >= 0.30:
        return "BULLISH"
    if average_change <= -0.30:
        return "BEARISH"
    return "SIDEWAYS"


def write_market_summary(file, index_results):

    file.write("=" * 70 + "\n")
    file.write("MARKET SUMMARY\n")
    file.write("=" * 70 + "\n\n")

    write_table(
        file,
        (
            (
                index_name,
                value["trend"],
                f"{value['change']:+.2f}%",
                value.get("close", "-"),
                value.get("day_high", "-"),
                value.get("day_low", "-"),
            )
            for index_name, value in index_results.items()
        ),
        ("INDEX", "TREND", "CHANGE", "CLOSE", "DAY HIGH", "DAY LOW"),
    )
    bias = calculate_market_bias(index_results)
    file.write(f"Overall Market Bias: {bias}\n\n")


def write_market_report(index_results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        write_market_summary(file, index_results)

    with INDEX_OUTPUT_FILE.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=(
                "Index",
                "Trend",
                "Change",
                "Close",
                "Day High",
                "Day Low",
            ),
        )
        writer.writeheader()
        for index_name, value in index_results.items():
            writer.writerow(
                {
                    "Index": index_name,
                    "Trend": value["trend"],
                    "Change": value["change"],
                    "Close": value.get("close", ""),
                    "Day High": value.get("day_high", ""),
                    "Day Low": value.get("day_low", ""),
                }
            )

    return OUTPUT_FILE
