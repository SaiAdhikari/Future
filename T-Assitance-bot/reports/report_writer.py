# ==================================================
# TEXT REPORT WRITER
# ==================================================

def write_text_report(
    output_file,
    index_results,
    results
):

    with open(
        output_file,
        "w"
    ) as f:

        f.write(
            "TRADING SCANNER REPORT\n"
        )

        f.write(
            "=" * 60 + "\n\n"
        )

        # ==========================================
        # INDEX STRENGTH
        # ==========================================

        f.write(
            "INDEX STRENGTH\n"
        )

        f.write(
            "-" * 60 + "\n"
        )

        for index_name, value in index_results.items():

            f.write(
                f"{index_name:15} {value:.2f}%\n"
            )

        f.write("\n")

        # ==========================================
        # STOCK REPORT
        # ==========================================

        for stock in results:

            f.write(
                "=" * 60 + "\n"
            )

            f.write(
                f"{stock['symbol']} "
                f"({stock['sector']})\n"
            )

            f.write(
                "=" * 60 + "\n\n"
            )

            f.write(
                f"Trend              : {stock['trend']}\n"
            )

            f.write(
                f"Setup Type         : {stock['setup_type']}\n"
            )

            f.write(
                f"Rank Score         : {stock['rank_score']}\n"
            )

            f.write(
                f"Strength Score     : {stock['strength']}\n\n"
            )

            f.write(
                f"Price              : {stock['close']}\n"
            )

            f.write(
                f"EMA20              : {stock['ema20']}\n"
            )

            f.write(
                f"EMA50              : {stock['ema50']}\n"
            )

            f.write(
                f"VWAP               : {stock['vwap']}\n\n"
            )

            f.write(
                f"Volume Ratio       : {stock['volume_ratio']}\n"
            )

            f.write(
                f"Day Change         : {stock['day_change']}%\n"
            )

            f.write(
                f"Relative Strength  : {stock['relative_strength']}\n\n"
            )

            f.write(
                f"Day High           : {stock['day_high']}\n"
            )

            f.write(
                f"Day Low            : {stock['day_low']}\n\n"
            )

            f.write(
                f"Distance High      : {stock['dist_high']}%\n"
            )

            f.write(
                f"Distance Low       : {stock['dist_low']}%\n"
            )

            f.write("\n")

# ==================================================
# TERMINAL SUMMARY
# ==================================================

def print_summary(results):

    print("\n")
    print("=" * 60)
    print("TOP OPPORTUNITIES")
    print("=" * 60)

    for stock in results[:10]:

        print(
            f"{stock['symbol']:15} "
            f"Trend={stock['trend']:15} "
            f"Rank={stock['rank_score']:>4} "
            f"RS={stock['relative_strength']:>6} "
            f"Vol={stock['volume_ratio']:>5}"
        )