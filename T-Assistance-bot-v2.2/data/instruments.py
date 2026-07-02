"""
==================================================
Trading Assistant V2.2
Instrument Manager
==================================================
"""

from pathlib import Path
import logging

import pandas as pd

from data.kite_client import get_kite

CACHE_FILE = Path("output/instruments.csv")
logger = logging.getLogger(__name__)


class InstrumentManager:

    def __init__(self):
        self._kite = None
        self._instruments = None

    @property
    def kite(self):
        if self._kite is None:
            self._kite = get_kite()
        return self._kite

    def download(self):

        logger.info("Downloading NSE and BSE instruments")

        nse = self.kite.instruments("NSE")

        bse = self.kite.instruments("BSE")

        df = pd.DataFrame(nse + bse)

        CACHE_FILE.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        df.to_csv(
            CACHE_FILE,
            index=False
        )

        logger.info("Downloaded %s instruments", len(df))

        self._instruments = df
        return df

    def load(self):

        if self._instruments is not None:
            return self._instruments

        if CACHE_FILE.exists():
            self._instruments = pd.read_csv(CACHE_FILE)
            return self._instruments

        return self.download()

    def token(self, symbol):

        df = self.load()

        row = df[
            (df["tradingsymbol"] == symbol)
            |
            (df["name"] == symbol)
        ]

        # Prefer NSE when a symbol exists on both exchanges.
        if "exchange" in row.columns:
            nse_row = row[row["exchange"] == "NSE"]
            if not nse_row.empty:
                row = nse_row

        if row.empty:

            raise Exception(
                f"{symbol} not found."
            )

        return int(
            row.iloc[0]["instrument_token"]
        )
