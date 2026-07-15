# Trading Assistant Strategy Engine

This module runs independently from the scanner, option engine, premium optimizer,
and intelligence reports.

## Before the session

Edit `strategy_config.py` and verify:

- `trade_date`
- `expiry_date`
- CE and PE `tradingsymbol`
- premium support zones
- premium resistance zones
- EMA8 strategy `fixed_sl_points`, target R multiples and hold-candle setting

The initial NIFTY option-zone strategy is displayed as **Buyers and Sellers**.
Both CE and PE are option-buying strategies.

**NIFTY Option 8 EMA Trend Scalper** is option-premium only. It does **not**
calculate EMA8 on the NIFTY index. OI only selects whether CE or PE should be
watched. The configured option's completed 15-minute premium candles are then
used for EMA8, entry, SL, T1 and T2. Persistent bullish OI enables CE;
persistent bearish OI enables PE; SIDEWAYS OI disables the strategy. A green
premium candle must close above EMA8 and, by default, the next completed candle
must hold EMA8. The premium entry uses a fixed 15-point SL, T1 at 2R and T2 at
3R. The signal's original candle time and trade levels remain locked on later
runs.

The registry also contains **Bank Nifty 3C's**:

- It reads completed 5-minute BANKNIFTY index candles.
- Opposite-colour candles are ignored while counting same-colour candles.
- CE: the first four bullish closes do not exceed the prior bullish close; the
  fifth bullish close exceeds the fourth. Entry is the fifth high and SL is its low.
- PE: the mirrored red-candle rule applies. Entry is the fifth low and SL is its high.
- The selected trade contract is the nearest-expiry ATM BANKNIFTY CE or PE.
- Entry, SL and targets are explicitly reported as BANKNIFTY index levels.
- Because this is an index-trigger strategy, reports mark it as
  `INDEX TRIGGER; OPTION PREMIUM EXECUTION`. Paper/live option execution should
  use the selected option's current premium with premium SL/targets, not the
  BANKNIFTY index levels as option prices.

**Bank Nifty 30 Mins Breakout** uses the 09:15, 09:45 and 10:15 thirty-minute
candles. Candles two and three must remain inside the first candle's high/low.
After 10:45, a break of the third candle high selects ATM CE; a break of its low
selects ATM PE. The opposite third-candle level is the SL. BANKNIFTY OI momentum
caps the plan at 1R or permits a 2R target, with the reason written in the report.

**Lowest Volume Intraday Pullback** is disabled by default. It is stock-price
research only until it is upgraded to select and manage an option-premium entry.

## Run

Run at 09:15 and then every 15 minutes:

```bash
python -m strategy_engine.engine
# or
python strategy_engine/engine.py
```

The first snapshot locks the expiry and 09:15 ATM ±10-strike OI basket. At least
three snapshots are required before a directional OI regime is confirmed.

## Reports

All user-facing reports are isolated under `output/live/strategies/`:

- `strategy_summary.txt`
- `strategy_signals.txt`
- `strategy_signals.csv`
- `strategy_watchlist.txt`
- `strategy_failures.txt`
- `strategy_history.csv` (append-only run history)

`PRE-BREAKOUT WATCH` levels are provisional. Entry, stop loss, and targets become
locked only after a completed breakout and successful retest.

Private runtime snapshots are stored under `strategy_engine/state/` and are not
mixed into `output/live/`.
