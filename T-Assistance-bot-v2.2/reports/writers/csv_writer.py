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
    "breakout_level": "Breakout Resistance",
    "distance_breakout_points": "Points to Breakout",
    "distance_high": "Distance to Breakout %",
    "breakdown_level": "Breakdown Support",
    "distance_breakdown_points": "Points to Breakdown",
    "distance_low": "Distance to Breakdown %",
    "rank_score": "Rank",
    "strength": "Strength",
    "relative_strength": "Relative Strength",
    "volume_ratio": "Volume Ratio",
    "setup_type": "Setup",
    "opportunity_score": "Opportunity Score",
    "signal_stage": "Signal Stage",
    "trade_status": "Trade Status",
    "option_bias": "Option Bias",
    "timing_score": "Timing Score",
    "opportunity_remaining_pct": "Opportunity Remaining %",
    "grade": "Grade",
    "confidence": "Confidence",
    "reason": "Reason",
    "signal_created_time": "Signal Created Time",
    "last_updated_time": "Last Updated Time",
    "signal_age": "Signal Age",
    "is_late_entry": "Is Late Entry",
    "is_confirmed": "Is Confirmed",
    "is_momentum": "Is Momentum",
    "is_watchlist": "Is Watchlist",
    "entry_style": "Entry Style",
    "ideal_entry_zone": "Ideal Entry Zone",
    "current_price": "Current Price",
    "entry_distance_pct": "Distance %",
    "entry_quality": "Entry Quality",
    "rr_now": "RR Now",
    "rr_after_pullback": "RR After Pullback",
    "entry_status": "Entry Status",
    "entry_trigger": "Entry Trigger",
    "entry_reference": "Entry Reference",
    "entry_reason": "Entry Reason",
}


REVERSE_COLUMNS = {output: source for source, output in COLUMNS.items()}


def dataframe_to_results(frame):
    """Convert scanner.csv rows back to normalized writer records."""

    if frame is None or frame.empty:
        return []
    available = {column: REVERSE_COLUMNS[column] for column in frame.columns if column in REVERSE_COLUMNS}
    records = frame.rename(columns=available).to_dict("records")
    for record in records:
        for field in ("is_late_entry", "is_confirmed", "is_momentum", "is_watchlist"):
            value = record.get(field, False)
            if isinstance(value, str):
                record[field] = value.strip().upper() in ("TRUE", "1", "YES")
            else:
                record[field] = bool(value)
    return records


def write_csv_report(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(results)
    if df.empty:
        df = pd.DataFrame(columns=COLUMNS.values())
    else:
        for source in COLUMNS:
            if source not in df.columns:
                df[source] = ""
        df = df[list(COLUMNS)].rename(columns=COLUMNS)
    df.to_csv(OUTPUT_FILE, index=False)
    return OUTPUT_FILE
