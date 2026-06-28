# ==========================================
# SECTOR ENGINE
# ==========================================

from collections import defaultdict


def calculate_sector_strength(results):

    sector_data = defaultdict(list)

    for stock in results:

        sector_data[
            stock["sector"]
        ].append(stock)

    sector_summary = []

    for sector, stocks in sector_data.items():

        avg_rank = sum(
            x["rank_score"]
            for x in stocks
        ) / len(stocks)

        avg_strength = sum(
            x["strength"]
            for x in stocks
        ) / len(stocks)

        bullish = len([
            x for x in stocks
            if x["strength"] > 0
        ])

        bearish = len([
            x for x in stocks
            if x["strength"] < 0
        ])

        sector_summary.append({

            "sector": sector,

            "avg_rank": round(avg_rank,1),

            "avg_strength": round(avg_strength, 1),

            "bullish": bullish,

            "bearish": bearish

        })

    sector_summary.sort(

        key=lambda x:x["avg_rank"],

        reverse=True

    )

    return sector_summary
