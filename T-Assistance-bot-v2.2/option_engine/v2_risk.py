"""Premium-based entry, stop and target planning for long options."""

from option_engine.option_config import (
    PREMIUM_MAX_RISK_PERCENT,
    PREMIUM_MIN_RISK_PERCENT,
    PREMIUM_TARGET_1_RR,
    PREMIUM_TARGET_2_RR,
)


def build_entry_plan(snapshot):
    entry = snapshot.ask if snapshot.ask > 0 else snapshot.ltp
    if entry <= 0:
        raise ValueError("Option has no usable ask or LTP")

    structural_risk = entry - snapshot.low if 0 < snapshot.low < entry else 0
    minimum_risk = entry * (PREMIUM_MIN_RISK_PERCENT / 100)
    maximum_risk = entry * (PREMIUM_MAX_RISK_PERCENT / 100)
    risk = min(max(structural_risk, minimum_risk), maximum_risk)

    stop_loss = max(entry - risk, 0.05)
    target_1 = entry + (risk * PREMIUM_TARGET_1_RR)
    target_2 = entry + (risk * PREMIUM_TARGET_2_RR)

    return {
        "entry": round(entry, 2),
        "stop_loss": round(stop_loss, 2),
        "target_1": round(target_1, 2),
        "target_2": round(target_2, 2),
        "risk_reward": f"1:{PREMIUM_TARGET_1_RR:g} / 1:{PREMIUM_TARGET_2_RR:g}",
    }
