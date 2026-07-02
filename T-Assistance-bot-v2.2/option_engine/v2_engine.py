"""Live Option Engine V2 orchestration and contract ranking."""

from datetime import datetime
import logging

import pandas as pd

from option_engine.intraday_rules import (
    build_intraday_underlying_plan,
)
from option_engine.oi_analysis import calculate_pcr
from option_engine.oi_confluence import analyze_confluence
from option_engine.option_config import MIN_ACTIVE_SCORE
from option_engine.option_signal import (
    calculate_index_signal_score,
)
from option_engine.providers import NullGreeksProvider
from option_engine.trade_thesis import build_trade_thesis, build_trade_trigger
from option_engine.v2_risk import build_entry_plan
from option_engine.v2_scoring import (
    confidence_stars,
    score_contract,
    trade_quality,
)


logger = logging.getLogger(__name__)

V2_REQUIRED_SCANNER_COLUMNS = (
    "Stock",
    "Sector",
    "Trend",
    "Action",
    "Close",
    "Strength",
    "Relative Strength",
    "Confidence",
    "Reason",
    "Signal Stage",
    "Trade Status",
    "Option Bias",
    "Timing Score",
    "Signal Created Time",
    "Last Updated Time",
    "Signal Age",
    "Is Late Entry",
    "Is Confirmed",
    "Is Momentum",
    "Is Watchlist",
)

V2_REQUIRED_INDEX_COLUMNS = (
    "Index",
    "Trend",
    "Change",
    "Close",
    "Day High",
    "Day Low",
)

V2_OUTPUT_COLUMNS = (
    "Asset Type", "Stock", "Sector", "Spot Price", "Stock Action",
    "Signal Stage", "Action", "Trade Status", "Option Bias", "Timing Score",
    "Signal Created Time", "Last Updated Time", "Signal Age",
    "Is Late Entry", "Is Confirmed", "Is Momentum", "Is Watchlist",
    "Original Stock Action", "Signal Bucket", "Momentum Reason",
    "Stock Trend", "Underlying Entry", "Underlying Target",
    "Underlying Target 2", "Underlying Stop Loss", "Underlying Risk Reward",
    "Underlying Plan Note",
    "Option Symbol", "Strike", "Expiry", "CE/PE", "Moneyness", "Lot Size",
    "LTP", "Bid", "Ask", "Volume", "Average Volume", "Volume Ratio", "OI",
    "Previous OI", "OI Change", "OI Change %", "OI Analysis", "Option Open",
    "Option High", "Option Low", "Option Close", "Premium Momentum", "PCR",
    "PCR Bias", "PCR Scope", "Call OI", "Put OI", "OI Ratio Signal",
    "Put Writing Confirmed", "Call Writing Confirmed", "Premium Support",
    "Premium Resistance", "Premium Breakout", "Spot Confirmation",
    "OI Price Confluence", "IV", "Delta", "Gamma", "Theta", "Vega",
    "Signal Score", "Confidence", "Trade Quality", "Entry", "SL",
    "Target", "Target 2", "Risk Reward", "Option Entry", "Option SL",
    "Option Target 1", "Option Target 2", "Option Risk Reward",
    "Selection Reason", "Why This Trade", "Trade Cautions",
    "Trade Trigger", "Reason", "Active",
)


