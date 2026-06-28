"""
==================================================
Trading Assistant V2.2
Kite Client
==================================================
"""

from kiteconnect import KiteConnect

import config


_kite = None


def get_kite():
    global _kite

    if _kite is None:
        if not config.API_KEY:
            raise RuntimeError("KITE_API_KEY missing in .env")

        _kite = KiteConnect(api_key=config.API_KEY)

        if config.ACCESS_TOKEN:
            _kite.set_access_token(config.ACCESS_TOKEN)

    return _kite


def set_access_token(access_token):
    global _kite

    if _kite is None:
        _kite = KiteConnect(api_key=config.API_KEY)

    _kite.set_access_token(access_token)