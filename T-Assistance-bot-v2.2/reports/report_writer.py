"""Detailed human-readable scanner report with a concise trader summary."""

from pathlib import Path
import re

from reports.table_formatter import format_table, normalized_row
from reports.writers.market_writer import write_market_summary


OUTPUT_FILE = Path("output/live/scanner.txt")

SUMMARY_HEADERS = (
    "SYMBOL", "SIGNAL STAGE", "ACTION", "TRADE STATUS", "OPTION BIAS",
    "TREND", "SCORE", "GRADE", "CONF.", "Underlying Style", "Underlying Zone",
    "Stock Price", "Distance %", "Underlying Quality", "Underlying Status",
    "RR Now", "RR Pullback",
)
SECTION_NAMES = (
    "CONFIRMED TRADES",
    "MOMENTUM SETUPS",
    "PREPARE / WATCH",
    "AVOID",
    "TRACKED OPEN TRADES",
    "CLOSED TRADES",
)
SYMBOL_HEADER = re.compile(r"^([A-Z0-9&.\-]+)\s+\(.+\)$")


def _is_open(stock):
    return stock["trade_status"] in ("ACTIVE", "TARGET 1 HIT")


def _is_closed(stock):
    return stock["signal_stage"] in ("CLOSED", "EXPIRED") or stock["trade_status"] in (
        "TARGET 2 HIT", "SL HIT", "EXPIRED", "CLOSED", "INVALIDATED",
    )


def _group_results(results):
    tracked = [stock for stock in results if _is_open(stock)]
    closed = [stock for stock in results if _is_closed(stock)]
    used = {id(stock) for stock in tracked + closed}
    confirmed = [stock for stock in results if stock["is_confirmed"] and id(stock) not in used]
    used.update(id(stock) for stock in confirmed)
    momentum = [stock for stock in results if stock["is_momentum"] and id(stock) not in used]
    used.update(id(stock) for stock in momentum)
    avoid = [stock for stock in results if stock["signal_stage"] == "AVOID" and id(stock) not in used]
    used.update(id(stock) for stock in avoid)
    prepare_watch = [stock for stock in results if id(stock) not in used]
    return confirmed, momentum, prepare_watch, avoid, tracked, closed


def _write_card(file, stock):
    file.write(f"{stock['symbol']} ({stock['sector']})\n")
    file.write("-" * 80 + "\n")
    file.write("TRADER VIEW\n")
    file.write(f"Status / Action    : {stock['status']} / {stock['action']}\n")
    file.write(f"Signal Stage       : {stock['signal_stage']}\n")
    file.write(f"Trade Status       : {stock['trade_status']}\n")
    file.write(f"Option Bias        : {stock['option_bias']}\n")
    file.write(
        f"Signal Time / Age  : {stock['signal_created_time']} / "
        f"{stock['signal_age']}\n"
    )
    file.write(f"Close              : {stock['close']}\n")
    file.write(
        f"Score / Confidence : {stock['opportunity_score']} / "
        f"{stock['grade']} / {stock['confidence']}\n"
    )

    file.write("\nUNDERLYING ENTRY VIEW — REFERENCE ONLY — NOT OPTION ENTRY\n")
    file.write(f"Underlying Style  : {stock.get('entry_style', '-')}\n")
    file.write(f"Underlying Zone   : {stock.get('ideal_entry_zone', '-')}\n")
    file.write(
        f"Current / Distance : {stock.get('current_price', stock.get('close', '-'))} / "
        f"{stock.get('entry_distance_pct', '-')}%\n"
    )
    file.write(f"Underlying Quality: {stock.get('entry_quality', '-')}\n")
    file.write(f"Underlying Status : {stock.get('entry_status', '-')}\n")
    file.write(
        f"RR Now / Pullback* : {stock.get('rr_now', '-')} / "
        f"{stock.get('rr_after_pullback', '-')}\n"
    )
    file.write("* Entry Optimizer estimate; scanner targets remain unchanged.\n")
    file.write(f"Single Trigger     : {stock.get('entry_trigger', '-')}\n")
    file.write(f"Entry Reason       : {stock.get('entry_reason', '-')}\n")

    file.write("\nTECHNICAL DETAILS\n")
    file.write(f"Trend / Setup      : {stock['trend']} / {stock['setup_type']}\n")
    file.write(f"Rank / Strength    : {stock['rank_score']} / {stock['strength']}\n")
    file.write(f"EMA20 / EMA50      : {stock['ema20']} / {stock['ema50']}\n")
    file.write(f"VWAP               : {stock['vwap']}\n")
    file.write(f"Day Change / RS    : {stock['day_change']}% / {stock['relative_strength']}\n")
    file.write(f"Volume Ratio       : {stock['volume_ratio']}\n")
    file.write(f"Day High / Low     : {stock['day_high']} / {stock['day_low']}\n")
    file.write(
        f"Breakout Resistance: {stock['breakout_level']} | "
        f"{stock['distance_breakout_points']} pts "
        f"({stock['distance_high']}%) away\n"
    )
    file.write(
        f"Breakdown Support  : {stock['breakdown_level']} | "
        f"{stock['distance_breakdown_points']} pts "
        f"({stock['distance_low']}%) away\n"
    )
    file.write(f"Reason             : {stock['reason']}\n\n")


