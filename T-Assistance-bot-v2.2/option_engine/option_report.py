"""Clean, separated reports for the rule-based V1.2 engine."""

from option_engine.option_config import (
    INDEX_OPTION_SIGNALS_CSV,
    INDEX_OPTION_SIGNALS_TEXT,
    INDEX_OPTION_WATCHLIST_TEXT,
    OPTION_OVERVIEW_TEXT,
    OPTION_SIGNAL_COLUMNS,
    OPTION_SIGNALS_CSV,
    OPTION_SIGNALS_TEXT,
    OPTION_WATCHLIST_TEXT,
)


def _display(value):
    return "-" if value is None or str(value) in ("", "<NA>", "nan") else value


def _write_signal(file, row):
    label = "Index" if row["Asset Type"] == "INDEX" else "Stock"
    file.write(f"{label}: {_display(row['Stock'])}\n")
    file.write(f"Trend / Action: {row['Stock Trend']} / {row['Stock Action']}\n")
    file.write(f"Suggested Option: {_display(row['Suggested Option'])}\n")
    file.write(
        f"Score / Quality / Confidence: {row['Option Signal Score']} / "
        f"{row['Trade Quality']} / {row['Signal Confidence']}\n"
    )
    file.write(
        f"Underlying Entry / Target / SL: {_display(row['Underlying Entry'])} / "
        f"{_display(row['Underlying Target'])} / "
        f"{_display(row['Underlying Stop Loss'])}\n"
    )
    file.write(f"Risk / Reward: {_display(row['Risk Reward'])}\n")
    file.write(f"Reason: {_display(row['Reason'])}\n\n")


def _write_asset_report(path, title, active, watchlist):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 80 + "\n\n")
        file.write("ACTIVE TRADES\n-------------\n")
        if active.empty:
            file.write("None\n\n")
        else:
            for _, row in active.iterrows():
                _write_signal(file, row)

        file.write("WATCHLIST\n---------\n")
        if watchlist.empty:
            file.write("None\n")
        else:
            for _, row in watchlist.iterrows():
                _write_signal(file, row)


def _write_watchlist(path, title, watchlist):
    with path.open("w", encoding="utf-8") as file:
        file.write(f"{title}\n")
        file.write("=" * 80 + "\n")
        if watchlist.empty:
            file.write("None\n")
        else:
            for _, row in watchlist.iterrows():
                file.write(
                    f"{row['Stock']:<15} Action={row['Stock Action']:<8} "
                    f"Score={row['Option Signal Score']:<6} "
                    f"Quality={row['Trade Quality']:<10} {row['Reason']}\n"
                )


def write_option_reports(signals, active, watchlist):
    stock_signals = signals[signals["Asset Type"] == "STOCK"]
    index_signals = signals[signals["Asset Type"] == "INDEX"]
    stock_active = active[active["Asset Type"] == "STOCK"]
    index_active = active[active["Asset Type"] == "INDEX"]
    stock_watch = watchlist[watchlist["Asset Type"] == "STOCK"]
    index_watch = watchlist[watchlist["Asset Type"] == "INDEX"]

    OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    INDEX_OPTION_SIGNALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    stock_signals.loc[:, list(OPTION_SIGNAL_COLUMNS)].to_csv(OPTION_SIGNALS_CSV, index=False)
    index_signals.loc[:, list(OPTION_SIGNAL_COLUMNS)].to_csv(
        INDEX_OPTION_SIGNALS_CSV,
        index=False,
    )

    _write_asset_report(
        OPTION_SIGNALS_TEXT,
        "EQUITY STOCK OPTION SIGNALS",
        stock_active,
        stock_watch,
    )
    _write_asset_report(
        INDEX_OPTION_SIGNALS_TEXT,
        "INDEX OPTION SIGNALS",
        index_active,
        index_watch,
    )
    _write_watchlist(OPTION_WATCHLIST_TEXT, "EQUITY OPTION WATCHLIST", stock_watch)
    _write_watchlist(INDEX_OPTION_WATCHLIST_TEXT, "INDEX OPTION WATCHLIST", index_watch)

    with OPTION_OVERVIEW_TEXT.open("w", encoding="utf-8") as file:
        file.write("OPTION ENGINE OVERVIEW\n")
        file.write("=" * 60 + "\n")
        file.write(f"Equity active trades : {len(stock_active)}\n")
        file.write(f"Equity watchlist     : {len(stock_watch)}\n")
        file.write(f"Index active trades  : {len(index_active)}\n")
        file.write(f"Index watchlist      : {len(index_watch)}\n")
        file.write("\nOpen equity/ or index/ for detailed reports.\n")

    return (
        OPTION_OVERVIEW_TEXT,
        OPTION_SIGNALS_CSV,
        OPTION_SIGNALS_TEXT,
        OPTION_WATCHLIST_TEXT,
        INDEX_OPTION_SIGNALS_CSV,
        INDEX_OPTION_SIGNALS_TEXT,
        INDEX_OPTION_WATCHLIST_TEXT,
    )
