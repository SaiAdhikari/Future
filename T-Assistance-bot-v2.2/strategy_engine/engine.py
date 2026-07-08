"""Registry runner that keeps every custom strategy independent."""

from pathlib import Path
import sys


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime
import importlib

import pandas as pd

from strategy_engine.models import StrategyResult
from strategy_engine.config_utils import normalized_strategy_config
from strategy_engine.oi_utils import aggregate_snapshot, classify_regime, finite_round
from strategy_engine.provider import StrategyDataError, ZerodhaStrategyProvider
from strategy_engine.state import StrategyStateStore
from strategy_engine.strategy_config import STRATEGY_REGISTRY


def _load_strategy(path):
    module_name, class_name = path.split(":", 1)
    return getattr(importlib.import_module(module_name), class_name)()


def _failure(config, side, reason, now):
    return StrategyResult(
        strategy_id=config.get("strategy_id", "UNKNOWN"),
        strategy_name=config.get("strategy_name", "Unknown Strategy"),
        underlying=config.get("underlying", "-"),
        option_type=side.get("option_type", "-"),
        option_symbol=side.get("tradingsymbol", "-"),
        priority=int(config.get("priority", 0)), signal_stage="DATA_UNAVAILABLE",
        status="DATA / CONFIG FAILURE", action="WAIT",
        last_updated_time=pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        reason=reason,
    )


def _validate_contract_matches_side(contract, side):
    expected = side.get("strike")
    if expected in (None, "", "-"):
        return
    actual = contract.get("strike")
    if actual in (None, "", "-"):
        return
    if abs(float(actual) - float(expected)) > 0.01:
        raise StrategyDataError(
            f"Configured {side.get('option_type', '-')} strike mismatch: "
            f"{side.get('tradingsymbol')} resolves to strike {actual}, "
            f"but strategy_config.py says {expected}. Fix the symbol or strike."
        )


