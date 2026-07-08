"""Reusable fixed-basket OI snapshot tracker for custom strategies."""

import pandas as pd

from strategy_engine.config_utils import effective_trade_date
from strategy_engine.oi_utils import aggregate_snapshot, classify_regime, finite_round


def _snapshot_time(now, interval):
    timestamp = pd.Timestamp(now)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    return timestamp.floor(f"{int(interval)}min").strftime("%Y-%m-%d %H:%M:%S")


def update_oi_context(config, provider, state_store, runtime, spot, now):
    settings = config["settings"]
    trade_date = effective_trade_date(config, now)
    try:
        if not runtime.get("oi_universe"):
            reference = provider.nearest_atm_contract(
                config["underlying"], spot, "CE", as_of_date=trade_date
            )
            runtime["oi_expiry"] = reference["expiry"]
            runtime["oi_atm_reference"] = float(spot)
            runtime["oi_universe"] = provider.build_oi_universe(
                config["underlying"], reference["expiry"], spot,
                settings["oi_strikes_each_side"],
            )
        universe = runtime["oi_universe"]
        current_rows = provider.option_quotes(universe)
        if len(current_rows) < max(2, int(len(universe) * 0.8)):
            raise RuntimeError("Less than 80% of the locked OI strike basket returned quotes")

        timestamp = _snapshot_time(now, settings["oi_snapshot_interval_minutes"])
        history = state_store.oi_history(config["strategy_id"], trade_date)
        prior = history[history["Timestamp"].astype(str).lt(timestamp)] if not history.empty else history
        if prior is None or prior.empty:
            baseline_rows, previous_rows = current_rows, []
        else:
            baseline_rows = state_store.detail_at(
                config["strategy_id"], trade_date, prior.iloc[0]["Timestamp"]
            )
            previous_rows = state_store.detail_at(
                config["strategy_id"], trade_date, prior.iloc[-1]["Timestamp"]
            )
        aggregate = aggregate_snapshot(
            current_rows, baseline_rows, previous_rows, spot, timestamp, settings
        )
        state_store.append_snapshot(
            config["strategy_id"], trade_date, timestamp,
            aggregate, current_rows,
        )
        history = state_store.oi_history(config["strategy_id"], trade_date)
        regime, reason = classify_regime(history, settings)
        latest = history.iloc[-1]
        return {
            "regime": regime, "reason": reason,
            "oi_ce": finite_round(latest.get("Total CE OI"), 0),
            "oi_pe": finite_round(latest.get("Total PE OI"), 0),
            "structural_pcr": finite_round(latest.get("Structural PCR")),
            "cumulative_flow_ratio": finite_round(latest.get("Cumulative Flow Ratio")),
            "recent_flow_ratio": finite_round(latest.get("Recent Flow Ratio")),
        }
    except Exception as error:
        return {
            "regime": "DATA UNAVAILABLE", "reason": f"OI data unavailable: {error}",
            "oi_ce": None, "oi_pe": None,
            "structural_pcr": None, "cumulative_flow_ratio": None,
            "recent_flow_ratio": None,
        }
