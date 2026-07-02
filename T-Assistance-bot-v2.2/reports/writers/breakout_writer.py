from pathlib import Path


OUTPUT_FILE = Path("output/live/breakout_candidates.txt")


def write_breakout_candidates(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    candidates = [
        stock for stock in results
        if stock["setup_type"] == "BREAKOUT CANDIDATE"
    ]

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("BREAKOUT CANDIDATES\n")
        file.write("=" * 80 + "\n")
        for stock in candidates:
            file.write(
                f"{stock['symbol']:<14}Rank={stock['rank_score']:<7}"
                f"RS={stock['relative_strength']:<7}Vol={stock['volume_ratio']:<6}"
                f"Distance High={stock['distance_high']}%\n"
            )

    return OUTPUT_FILE
