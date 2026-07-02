"""Zerodha-backed live option-chain provider for Option Engine V2."""

from datetime import date, datetime, timedelta
import logging
import time

import pandas as pd

from option_engine.models import OptionContract, OptionSnapshot
from option_engine.option_config import (
    AVERAGE_VOLUME_DAYS,
    CHAIN_STRIKES_EACH_SIDE,
    HISTORICAL_LOOKBACK_DAYS,
    HISTORICAL_REQUEST_DELAY,
    NFO_INSTRUMENT_CACHE,
    OPTION_CACHE_DIR,
)


logger = logging.getLogger(__name__)


class OptionDataError(RuntimeError):
    """Raised when a usable option chain cannot be obtained."""


class ZerodhaOptionProvider:
    def __init__(self, kite=None):
        if kite is None:
            from data.kite_client import get_kite
            kite = get_kite()
        self.kite = kite
        self._instruments = None

    def _download_instruments(self):
        instruments = pd.DataFrame(self.kite.instruments("NFO"))
        if instruments.empty:
            raise OptionDataError("Zerodha returned an empty NFO instrument list")

        OPTION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        instruments.to_csv(NFO_INSTRUMENT_CACHE, index=False)
        return instruments

    def _load_instruments(self):
        if self._instruments is not None:
            return self._instruments

        cache_is_current = (
            NFO_INSTRUMENT_CACHE.exists()
            and datetime.fromtimestamp(NFO_INSTRUMENT_CACHE.stat().st_mtime).date()
            == date.today()
        )
        if cache_is_current:
            instruments = pd.read_csv(NFO_INSTRUMENT_CACHE)
        else:
            instruments = self._download_instruments()

        instruments["expiry"] = pd.to_datetime(
            instruments["expiry"],
            errors="coerce",
        ).dt.date
        instruments["strike"] = pd.to_numeric(
            instruments["strike"],
            errors="coerce",
        )
        self._instruments = instruments
        return instruments

    def _contracts(self, underlying, spot_price):
        instruments = self._load_instruments()
        name = str(underlying).strip().upper()

        chain = instruments[
            (instruments["name"].astype(str).str.upper() == name)
            & (instruments["instrument_type"].isin(("CE", "PE")))
            & (instruments["expiry"].notna())
            & (instruments["expiry"] >= date.today())
        ].copy()

        if chain.empty:
            raise OptionDataError(f"No live NFO option contracts found for {name}")

        expiry = min(chain["expiry"])
        chain = chain[chain["expiry"] == expiry]
        strikes = sorted(float(value) for value in chain["strike"].dropna().unique())
        if not strikes:
            raise OptionDataError(f"No strikes found for {name} expiry {expiry}")

        atm_index = min(
            range(len(strikes)),
            key=lambda index: abs(strikes[index] - float(spot_price)),
        )
        lower = max(0, atm_index - CHAIN_STRIKES_EACH_SIDE)
        upper = min(len(strikes), atm_index + CHAIN_STRIKES_EACH_SIDE + 1)
        selected_strikes = set(strikes[lower:upper])
        chain = chain[chain["strike"].astype(float).isin(selected_strikes)]

        contracts = []
        for _, row in chain.iterrows():
            contracts.append(
                OptionContract(
                    underlying=name,
                    tradingsymbol=str(row["tradingsymbol"]),
                    instrument_token=int(row["instrument_token"]),
                    expiry=row["expiry"],
                    strike=float(row["strike"]),
                    option_type=str(row["instrument_type"]),
                    lot_size=(
                        int(row["lot_size"])
                        if pd.notna(row.get("lot_size"))
                        else 0
                    ),
                )
            )
        return contracts

    @staticmethod
    def _top_depth_price(quote, side):
        levels = quote.get("depth", {}).get(side, [])
        if not levels:
            return 0.0
        return float(levels[0].get("price", 0) or 0)

    def _history_stats(self, contract):
        to_date = datetime.now()
        from_date = to_date - timedelta(days=HISTORICAL_LOOKBACK_DAYS)

        try:
            candles = self.kite.historical_data(
                instrument_token=contract.instrument_token,
                from_date=from_date,
                to_date=to_date,
                interval="day",
                continuous=False,
                oi=True,
            )
        except Exception:
            logger.exception("Historical option data failed for %s", contract.tradingsymbol)
            return 0, 0.0

        completed = [
            candle for candle in candles
            if candle.get("date") and candle["date"].date() < date.today()
        ]
        if not completed:
            return 0, 0.0

        previous_oi = int(completed[-1].get("oi", 0) or 0)
        recent = completed[-AVERAGE_VOLUME_DAYS:]
        average_volume = sum(int(candle.get("volume", 0) or 0) for candle in recent)
        average_volume = average_volume / len(recent) if recent else 0.0
        return previous_oi, average_volume

    def get_option_chain(self, underlying, spot_price):
        contracts = self._contracts(underlying, spot_price)
        quote_keys = [f"NFO:{contract.tradingsymbol}" for contract in contracts]
        quotes = self.kite.quote(quote_keys)

        snapshots = []
        for position, contract in enumerate(contracts):
            key = f"NFO:{contract.tradingsymbol}"
            quote = quotes.get(key)
            if not quote:
                logger.warning("No quote returned for %s", key)
                continue

            if position:
                time.sleep(HISTORICAL_REQUEST_DELAY)
            previous_oi, average_volume = self._history_stats(contract)
            ohlc = quote.get("ohlc", {})

            snapshots.append(
                OptionSnapshot(
                    contract=contract,
                    ltp=float(quote.get("last_price", 0) or 0),
                    bid=self._top_depth_price(quote, "buy"),
                    ask=self._top_depth_price(quote, "sell"),
                    volume=int(quote.get("volume", 0) or 0),
                    oi=int(quote.get("oi", 0) or 0),
                    previous_oi=previous_oi,
                    average_volume=average_volume,
                    open=float(ohlc.get("open", 0) or 0),
                    high=float(ohlc.get("high", 0) or 0),
                    low=float(ohlc.get("low", 0) or 0),
                    previous_close=float(ohlc.get("close", 0) or 0),
                )
            )

        if not snapshots:
            raise OptionDataError(f"No live option quotes available for {underlying}")
        return snapshots

    def get_intraday_candles(self, contract):
        to_date = datetime.now()
        from_date = to_date - timedelta(days=5)
        time.sleep(HISTORICAL_REQUEST_DELAY)

        try:
            candles = self.kite.historical_data(
                instrument_token=contract.instrument_token,
                from_date=from_date,
                to_date=to_date,
                interval="5minute",
                continuous=False,
                oi=True,
            )
        except Exception:
            logger.exception("Intraday premium data failed for %s", contract.tradingsymbol)
            return []

        return candles
