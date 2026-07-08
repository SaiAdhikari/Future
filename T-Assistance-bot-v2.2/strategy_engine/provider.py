"""Read-only Zerodha adapter used only by the independent strategy engine."""

from datetime import date, datetime, timedelta
import time

import pandas as pd

from data.kite_client import get_kite
from strategy_engine.strategy_config import STRATEGY_CACHE_DIR


NFO_CACHE = STRATEGY_CACHE_DIR / "nfo_instruments.csv"


class StrategyDataError(RuntimeError):
    pass


class ZerodhaStrategyProvider:
    def __init__(self, kite=None):
        self.kite = kite or get_kite()
        self._instruments = None

    def instruments(self):
        if self._instruments is not None:
            return self._instruments
        current = NFO_CACHE.exists() and datetime.fromtimestamp(NFO_CACHE.stat().st_mtime).date() == date.today()
        if current:
            frame = pd.read_csv(NFO_CACHE)
        else:
            frame = pd.DataFrame(self.kite.instruments("NFO"))
            if frame.empty:
                raise StrategyDataError("Zerodha returned an empty NFO instrument list")
            NFO_CACHE.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(NFO_CACHE, index=False)
        frame["expiry"] = pd.to_datetime(frame["expiry"], errors="coerce").dt.date
        frame["strike"] = pd.to_numeric(frame["strike"], errors="coerce")
        self._instruments = frame
        return frame

    def resolve_contract(self, tradingsymbol, expiry_date=None, option_type=None):
        instruments = self.instruments()
        rows = instruments[instruments["tradingsymbol"].astype(str).eq(str(tradingsymbol))]
        if expiry_date:
            rows = rows[rows["expiry"].eq(pd.Timestamp(expiry_date).date())]
        if option_type:
            rows = rows[rows["instrument_type"].astype(str).eq(str(option_type))]
        if rows.empty:
            raise StrategyDataError(f"Configured option contract not found: {tradingsymbol}")
        row = rows.iloc[0]
        return {
            "tradingsymbol": str(row["tradingsymbol"]),
            "instrument_token": int(row["instrument_token"]),
            "expiry": str(row["expiry"]),
            "strike": float(row["strike"]),
            "option_type": str(row["instrument_type"]),
        }

    def spot_price(self, quote_key):
        quote = self.kite.quote([quote_key]).get(quote_key)
        if not quote:
            raise StrategyDataError(f"No spot quote returned for {quote_key}")
        return float(quote.get("last_price", 0) or 0)

    def index_candles(self, quote_key, timeframe="5minute", lookback_days=3, now=None):
        quote = self.kite.quote([quote_key]).get(quote_key)
        if not quote or not quote.get("instrument_token"):
            raise StrategyDataError(f"No index instrument token returned for {quote_key}")
        to_date = now or datetime.now()
        time.sleep(0.35)
        return self.kite.historical_data(
            instrument_token=int(quote["instrument_token"]),
            from_date=to_date - timedelta(days=int(lookback_days)),
            to_date=to_date,
            interval=timeframe,
            continuous=False,
            oi=False,
        )

    def equity_candles(self, symbol, timeframe="5minute", lookback_days=5, now=None):
        quote_key = f"NSE:{str(symbol).upper()}"
        quote = self.kite.quote([quote_key]).get(quote_key)
        if not quote or not quote.get("instrument_token"):
            raise StrategyDataError(f"No equity instrument token returned for {quote_key}")
        to_date = now or datetime.now()
        time.sleep(0.20)
        return self.kite.historical_data(
            instrument_token=int(quote["instrument_token"]),
            from_date=to_date - timedelta(days=int(lookback_days)),
            to_date=to_date,
            interval=timeframe,
            continuous=False,
            oi=False,
        )

    def nearest_atm_contract(self, underlying, spot, option_type, as_of_date=None):
        instruments = self.instruments()
        as_of = pd.Timestamp(as_of_date or date.today()).date()
        chain = instruments[
            instruments["name"].astype(str).str.upper().eq(str(underlying).upper())
            & instruments["instrument_type"].astype(str).eq(str(option_type))
            & instruments["expiry"].ge(as_of)
        ].copy()
        if chain.empty:
            raise StrategyDataError(f"No live {underlying} {option_type} contracts found")
        expiry = min(chain["expiry"])
        chain = chain[chain["expiry"].eq(expiry)]
        position = (chain["strike"].astype(float) - float(spot)).abs().idxmin()
        row = chain.loc[position]
        return {
            "tradingsymbol": str(row["tradingsymbol"]),
            "instrument_token": int(row["instrument_token"]),
            "expiry": str(row["expiry"]), "strike": float(row["strike"]),
            "option_type": str(row["instrument_type"]),
        }

    def build_oi_universe(self, underlying, expiry_date, spot, strikes_each_side):
        instruments = self.instruments()
        expiry = pd.Timestamp(expiry_date).date()
        chain = instruments[
            instruments["name"].astype(str).str.upper().eq(str(underlying).upper())
            & instruments["expiry"].eq(expiry)
            & instruments["instrument_type"].isin(("CE", "PE"))
        ].copy()
        if chain.empty:
            raise StrategyDataError(f"No {underlying} option chain found for expiry {expiry}")
        strikes = sorted(float(value) for value in chain["strike"].dropna().unique())
        atm_position = min(range(len(strikes)), key=lambda position: abs(strikes[position] - float(spot)))
        lower = max(0, atm_position - int(strikes_each_side))
        upper = min(len(strikes), atm_position + int(strikes_each_side) + 1)
        selected = set(strikes[lower:upper])
        chain = chain[chain["strike"].astype(float).isin(selected)]
        contracts = []
        for _, row in chain.sort_values(["strike", "instrument_type"]).iterrows():
            contracts.append({
                "tradingsymbol": str(row["tradingsymbol"]),
                "instrument_token": int(row["instrument_token"]),
                "expiry": str(row["expiry"]),
                "strike": float(row["strike"]),
                "option_type": str(row["instrument_type"]),
            })
        if not contracts:
            raise StrategyDataError("Fixed OI strike basket could not be created")
        return contracts

    def option_quotes(self, contracts):
        keys = [f"NFO:{contract['tradingsymbol']}" for contract in contracts]
        raw = self.kite.quote(keys)
        rows = []
        for contract in contracts:
            key = f"NFO:{contract['tradingsymbol']}"
            quote = raw.get(key)
            if not quote:
                continue
            timestamp = quote.get("timestamp") or datetime.now()
            rows.append({
                **contract,
                "timestamp": str(timestamp),
                "oi": int(quote.get("oi", 0) or 0),
                "ltp": float(quote.get("last_price", 0) or 0),
                "volume": int(quote.get("volume", 0) or 0),
            })
        if not rows:
            raise StrategyDataError("No live option quotes returned for the strategy contracts")
        return rows

    def intraday_candles(self, contract, timeframe="5minute", lookback_days=5):
        time.sleep(0.35)
        return self.kite.historical_data(
            instrument_token=int(contract["instrument_token"]),
            from_date=datetime.now() - timedelta(days=int(lookback_days)),
            to_date=datetime.now(),
            interval=timeframe,
            continuous=False,
            oi=True,
        )
