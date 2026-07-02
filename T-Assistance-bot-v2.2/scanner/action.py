# ==========================================
# ACTION ENGINE
# ==========================================


def calculate_action(stock):

    status = stock["status"]

    if status == "🟢 READY":

        if stock["trend"] in [

            "STRONG BULLISH",

            "BULLISH"

        ]:

            return "BUY"

        return "SELL"

    if status == "🟡 WATCHING":

        return "PREPARE"

    if status == "🔵 BUILDING":

        return "OBSERVE"

    return "AVOID"