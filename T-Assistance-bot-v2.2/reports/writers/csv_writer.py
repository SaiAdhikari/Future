import pandas as pd
from pathlib import Path


OUTPUT_FILE = Path("output/live/scanner.csv")

COLUMNS = {
    "symbol": "Stock",
    "sector": "Sector",
    "trend": "Trend",
    "status": "Status",
    "action": "Action",
    "close": "Close",
    "day_high": "Day High",
    "day_low": "Day Low",
    "rank_score": "Rank",
    "strength": "Strength",
    "relative_strength": "Relative Strength",
    "volume_ratio": "Volume Ratio",
    "setup_type": "Setup",
    "opportunity_score": "Opportunity Score",
    "grade": "Grade",
    "confidence": "Confidence",
    "reason": "Reason",
}


def write_csv_report(results):

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(results)
    if df.empty:
        df = pd.DataFrame(columns=COLUMNS.values())
    else:
        df = df[list(COLUMNS)].rename(columns=COLUMNS)

    df.to_csv(
        OUTPUT_FILE,
        index=False
    )

    return OUTPUT_FILE
