# Option Engine V2

Option Engine V2 is an independent second layer. It reads
`output/live/scanner.csv`, requests live NFO option data only for scanner BUY or
SELL stocks, ranks nearest-expiry ATM/ITM/OTM contracts, and writes option
reports. It never places orders and does not rescan stocks.

## Run

From the project root with the existing virtual environment active:

```bash
python option_engine/run.py
```

The existing scanner must run first so `scanner.csv` contains current signals.
A valid Zerodha session is required. Expired sessions use the project's existing
browser login flow.

## Outputs

- `output/live/options/overview.txt`
- `output/live/options/equity/dashboard.txt`
- `output/live/options/equity/signals.csv`
- `output/live/options/equity/signals.txt`
- `output/live/options/equity/watchlist.txt`
- `output/live/options/index/` for rule-based V1.2 index reports
- timestamped copies under `output/history/options/`

## Data and limitations

Kite full quotes supply LTP, bid/ask depth, OHLC, volume, and OI. V2 requests
daily historical candles with OI to derive previous OI and five-session average
volume. PCR is explicitly limited to the sampled ATM±1 strikes.

## OI and breakout confluence

V2 does not assume that high OI automatically means writing. It confirms put
writing only when put OI rises while put premium falls, and confirms call
writing only when call OI rises while call premium falls.

- Put/Call OI ratio `>= 2.0`: strong bullish-ratio candidate.
- Ratio `1.5–2.0`: bullish lean; wait for breakout.
- Ratio `0.67–1.5`: neutral/sideways structure.
- Ratio `0.50–0.67`: bearish lean; wait for breakdown.
- Ratio `<= 0.50`: strong bearish-ratio candidate.

An active trade additionally requires premium resistance breakout, underlying
spot/setup confirmation, aligned premium OI behavior, and a score of at least
70. Premium support/resistance comes from the latest session's prior twenty
5-minute option candles. This prevents OI ratio alone from forcing a trade.

Kite quotes do not contain Greeks. `GreeksProvider` and `NullGreeksProvider` are
separate interfaces so a future IV/Greeks implementation can be plugged in
without changing the engine. Empty Greek fields are intentional.

Entry uses the best ask (falling back to LTP). Premium risk is constrained to
15–25%, Target 1 is 1.5R, and Target 2 is 2.5R. These are rule-based plans, not
guarantees or position-sizing advice.
