"""Detailed human-readable scanner report."""

from pathlib import Path

from reports.writers.market_writer import write_market_summary


OUTPUT_FILE = Path("output/live/scanner.txt")


def write_text_report(results, index_results=None, output_file=OUTPUT_FILE):
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as file:
        if index_results is not None:
            write_market_summary(file, index_results)

        file.write("TRADING SCANNER REPORT\n")
        file.write("=" * 80 + "\n\n")

        if not results:
            file.write("No stocks were scanned successfully. Check output/logs/app.log.\n")

        for stock in results:
            file.write(f"{stock['symbol']} ({stock['sector']})\n")
            file.write("-" * 80 + "\n")
            file.write(f"Trend / Setup      : {stock['trend']} / {stock['setup_type']}\n")
            file.write(f"Status / Action    : {stock['status']} / {stock['action']}\n")
            file.write(f"Rank / Strength    : {stock['rank_score']} / {stock['strength']}\n")
            file.write(f"Opportunity        : {stock['opportunity_score']} ({stock['grade']}, {stock['confidence']})\n")
            file.write(f"Close              : {stock['close']}\n")
            file.write(f"EMA20 / EMA50      : {stock['ema20']} / {stock['ema50']}\n")
            file.write(f"VWAP               : {stock['vwap']}\n")
            file.write(f"Day Change / RS    : {stock['day_change']}% / {stock['relative_strength']}\n")
            file.write(f"Volume Ratio       : {stock['volume_ratio']}\n")
            file.write(f"Day High / Low     : {stock['day_high']} / {stock['day_low']}\n")
            file.write(f"Distance High/Low  : {stock['distance_high']}% / {stock['distance_low']}%\n")
            file.write(f"Reason             : {stock['reason']}\n\n")

    return output_path
