"""Open-interest interpretation and put-call ratio analysis."""


def classify_oi(price_change_percent, oi_change):
    price_up = price_change_percent > 0
    oi_up = oi_change > 0

    if price_up and oi_up:
        return "LONG BUILD-UP"
    if not price_up and oi_up:
        return "SHORT BUILD-UP"
    if not price_up and not oi_up:
        return "LONG UNWINDING"
    return "SHORT COVERING"


def calculate_pcr(snapshots):
    call_oi = sum(item.oi for item in snapshots if item.contract.option_type == "CE")
    put_oi = sum(item.oi for item in snapshots if item.contract.option_type == "PE")
    ratio = (put_oi / call_oi) if call_oi > 0 else None

    if ratio is None:
        classification = "UNAVAILABLE"
    elif ratio > 1.20:
        classification = "BULLISH"
    elif ratio < 0.80:
        classification = "BEARISH"
    else:
        classification = "NEUTRAL"

    return ratio, classification
