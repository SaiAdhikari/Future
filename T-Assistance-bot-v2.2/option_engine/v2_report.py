"""Live dashboard, signal reports, watchlist, and history for V2."""

from datetime import datetime
from pathlib import Path
import shutil

import pandas as pd

from option_engine.option_config import (
    OPTION_DASHBOARD_TEXT,
    OPTION_HISTORY_DIR,
    OPTION_OVERVIEW_TEXT,
    OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_TEXT,
    OPTION_WATCHLIST_TEXT,
)


def _section(file, title, rows, limit=5):
    file.write(f"{title}\n")
    file.write("-" * len(title) + "\n")
    if rows.empty:
        file.write("None\n\n")
        return

    for _, row in rows.head(limit).iterrows():
        file.write(
            f"{row['Stock']:<14} {row['Option Symbol']:<24} "
            f"LTP={row['LTP']:<8} Score={row['Signal Score']:<6} "
            f"{row['Trade Quality']}\n"
        )
        file.write(f"  Why: {row['Why This Trade']}\n")
    file.write("\n")


def _write_dashboard(results):
    active = results[results["Active"]] if not results.empty else results
    calls = active[active["CE/PE"] == "CE"] if not active.empty else active
    puts = active[active["CE/PE"] == "PE"] if not active.empty else active

    with OPTION_DASHBOARD_TEXT.open("w", encoding="utf-8") as file:
        file.write("OPTION ENGINE V2 DASHBOARD\n")
        file.write("=" * 80 + "\n\n")
        _section(file, "TOP CALL TRADES", calls)
        _section(file, "TOP PUT TRADES", puts)
        if active.empty:
            for title in (
                "BEST ATM",
                "HIGHEST OI",
                "HIGHEST VOLUME",
                "BEST PREMIUM MOMENTUM",
                "TOP CONVICTION TRADES",
                "CONFIRMED OI BREAKOUTS",
            ):
                _section(file, title, active)
        else:
            _section(file, "BEST ATM", active[active["Moneyness"] == "ATM"])
            _section(file, "HIGHEST OI", active.sort_values("OI", ascending=False))
            _section(file, "HIGHEST VOLUME", active.sort_values("Volume", ascending=False))
            _section(
                file,
                "BEST PREMIUM MOMENTUM",
                active[active["Premium Momentum"].isin(("PREMIUM BREAKOUT", "PREMIUM RISING"))],
            )
            _section(file, "TOP CONVICTION TRADES", active[active["Signal Score"] >= 80])
            _section(
                file,
                "CONFIRMED OI BREAKOUTS",
                active[
                    active["OI Price Confluence"]
                    == "CONFIRMED DIRECTIONAL BREAKOUT"
                ],
            )


def _write_text(results, errors):
    active = results[results["Active"]] if not results.empty else results
    watch = results[~results["Active"]] if not results.empty else results

    with OPTION_SIGNALS_TEXT.open("w", encoding="utf-8") as file:
        file.write("TRADING ASSISTANT OPTION ENGINE V2\n")
        file.write("=" * 80 + "\n\n")
        file.write("Live premium entry/SL/targets are rule-based, not guaranteed.\n\n")

        for title, frame in (("ACTIVE TRADES", active), ("WATCH / AVOID", watch)):
            file.write(f"{title}\n{'-' * len(title)}\n")
            if frame.empty:
                file.write("None\n\n")
                continue
            for _, row in frame.iterrows():
                file.write(f"Stock: {row['Stock']} ({row['Sector']})\n")
                file.write(f"Contract: {row['Option Symbol']}\n")
                file.write(f"Expiry / Strike: {row['Expiry']} / {row['Strike']} {row['CE/PE']}\n")
                file.write(f"Premium: {row['LTP']} | Bid/Ask: {row['Bid']} / {row['Ask']}\n")
                file.write(f"OI / Change: {row['OI']} / {row['OI Change']} ({row['OI Analysis']})\n")
                file.write(
                    f"Call OI / Put OI: {row['Call OI']} / {row['Put OI']} "
                    f"({row['OI Ratio Signal']})\n"
                )
                file.write(
                    f"Put writing / Call writing: "
                    f"{row['Put Writing Confirmed']} / {row['Call Writing Confirmed']}\n"
                )
                file.write(f"Volume / Avg: {row['Volume']} / {row['Average Volume']}\n")
                file.write(f"Momentum: {row['Premium Momentum']}\n")
                file.write(
                    f"Premium support / resistance: "
                    f"{row['Premium Support']} / {row['Premium Resistance']}\n"
                )
                file.write(
                    f"Premium breakout / Spot confirmation: "
                    f"{row['Premium Breakout']} / {row['Spot Confirmation']}\n"
                )
                file.write(f"OI-price confluence: {row['OI Price Confluence']}\n")
                file.write(f"Score: {row['Signal Score']} {row['Confidence']} {row['Trade Quality']}\n")
                file.write(f"Entry: {row['Entry']} | SL: {row['SL']}\n")
                file.write(f"Target 1: {row['Target']} | Target 2: {row['Target 2']}\n")
                file.write(f"Risk/Reward: {row['Risk Reward']}\n")
                file.write(f"Why this trade: {row['Why This Trade']}\n")
                file.write(f"Cautions: {row['Trade Cautions']}\n")
                file.write(f"Trigger: {row['Trade Trigger']}\n")
                file.write(f"Technical summary: {row['Reason']}\n\n")

        if errors:
            file.write("DATA ERRORS\n-----------\n")
            for error in errors:
                file.write(f"{error}\n")


def _write_watchlist(results):
    watch = results[~results["Active"]] if not results.empty else results
    with OPTION_WATCHLIST_TEXT.open("w", encoding="utf-8") as file:
        file.write("OPTION ENGINE V2 WATCHLIST\n")
        file.write("=" * 80 + "\n")
        for _, row in watch.iterrows():
            file.write(
                f"{row['Stock']:<14} {row['Option Symbol']:<24} "
                f"Score={row['Signal Score']:<6} {row['Trade Quality']:<8} "
                f"Why={row['Why This Trade']} | Caution={row['Trade Cautions']}\n"
            )


def _write_overview(results, errors):
    active_count = int(results["Active"].sum()) if not results.empty else 0
    with OPTION_OVERVIEW_TEXT.open("w", encoding="utf-8") as file:
        file.write("OPTION OUTPUT OVERVIEW\n")
        file.write("=" * 60 + "\n")
        file.write("Live V2 equity option analysis\n")
        file.write(f"Active trades : {active_count}\n")
        file.write(f"Watch / avoid : {len(results) - active_count}\n")
        file.write(f"Data errors   : {len(errors)}\n")
        file.write("\nEquity details: options/equity/\n")
        file.write("Index details : options/index/ (rule-based V1.2)\n")


def _archive(paths):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = OPTION_HISTORY_DIR / timestamp
    destination.mkdir(parents=True, exist_ok=True)
    for path in paths:
        if path.exists():
            shutil.copy2(path, destination / path.name)
    return destination


def write_v2_reports(results, errors=None):
    errors = errors or []
    OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)

    results.to_csv(OPTION_SIGNALS_CSV, index=False)
    _write_text(results, errors)
    _write_watchlist(results)
    _write_dashboard(results)
    _write_overview(results, errors)

    paths = (
        OPTION_DASHBOARD_TEXT,
        OPTION_SIGNALS_CSV,
        OPTION_SIGNALS_TEXT,
        OPTION_WATCHLIST_TEXT,
        OPTION_OVERVIEW_TEXT,
    )
    history = _archive(paths)
    return paths, history