class OptionEngineV2:
    def __init__(self, data_provider, greeks_provider=None):
        self.data_provider = data_provider
        self.greeks_provider = greeks_provider or NullGreeksProvider()

    @staticmethod
    def _validate_scanner(scanner):
        missing = [
            column for column in V2_REQUIRED_SCANNER_COLUMNS
            if column not in scanner.columns
        ]
        if missing:
            raise ValueError(
                "Scanner output is missing V2 column(s): " + ", ".join(missing)
            )

    @staticmethod
    def _validate_indexes(indexes):
        if indexes is None:
            return

        missing = [
            column for column in V2_REQUIRED_INDEX_COLUMNS
            if column not in indexes.columns
        ]
        if missing:
            raise ValueError(
                "Index output is missing V2 column(s): " + ", ".join(missing)
            )

    @staticmethod
    def _index_action(trend):
        trend = str(trend).strip().upper()
        if trend in ("BULLISH", "STRONG BULLISH"):
            return "BUY"
        if trend in ("BEARISH", "STRONG BEARISH"):
            return "SELL"
        return ""

    @staticmethod
    def _index_confidence(trend):
        return "★★★★☆" if str(trend).upper().startswith("STRONG") else "★★★☆☆"

    @staticmethod
    def _signed_index_strength(action, trend):
        strength = 85 if str(trend).upper().startswith("STRONG") else 65
        return strength if action == "BUY" else -strength

    @staticmethod
    def _signed_index_relative_strength(action, change):
        try:
            relative_strength = abs(float(change))
        except (TypeError, ValueError):
            relative_strength = 0.0
        return relative_strength if action == "BUY" else -relative_strength

    @classmethod
    def _build_index_candidates(cls, indexes):
        if indexes is None or indexes.empty:
            return pd.DataFrame(columns=V2_REQUIRED_SCANNER_COLUMNS)

        records = []
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for _, row in indexes.iterrows():
            index_name = str(row["Index"]).strip().upper()
            trend = str(row["Trend"]).strip().upper()
            action = cls._index_action(trend)
            if not action:
                continue

            change = row.get("Change", 0)
            score = calculate_index_signal_score(trend, change)
            setup = "BREAKOUT" if action == "BUY" else "BREAKDOWN"
            records.append(
                {
                    "Asset Type": "INDEX",
                    "Stock": index_name,
                    "Sector": "INDEX",
                    "Trend": trend,
                    "Status": "🟢 READY",
                    "Action": action,
                    "Original Stock Action": action,
                    "Signal Bucket": "CONFIRMED",
                    "Signal Stage": f"CONFIRMED {action}",
                    "Trade Status": "WAITING FOR ENTRY",
                    "Option Bias": "BUY CALL" if action == "BUY" else "BUY PUT",
                    "Timing Score": 100,
                    "Signal Created Time": timestamp,
                    "Last Updated Time": timestamp,
                    "Signal Age": "0m",
                    "Is Late Entry": False,
                    "Is Confirmed": True,
                    "Is Momentum": False,
                    "Is Watchlist": True,
                    "Momentum Reason": "",
                    "Close": row["Close"],
                    "Day High": row["Day High"],
                    "Day Low": row["Day Low"],
                    "Strength": cls._signed_index_strength(action, trend),
                    "Relative Strength": cls._signed_index_relative_strength(
                        action,
                        change,
                    ),
                    "Volume Ratio": 0,
                    "Setup": setup,
                    "Opportunity Score": score,
                    "Confidence": cls._index_confidence(trend),
                    "Reason": f"Index trend {trend}; day change {float(change):+.2f}%",
                }
            )

        return pd.DataFrame(records)

    @staticmethod
    def _underlying_plan(row):
        try:
            levels = build_intraday_underlying_plan(
                row.get("Asset Type", "STOCK"),
                row["Stock"],
                str(row["Action"]).strip().upper(),
                row["Close"],
                row.get("Day High", row["Close"]),
                row.get("Day Low", row["Close"]),
            )
        except (TypeError, ValueError):
            return {
                "entry": "-",
                "target": "-",
                "target_2": "-",
                "stop_loss": "-",
                "risk_reward": "-",
                "note": "Underlying levels unavailable",
            }

        return levels

    @staticmethod
    def _candidate_from_stock_row(row, action, bucket):
        candidate = row.copy()
        candidate["Asset Type"] = "STOCK"
        candidate["Original Stock Action"] = str(row["Action"]).strip().upper()
        candidate["Action"] = action
        candidate["Signal Bucket"] = bucket
        candidate["Momentum Reason"] = row.get("Reason", "") if bucket == "MOMENTUM" else ""
        return candidate

    @classmethod
    def _build_stock_candidates(cls, scanner):
        records = []
        for _, row in scanner.iterrows():
            stage = str(row["Signal Stage"]).strip().upper()
            if stage in ("CONFIRMED BUY", "CONFIRMED SELL"):
                action = "BUY" if stage.endswith("BUY") else "SELL"
                records.append(cls._candidate_from_stock_row(row, action, "CONFIRMED"))
            elif stage in ("MOMENTUM BUY", "MOMENTUM SELL"):
                action = "BUY" if stage.endswith("BUY") else "SELL"
                records.append(cls._candidate_from_stock_row(row, action, "MOMENTUM"))

        if not records:
            return pd.DataFrame(columns=list(scanner.columns) + ["Asset Type"])
        return pd.DataFrame(records)

    def _analyze_candidate(self, row):
        asset_type = str(row.get("Asset Type", "STOCK")).strip().upper() or "STOCK"
        stock = str(row["Stock"]).strip().upper()
        action = str(row["Action"]).strip().upper()
        spot = float(row["Close"])
        desired_type = "CE" if action == "BUY" else "PE"

        if self.data_provider is None:
            raise ValueError("Live option data provider is not configured")

        chain = list(self.data_provider.get_option_chain(stock, spot))
        if not chain:
            raise ValueError("No option contracts returned")

        strikes = sorted({item.contract.strike for item in chain})
        atm_strike = min(strikes, key=lambda strike: abs(strike - spot))
        pcr, pcr_bias = calculate_pcr(chain)

        ranked = []
        intraday_loader = getattr(self.data_provider, "get_intraday_candles", None)
        for snapshot in chain:
            if snapshot.contract.option_type != desired_type:
                continue
            analysis = score_contract(row, snapshot, atm_strike)
            candles = intraday_loader(snapshot.contract) if intraday_loader else []
            confluence = analyze_confluence(row, chain, snapshot, candles)
            analysis["score"] = round(
                max(0, min(analysis["score"] + confluence.score_adjustment, 100)),
                2,
            )
            ranked.append(
                (
                    analysis["score"],
                    snapshot.volume,
                    snapshot.oi,
                    snapshot,
                    analysis,
                    confluence,
                )
            )

        if not ranked:
            raise ValueError(f"No {desired_type} contracts returned")

        _, _, _, best, analysis, confluence = max(
            ranked,
            key=lambda item: item[:3],
        )
        underlying_plan = self._underlying_plan(row)
        plan = build_entry_plan(best)
        greeks = self.greeks_provider.calculate(best, spot)
        score = analysis["score"]
        quality = trade_quality(score)
        actionable_confluence = confluence.classification in (
            "CONFIRMED DIRECTIONAL BREAKOUT",
            "BREAKOUT - OI NOT FULLY CONFIRMED",
        )
        is_active = score >= MIN_ACTIVE_SCORE and actionable_confluence
        why_this_trade, trade_cautions = build_trade_thesis(
            row,
            best,
            analysis,
            confluence,
        )
        trade_trigger = build_trade_trigger(confluence, plan["entry"])
        selection_reason = (
            f"Best {desired_type} from nearest-expiry ATM±1 chain by score, "
            f"then volume, then OI; selected {analysis['moneyness']} strike "
            f"{best.contract.strike:g}"
        )

        pcr_text = "-" if pcr is None else round(pcr, 2)
        reason_parts = [
            str(row.get("Reason", "")),
            analysis["moneyness"],
            analysis["oi_analysis"],
            analysis["premium_momentum"],
            f"Volume ratio {best.volume_ratio:.2f}",
            f"PCR {pcr_text} {pcr_bias} (ATM±1)",
            confluence.classification,
        ]

        return {
            "Asset Type": asset_type,
            "Stock": stock,
            "Sector": row["Sector"],
            "Spot Price": round(spot, 2),
            "Stock Action": action,
            "Signal Stage": row.get("Signal Stage", ""),
            "Action": row.get("Action", action),
            "Trade Status": row.get("Trade Status", "NOT ACTIVE"),
            "Option Bias": row.get("Option Bias", ""),
            "Timing Score": row.get("Timing Score", 0),
            "Signal Created Time": row.get("Signal Created Time", ""),
            "Last Updated Time": row.get("Last Updated Time", ""),
            "Signal Age": row.get("Signal Age", ""),
            "Is Late Entry": row.get("Is Late Entry", False),
            "Is Confirmed": row.get("Is Confirmed", False),
            "Is Momentum": row.get("Is Momentum", False),
            "Is Watchlist": row.get("Is Watchlist", False),
            "Original Stock Action": row.get("Original Stock Action", action),
            "Signal Bucket": row.get("Signal Bucket", "CONFIRMED"),
            "Momentum Reason": row.get("Momentum Reason", ""),
            "Stock Trend": row["Trend"],
            "Underlying Entry": underlying_plan["entry"],
            "Underlying Target": underlying_plan["target"],
            "Underlying Target 2": underlying_plan["target_2"],
            "Underlying Stop Loss": underlying_plan["stop_loss"],
            "Underlying Risk Reward": underlying_plan["risk_reward"],
            "Underlying Plan Note": underlying_plan["note"],
            "Option Symbol": best.contract.tradingsymbol,
            "Strike": best.contract.strike,
            "Expiry": best.contract.expiry.isoformat(),
            "CE/PE": best.contract.option_type,
            "Moneyness": analysis["moneyness"],
            "Lot Size": best.contract.lot_size,
            "LTP": best.ltp,
            "Bid": best.bid,
            "Ask": best.ask,
            "Volume": best.volume,
            "Average Volume": round(best.average_volume, 2),
            "Volume Ratio": round(best.volume_ratio, 2),
            "OI": best.oi,
            "Previous OI": best.previous_oi,
            "OI Change": best.oi_change,
            "OI Change %": round(best.oi_change_percent, 2),
            "OI Analysis": analysis["oi_analysis"],
            "Option Open": best.open,
            "Option High": best.high,
            "Option Low": best.low,
            "Option Close": best.previous_close,
            "Premium Momentum": analysis["premium_momentum"],
            "PCR": pcr_text,
            "PCR Bias": pcr_bias,
            "PCR Scope": "ATM±1",
            "Call OI": confluence.call_oi,
            "Put OI": confluence.put_oi,
            "OI Ratio Signal": confluence.ratio_signal,
            "Put Writing Confirmed": confluence.put_writing,
            "Call Writing Confirmed": confluence.call_writing,
            "Premium Support": confluence.premium_support,
            "Premium Resistance": confluence.premium_resistance,
            "Premium Breakout": confluence.premium_breakout,
            "Spot Confirmation": confluence.spot_confirmation,
            "OI Price Confluence": confluence.classification,
            "IV": greeks.iv,
            "Delta": greeks.delta,
            "Gamma": greeks.gamma,
            "Theta": greeks.theta,
            "Vega": greeks.vega,
            "Signal Score": score,
            "Confidence": confidence_stars(score),
            "Trade Quality": quality,
            "Entry": plan["entry"],
            "SL": plan["stop_loss"],
            "Target": plan["target_1"],
            "Target 2": plan["target_2"],
            "Risk Reward": plan["risk_reward"],
            "Option Entry": plan["entry"],
            "Option SL": plan["stop_loss"],
            "Option Target 1": plan["target_1"],
            "Option Target 2": plan["target_2"],
            "Option Risk Reward": plan["risk_reward"],
            "Selection Reason": selection_reason,
            "Why This Trade": why_this_trade,
            "Trade Cautions": trade_cautions,
            "Trade Trigger": trade_trigger,
            "Reason": "; ".join(part for part in reason_parts if part),
            "Active": is_active,
        }

    def run(self, scanner, indexes=None):
        self._validate_scanner(scanner)
        self._validate_indexes(indexes)

        stock_candidates = self._build_stock_candidates(scanner)

        index_candidates = self._build_index_candidates(indexes)
        candidates = pd.concat(
            [stock_candidates, index_candidates],
            ignore_index=True,
            sort=False,
        )

        records = []
        errors = []
        for _, row in candidates.iterrows():
            stock = str(row["Stock"])
            try:
                records.append(self._analyze_candidate(row))
            except Exception as error:
                logger.exception("Option V2 analysis failed for %s", stock)
                errors.append(f"{stock}: {error}")

        if not records:
            return pd.DataFrame(columns=V2_OUTPUT_COLUMNS), errors

        results = pd.DataFrame(records).sort_values(
            ["Signal Score", "Volume", "OI"],
            ascending=False,
        )
        return results.reset_index(drop=True), errors
