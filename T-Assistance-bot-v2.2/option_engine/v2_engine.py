"""Live Option Engine V2 orchestration and contract ranking."""

import logging

import pandas as pd

from option_engine.oi_analysis import calculate_pcr
from option_engine.oi_confluence import analyze_confluence
from option_engine.option_config import MIN_ACTIVE_SCORE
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
)

V2_OUTPUT_COLUMNS = (
    "Stock", "Sector", "Spot Price", "Stock Action", "Stock Trend",
    "Option Symbol", "Strike", "Expiry", "CE/PE", "Moneyness", "Lot Size",
    "LTP", "Bid", "Ask", "Volume", "Average Volume", "Volume Ratio", "OI",
    "Previous OI", "OI Change", "OI Change %", "OI Analysis", "Option Open",
    "Option High", "Option Low", "Option Close", "Premium Momentum", "PCR",
    "PCR Bias", "PCR Scope", "Call OI", "Put OI", "OI Ratio Signal",
    "Put Writing Confirmed", "Call Writing Confirmed", "Premium Support",
    "Premium Resistance", "Premium Breakout", "Spot Confirmation",
    "OI Price Confluence", "IV", "Delta", "Gamma", "Theta", "Vega",
    "Signal Score", "Confidence", "Trade Quality", "Entry", "SL", "Target",
    "Target 2", "Risk Reward", "Why This Trade", "Trade Cautions",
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

    def _analyze_stock(self, row):
        stock = str(row["Stock"]).strip().upper()
        action = str(row["Action"]).strip().upper()
        spot = float(row["Close"])
        desired_type = "CE" if action == "BUY" else "PE"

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
            "Stock": stock,
            "Sector": row["Sector"],
            "Spot Price": round(spot, 2),
            "Stock Action": action,
            "Stock Trend": row["Trend"],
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
            "Why This Trade": why_this_trade,
            "Trade Cautions": trade_cautions,
            "Trade Trigger": trade_trigger,
            "Reason": "; ".join(part for part in reason_parts if part),
            "Active": is_active,
        }

    def run(self, scanner):
        self._validate_scanner(scanner)
        candidates = scanner[
            scanner["Action"].astype(str).str.upper().isin(("BUY", "SELL"))
        ]

        records = []
        errors = []
        for _, row in candidates.iterrows():
            stock = str(row["Stock"])
            try:
                records.append(self._analyze_stock(row))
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
