# Trading Assistant V2.2

A Zerodha Kite-powered scanner for Indian equities. V2.2 downloads each stock's
5-minute candles once, calculates its indicators and trading metrics, ranks the
result, and writes explainable reports under `output/`.

## Pipeline

```text
Zerodha data -> indicators -> strength -> relative strength -> rank -> trend
             -> setup -> status -> action -> reason -> opportunity -> grade
             -> confidence -> reports
```

Relative strength is the stock's current-session percentage change minus the
NIFTY current-session percentage change. VWAP resets for each trading session.

## Setup

1. Use Python 3.9 or newer.
2. Create and activate a virtual environment.
3. Install dependencies with `pip install -r requirements.txt`.
4. In the Kite developer console, set the app redirect URL to
   `http://127.0.0.1:8765/callback`.
5. Copy `.env.example` to `.env` and add your Kite API key and API secret.
   Leave `KITE_ACCESS_TOKEN` empty.
6. Run `python start.py` from this project directory.

Do not commit or share `.env`. When the saved Kite token is missing or expired,
the app opens the Zerodha login page. After login, the localhost callback
captures the request token, exchanges it for an access token, saves it to
`.env`, and continues the scanner automatically.

## Reports

Every run creates these live reports:

- `output/live/dashboard.txt`
- `output/live/scanner.txt`
- `output/live/scanner.csv`
- `output/live/watchlist.txt`
- `output/live/market_summary.txt`
- `output/live/sector_summary.txt`
- `output/live/breakout_candidates.txt`
- `output/live/breakdown_candidates.txt`

The same reports are timestamped under `output/history/`. Runtime errors go to
`output/logs/app.log`; the terminal deliberately remains minimal.

## Offline verification

Run `python -m unittest discover -s tests -v`. The tests use synthetic candle
data and do not contact Zerodha.
