import yfinance as yf
import pandas as pd

from config import (
    STOCKS,
    INDEXES,
    OUTPUT_TEXT_FILE,
    OUTPUT_CSV_FILE,
    SECTOR_MAP
)

from indicators.indicators import add_indicators
from scoring.scoring import calculate_strength
from reports.report_writer import (
    write_text_report,
    print_summary
)

# ==================================================
# INDEX STRENGTH
# ==================================================

index_results = {}

for index_name, symbol in INDEXES.items():

    df = yf.download(
        symbol,
        period="5d",
        interval="5m",
        progress=False
    )

    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)

    latest = df.iloc[-1]

    today_date = df.index[-1].date()

    today_df = df[
        df.index.date == today_date
    ]

    today_open = today_df.iloc[0]["Open"]

    change = (
        (latest["Close"] - today_open)
        / today_open
    ) * 100

    index_results[index_name] = round(
        float(change),
        2
    )

# ==================================================
# BENCHMARK
# ==================================================

nifty_change = index_results["NIFTY"]

# ==================================================
# STOCK SCAN
# ==================================================

results = []

for symbol in STOCKS:

    print("\n" + "=" * 60)
    print(symbol)
    print("=" * 60)

    try:

        df = yf.download(
            symbol,
            period="5d",
            interval="5m",
            progress=False
        )

        if hasattr(df.columns, "levels"):
            df.columns = df.columns.get_level_values(0)

        df = add_indicators(df)

        latest = df.iloc[-1]

        strength = calculate_strength(df)

        # ==========================================
        # TODAY DATA
        # ==========================================

        today_date = df.index[-1].date()

        today_df = df[
            df.index.date == today_date
        ]

        today_open = today_df.iloc[0]["Open"]

        day_change = (
            (latest["Close"] - today_open)
            / today_open
        ) * 100

        relative_strength = (
            day_change -
            nifty_change
        )

        # ==========================================
        # DAY RANGE
        # ==========================================

        day_high = today_df["High"].max()
        day_low = today_df["Low"].min()

        distance_from_high = (
            (day_high - latest["Close"])
            / latest["Close"]
        ) * 100

        distance_from_low = (
            (latest["Close"] - day_low)
            / latest["Close"]
        ) * 100

        # ==========================================
        # RANK SCORE
        # ==========================================

        rank_score = strength

        # ------------------------------------------
        # Relative Strength
        # ------------------------------------------

        if relative_strength > 1.5:
            rank_score += 30

        elif relative_strength > 0.5:
            rank_score += 15

        elif relative_strength < -1.5:
            rank_score -= 30

        elif relative_strength < -0.5:
            rank_score -= 15

        # ------------------------------------------
        # Volume
        # ------------------------------------------

        if latest["VOL_RATIO"] > 2:
            rank_score += 20

        elif latest["VOL_RATIO"] > 1.5:
            rank_score += 10

        # ------------------------------------------
        # Near Day High
        # ------------------------------------------

        if distance_from_high < 0.5:
            rank_score += 20

        elif distance_from_high < 1:
            rank_score += 10

        # ------------------------------------------
        # Near Day Low
        # ------------------------------------------

        if distance_from_low < 0.5:
            rank_score -= 20

        elif distance_from_low < 1:
            rank_score -= 10

        # ==========================================
        # SETUP TYPE
        # ==========================================

        setup_type = "NONE"

        if (
            rank_score >= 80 and
            distance_from_high < 0.5
        ):
            setup_type = "BREAKOUT CANDIDATE"

        elif (
            rank_score <= -40 and
            distance_from_low < 0.5
        ):
            setup_type = "BREAKDOWN CANDIDATE"


        # ==========================================
        # TREND LABEL
        # ==========================================

        if rank_score >= 80:
            trend = "STRONG BULLISH"

        elif rank_score >= 40:
            trend = "BULLISH"

        elif rank_score > -40:
            trend = "NEUTRAL"

        elif rank_score > -80:
            trend = "BEARISH"

        else:
            trend = "STRONG BEARISH"

        # ==========================================
        # STORE
        # ==========================================

        results.append({

            "symbol": symbol,

            "sector": SECTOR_MAP.get(
            symbol,
            "UNKNOWN"
        ),

            "setup_type": setup_type,

            "trend": trend,

            "close": round(float(latest["Close"]), 2),

            "high": round(float(latest["High"]), 2),

            "low": round(float(latest["Low"]), 2),

            "ema20": round(float(latest["EMA20"]), 2),

            "ema50": round(float(latest["EMA50"]), 2),

            "vwap": round(float(latest["VWAP"]), 2),

            "volume_ratio": round(
                float(latest["VOL_RATIO"]),
                2
            ),

            "day_change": round(
                float(day_change),
                2
            ),

            "relative_strength": round(
                float(relative_strength),
                2
            ),

            "strength": strength,

            "rank_score": rank_score,

            "day_high": round(
                float(day_high),
                2
            ),

            "day_low": round(
                float(day_low),
                2
            ),

            "dist_high": round(
                float(distance_from_high),
                2
            ),

            "dist_low": round(
                float(distance_from_low),
                2
            )
        })

    except Exception as e:

        print(
            f"Error processing {symbol}"
        )

        print(e)

# ==================================================
# SORT
# ==================================================

results = sorted(
    results,
    key=lambda x: x["rank_score"],
    reverse=True
)

# ==================================================
# SAVE CSV
# ==================================================

pd.DataFrame(
    results
).to_csv(
    OUTPUT_CSV_FILE,
    index=False
)

# ==================================================
# REPORTS
# ==================================================

write_text_report(
    OUTPUT_TEXT_FILE,
    index_results,
    results
)

print_summary(results)