# ==================================================
# SECTION 1 - IMPORTS
# ==================================================

from pathlib import Path

from reports.table_formatter import write_table
from reports.writers.market_writer import calculate_market_bias


# ==================================================
# SECTION 2 - CONFIGURATION
# ==================================================

OUTPUT_FILE = Path("output/live/dashboard.txt")


# ==================================================
# SECTION 3 - WRITE DASHBOARD
# ==================================================

HEADERS = (
    "Stock", "Sector", "Stage", "Action", "Trade", "Bias", "Score", "Grade", "Conf",
    "Underlying Style", "Underlying Zone", "Stock Price", "Distance %",
    "Underlying Quality", "Underlying Status", "RR Now", "RR Pullback",
)

STAGE_LABELS = {
    "CONFIRMED BUY": "CONF BUY",
    "CONFIRMED SELL": "CONF SELL",
    "MOMENTUM BUY": "MOM BUY",
    "MOMENTUM SELL": "MOM SELL",
    "PREPARE BUY": "PREP BUY",
    "PREPARE SELL": "PREP SELL",
}

TRADE_LABELS = {
    "WAITING FOR ENTRY": "WAITING",
    "NOT ACTIVE": "WATCH",
}

BIAS_LABELS = {
    "BUY CALL": "CALL",
    "BUY PUT": "PUT",
}


def _dashboard_row(stock):
    return (
        stock["symbol"],
        stock["sector"],
        STAGE_LABELS.get(stock["signal_stage"], stock["signal_stage"]),
        stock["action"],
        TRADE_LABELS.get(stock["trade_status"], stock["trade_status"]),
        BIAS_LABELS.get(stock["option_bias"], stock["option_bias"]),
        stock["opportunity_score"],
        stock["grade"],
        stock["confidence"],
        stock.get("entry_style", "-"),
        stock.get("ideal_entry_zone", "-"),
        stock.get("current_price", stock.get("close", "-")),
        stock.get("entry_distance_pct", "-"),
        stock.get("entry_quality", "-"),
        stock.get("entry_status", "-"),
        stock.get("rr_now", "-"),
        stock.get("rr_after_pullback", "-"),
    )


def _write_section(file, title, stocks, limit=None):
    file.write(f"{title}\n")
    file.write("-" * 80 + "\n")
    rows = stocks if limit is None else stocks[:limit]
    write_table(
        file,
        (_dashboard_row(stock) for stock in rows),
        HEADERS,
    )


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
        file.write(
            "Entry columns below are UNDERLYING stock-price references, not option-premium entry advice.\n\n"
        )

        confirmed = [s for s in results if s["is_confirmed"]]
        momentum = [s for s in results if s["is_momentum"]]
        prepare_watch = [
            s for s in results
            if s["is_watchlist"]
            and not s["is_confirmed"] and not s["is_momentum"]
        ]
        avoid = [s for s in results if s["signal_stage"] == "AVOID"]

        _write_section(file, "CONFIRMED TRADES", confirmed)
        _write_section(file, "MOMENTUM SETUPS", momentum)
        _write_section(
            file,
            "PREPARE / WATCH",
            prepare_watch,
        )
        _write_section(file, "AVOID", avoid)

    # The option tracker can update normalized lifecycle fields after scanner.txt
    # was first written. Regroup its existing cards without recomputing signals.
    from reports.report_writer import refresh_text_report
    refresh_text_report(results)

    return OUTPUT_FILE
