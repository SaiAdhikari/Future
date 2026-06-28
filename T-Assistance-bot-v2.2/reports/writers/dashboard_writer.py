# ==================================================
# SECTION 1 - IMPORTS
# ==================================================

from pathlib import Path

from reports.writers.market_writer import calculate_market_bias


# ==================================================
# SECTION 2 - CONFIGURATION
# ==================================================

OUTPUT_FILE = Path("output/live/dashboard.txt")


# ==================================================
# SECTION 3 - WRITE DASHBOARD
# ==================================================

def _write_section(file, title, stocks, limit=5):
    file.write(f"{title}\n")
    file.write("-" * 80 + "\n")
    if not stocks:
        file.write("None\n")
    for stock in stocks[:limit]:
        file.write(
            f"{stock['symbol']:<14} {stock['trend']:<16} "
            f"{stock['action']:<8} Score={stock['opportunity_score']:<3} "
            f"Grade={stock['grade']:<2} {stock['confidence']}\n"
        )
    file.write("\n")


def write_dashboard(results, market_results=None):

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8",
    ) as file:

        file.write(
            "TRADING ASSISTANT DASHBOARD\n"
        )

        file.write(
            "=" * 80 + "\n\n"
        )

        bias = calculate_market_bias(market_results or {})
        file.write(f"Market Bias: {bias}\n\n")

        _write_section(file, "TOP OPPORTUNITIES", results)
        _write_section(
            file,
            "TOP BULLISH",
            [s for s in results if s["trend"] in ("BULLISH", "STRONG BULLISH")],
        )
        _write_section(
            file,
            "TOP BEARISH",
            [s for s in results if s["trend"] in ("BEARISH", "STRONG BEARISH")],
        )
        _write_section(file, "READY TRADES", [s for s in results if s["status"] == "🟢 READY"])
        _write_section(file, "OBSERVE TRADES", [s for s in results if s["action"] in ("PREPARE", "OBSERVE")])
        _write_section(file, "AVOID TRADES", [s for s in results if s["action"] == "AVOID"])

    return OUTPUT_FILE