class StrategyEngine:
    def __init__(self, provider=None, state_store=None, registry=None):
        self.provider = provider or ZerodhaStrategyProvider()
        self.state_store = state_store or StrategyStateStore()
        self.registry = registry if registry is not None else STRATEGY_REGISTRY

    @staticmethod
    def _validate(config, now):
        required = ("strategy_id", "strategy_name", "strategy_class", "underlying", "trade_date", "expiry_date")
        missing = [field for field in required if not config.get(field)]
        if missing:
            raise ValueError(f"Missing strategy configuration: {', '.join(missing)}")
        trade_date = pd.Timestamp(config["trade_date"]).date()
        expiry = pd.Timestamp(config["expiry_date"]).date()
        if expiry < trade_date:
            raise ValueError("Strategy expiry is before its configured trade date")
        if pd.Timestamp(now).date() != trade_date:
            raise ValueError(f"Strategy is configured for {trade_date}; update trade_date before running")
        for key in ("ce", "pe"):
            side = config[key]
            if not side.get("enabled", False):
                continue
            if not side.get("tradingsymbol"):
                raise ValueError(f"{key.upper()} tradingsymbol is missing")
            for field in ("premium_support_zones", "premium_resistance_zones"):
                zones = side.get(field, [])
                if not zones or len(list(zones)) != len(set(zones)):
                    raise ValueError(f"{key.upper()} {field} must be non-empty and unique")

    @staticmethod
    def _snapshot_time(now, interval):
        timestamp = pd.Timestamp(now)
        if timestamp.tzinfo is not None:
            timestamp = timestamp.tz_localize(None)
        return timestamp.floor(f"{int(interval)}min").strftime("%Y-%m-%d %H:%M:%S")

    def _run_one(self, config, now):
        if config.get("trade_date"):
            config = normalized_strategy_config(config, now)
        strategy = _load_strategy(config["strategy_class"])
        if hasattr(strategy, "run"):
            return strategy.run(config, self.provider, self.state_store, now)
        sides = [config[key] for key in ("ce", "pe") if config[key].get("enabled", False)]
        try:
            self._validate(config, now)
        except (ValueError, TypeError) as error:
            return [_failure(config, side, str(error), now) for side in sides], [str(error)]

        payload, runtime = self.state_store.load_runtime(config["strategy_id"], config["trade_date"])
        contracts = {}
        try:
            for side in sides:
                contracts[side["option_type"]] = self.provider.resolve_contract(
                    side["tradingsymbol"], config["expiry_date"], side["option_type"]
                )
                _validate_contract_matches_side(contracts[side["option_type"]], side)
            spot = self.provider.spot_price(config["spot_quote"])
            if not runtime.get("oi_universe"):
                runtime["oi_universe"] = self.provider.build_oi_universe(
                    config["underlying"], config["expiry_date"], spot,
                    config["settings"]["oi_strikes_each_side"],
                )
                runtime["oi_atm_reference"] = spot

            universe = runtime["oi_universe"]
            all_contracts = list(universe)
            existing = {contract["tradingsymbol"] for contract in all_contracts}
            for contract in contracts.values():
                if contract["tradingsymbol"] not in existing:
                    all_contracts.append(contract)
            quotes = self.provider.option_quotes(all_contracts)
            quote_map = {row["tradingsymbol"]: row for row in quotes}
            oi_symbols = {contract["tradingsymbol"] for contract in universe}
            oi_rows = [row for row in quotes if row["tradingsymbol"] in oi_symbols]
            if len(oi_rows) < max(2, int(len(universe) * 0.8)):
                raise StrategyDataError("Less than 80% of the locked OI strike basket returned quotes")

            snapshot_time = self._snapshot_time(now, config["settings"]["oi_snapshot_interval_minutes"])
            history = self.state_store.oi_history(config["strategy_id"], config["trade_date"])
            prior_history = history[history["Timestamp"].astype(str).lt(snapshot_time)] if not history.empty else history
            if prior_history is None or prior_history.empty:
                baseline_rows = oi_rows
                previous_rows = []
            else:
                baseline_time = prior_history.iloc[0]["Timestamp"]
                previous_time = prior_history.iloc[-1]["Timestamp"]
                baseline_rows = self.state_store.detail_at(config["strategy_id"], config["trade_date"], baseline_time)
                previous_rows = self.state_store.detail_at(config["strategy_id"], config["trade_date"], previous_time)
            aggregate = aggregate_snapshot(
                oi_rows, baseline_rows, previous_rows, spot, snapshot_time, config["settings"]
            )
            self.state_store.append_snapshot(
                config["strategy_id"], config["trade_date"], snapshot_time, aggregate, oi_rows
            )
            history = self.state_store.oi_history(config["strategy_id"], config["trade_date"])
            regime, regime_reason = classify_regime(history, config["settings"])
            latest = history.iloc[-1]
            oi_context = {
                "regime": regime, "reason": regime_reason,
                "structural_pcr": finite_round(latest.get("Structural PCR")),
                "cumulative_flow_ratio": finite_round(latest.get("Cumulative Flow Ratio")),
                "recent_flow_ratio": finite_round(latest.get("Recent Flow Ratio")),
            }
        except Exception as error:
            if "strike mismatch" in str(error):
                reason = str(error)
                return [_failure(config, side, reason, now) for side in sides], [reason]
            oi_context = {
                "regime": "DATA UNAVAILABLE", "reason": f"OI data unavailable: {error}",
                "structural_pcr": None, "cumulative_flow_ratio": None,
                "recent_flow_ratio": None,
            }
            quote_map = {}
            try:
                fallback_quotes = self.provider.option_quotes(list(contracts.values()))
                quote_map = {row["tradingsymbol"]: row for row in fallback_quotes}
            except Exception:
                pass

        results = []
        errors = []
        for side in sides:
            contract = contracts.get(side["option_type"])
            quote = quote_map.get(side["tradingsymbol"])
            if contract is None or quote is None:
                reason = f"No usable quote for configured {side['option_type']} contract {side['tradingsymbol']}"
                results.append(_failure(config, side, reason, now))
                errors.append(reason)
                continue
            try:
                candles = self.provider.intraday_candles(
                    contract, config["settings"]["timeframe"], config["settings"]["lookback_days"]
                )
                side_state = runtime.setdefault("sides", {}).get(side["option_type"], {})
                result, side_state = strategy.evaluate_side(
                    config, side, contract, candles, quote["ltp"], oi_context,
                    side_state, now,
                )
                runtime["sides"][side["option_type"]] = side_state
                results.append(result)
            except Exception as error:
                reason = f"{side['option_type']} analysis failed: {error}"
                results.append(_failure(config, side, reason, now))
                errors.append(reason)
        self.state_store.save_runtime(payload)
        return results, errors

    def run(self, now=None):
        now = now or datetime.now()
        results = []
        errors = []
        configs = {}
        for config in self.registry:
            if not config.get("enabled", False):
                continue
            if config.get("trade_date"):
                config = normalized_strategy_config(config, now)
            configs[config.get("strategy_id")] = config
            strategy_results, strategy_errors = self._run_one(config, now)
            results.extend(strategy_results)
            errors.extend(strategy_errors)

        generated_at = pd.Timestamp(now).strftime("%Y-%m-%d %H:%M:%S")
        for result in results:
            config = configs.get(result.strategy_id, {})
            result.priority = int(result.priority or config.get("priority", 0))
            result.strategy_key = result.strategy_key or result.strategy_id
            result.generated_at = generated_at
            if result.timeframe == "-":
                result.timeframe = str(config.get("settings", {}).get("timeframe", "-"))
            if result.expiry_date == "-":
                result.expiry_date = str(config.get("expiry_date", config.get("option_expiry", "-")))
            if result.signal_stage == "NO_SIGNAL" and result.strategy_id == "NIFTY_OPTION_ZONE_BREAKOUT_RETEST":
                if result.status in {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT", "TARGET 2 HIT"}:
                    result.signal_stage = "RETEST_BUY"
                elif result.status in {"PRE-BREAKOUT WATCH", "WAITING FOR BREAKOUT", "WAITING FOR RETEST", "WAITING FOR SUPPORT"}:
                    result.signal_stage = "WATCH_BREAKOUT"
                elif result.status == "FAILED BREAKOUT":
                    result.signal_stage = "FAILED_BREAKOUT"
            if result.signal_stage == "NO_SIGNAL":
                if result.status in {"WAITING FOR ENTRY", "ACTIVE", "TARGET 1 HIT"}:
                    result.signal_stage = "TRIGGERED"
                elif result.status in {
                    "TARGET 2 HIT", "SL HIT", "EXPIRED", "INVALIDATED",
                    "INVALIDATED BEFORE ENTRY", "SETUP RANGE TOO WIDE",
                }:
                    result.signal_stage = "CLOSED"
                elif result.status in {"DATA UNAVAILABLE", "DATA / CONFIG FAILURE"}:
                    result.signal_stage = "DATA_UNAVAILABLE"

        active_by_contract = {}
        for result in results:
            if result.action == "BUY" and result.option_symbol not in {"", "-"}:
                active_by_contract.setdefault(result.option_symbol, []).append(result)
        for group in active_by_contract.values():
            for result in group:
                result.confluence_count = len(group)

        results.sort(
            key=lambda result: (
                0 if result.action == "BUY" else 1,
                -int(result.priority or 0),
                -float(result.strategy_quality or 0),
                result.strategy_name,
            )
        )
        return results, errors


def main():
    """Run all enabled strategies without integrating them into start.py."""
    from core.session_manager import connect
    from strategy_engine.reports import SIGNAL_STATUSES, WATCH_STATUSES, write_strategy_reports

    print("Trading Assistant Strategy Engine")
    print("Reading enabled strategy configurations...")
    try:
        connect()
        results, errors = StrategyEngine().run()
        paths = write_strategy_reports(results, errors)
    except (RuntimeError, ValueError) as error:
        print(f"Strategy Engine Error: {error}")
        return 1
    signal_count = sum(result.status in SIGNAL_STATUSES for result in results)
    watch_count = sum(result.status in WATCH_STATUSES for result in results)
    print(f"Confirmed strategy signals: {signal_count}")
    print(f"Strategy watchlist: {watch_count}")
    print(f"Failures / closed: {len(results) - signal_count - watch_count}")
    print(f"Strategy summary: {paths['summary']}")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
