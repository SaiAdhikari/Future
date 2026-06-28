from pathlib import Path


OUTPUT_FILE = Path("output/live/watchlist.txt")
ALLOWED_ACTIONS = {"BUY", "SELL", "OBSERVE"}


def write_watchlist(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    stocks = sorted(
        (s for s in results if s["action"] in ALLOWED_ACTIONS),
        key=lambda stock: stock["opportunity_score"],
        reverse=True,
    )

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("TRADING WATCHLIST\n")
        file.write("=" * 80 + "\n")
        for stock in stocks:
            file.write(
                f"{stock['symbol']:<14}{stock['action']:<10}"
                f"{stock['trend']:<18}Score={stock['opportunity_score']:<4}"
                f"{stock['reason']}\n"
            )

    return OUTPUT_FILE
