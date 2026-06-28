from pathlib import Path


OUTPUT_FILE = Path("output/live/breakdown_candidates.txt")


def write_breakdown_candidates(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    candidates = [
        stock for stock in results
        if stock["setup_type"] == "BREAKDOWN CANDIDATE"
    ]

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        file.write("BREAKDOWN CANDIDATES\n")
        file.write("=" * 80 + "\n")
        for stock in candidates:
            file.write(
                f"{stock['symbol']:<14}Rank={stock['rank_score']:<7}"
                f"RS={stock['relative_strength']:<7}Vol={stock['volume_ratio']:<6}"
                f"Distance Low={stock['distance_low']}%\n"
            )

    return OUTPUT_FILE