def _write_section(file, title, stocks):
    file.write(f"{title}\n")
    file.write("-" * len(title) + "\n")
    if not stocks:
        file.write("None\n\n")
        return
    for stock in stocks:
        _write_card(file, stock)


def _summary_text(results):
    def row(stock):
        return normalized_row(stock) + [
            stock.get("entry_style", "-"),
            stock.get("ideal_entry_zone", "-"),
            stock.get("current_price", stock.get("close", "-")),
            stock.get("entry_distance_pct", "-"),
            stock.get("entry_quality", "-"),
            stock.get("entry_status", "-"),
            stock.get("rr_now", "-"),
            stock.get("rr_after_pullback", "-"),
        ]
    return format_table(
        (row(stock) for stock in results),
        SUMMARY_HEADERS,
    )


def refresh_text_report(results, output_file=OUTPUT_FILE):
    """Refresh scanner summary and card grouping after tracker-only updates."""

    output_path = Path(output_file)
    if not output_path.exists():
        return
    text = output_path.read_text(encoding="utf-8", errors="replace")
    marker = "SIGNAL SUMMARY\n"
    if marker not in text:
        return
    prefix = text.split(marker, 1)[0]
    lines = text.splitlines()
    cards = {}
    index = 0
    while index < len(lines):
        match = SYMBOL_HEADER.match(lines[index].strip())
        if not match:
            index += 1
            continue
        start = index
        index += 1
        while index < len(lines):
            stripped = lines[index].strip()
            if SYMBOL_HEADER.match(stripped) or stripped in SECTION_NAMES:
                break
            index += 1
        card = "\n".join(lines[start:index]).rstrip()
        cards[match.group(1).upper()] = card

    output = [prefix.rstrip(), "", "SIGNAL SUMMARY", _summary_text(results), ""]
    for title, stocks in zip(SECTION_NAMES, _group_results(results)):
        output.extend((title, "-" * len(title)))
        if not stocks:
            output.extend(("None", ""))
            continue
        for stock in stocks:
            card = cards.get(str(stock["symbol"]).upper())
            if card:
                output.extend((card, ""))
    output_path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")


def write_text_report(results, index_results=None, output_file=OUTPUT_FILE):
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as file:
        if index_results is not None:
            write_market_summary(file, index_results)

        file.write("TRADING SCANNER REPORT\n")
        file.write("=" * 80 + "\n\n")
        file.write("SIGNAL SUMMARY\n")
        file.write(_summary_text(results) + "\n\n")

        if not results:
            file.write("No stocks were scanned successfully. Check output/logs/app.log.\n")
            return output_path

        groups = _group_results(results)
        for title, stocks in zip(SECTION_NAMES, groups):
            _write_section(file, title, stocks)
    return output_path
