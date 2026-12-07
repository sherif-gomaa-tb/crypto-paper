# Blow-off short watch

A recorder, not a trader. No orders, no capital, no connection to any live engine or its log.

It scans the 100 OKX 1H symbols used by the DeepSeek simulation engine every hour and records every
blow-off setup it finds, the hypothetical short that setup implies, and how that short would have ended.
The point is one column: how the trade did after the market's own move is removed.

## Setup (fixed in advance, taken from the 7 Dec 2026 study, not tuned)

Over the last 24 hours the close is up **12% or more**, volume is **4x or more** its 20-bar average, and
the bar closes in the **lower 40%** of its own range.

## The hypothetical short

- Entry: next bar's open, minus 0.05% slippage.
- Stop: signal close + 2 ATR(14). Target: signal close - 3 ATR(14). Stop is checked before target, fills are gap-aware.
- Max hold: 24 hours, then exit at the close.
- Costs: 0.05% slippage each side and 0.1% fee each side, $425 notional, matching the engine.
- Also recorded: the equal-weight basket's return over the same holding period, so
  `excess = trade net + basket return` answers "did the signal beat just shorting the market?".

## Files

- `blowoff_watch.py` - the scanner. Stdlib only. Safe to re-run: rows are keyed and deduped.
- `data/blowoff.jsonl` - append-only log. Three row kinds:
  - `setup` - one per detected blow-off (id = symbol@signal-bar timestamp), with entry, stop, target, ATR.
  - `resolve` - the outcome: exit, reason (stop / tgt / time), hold, net, market move, excess, P&L in dollars.
  - `run` - one per execution: symbols fetched, errors, new setups, resolved count. A missing `run` row for
    more than a couple of hours means the watch itself has stopped.

## Reading it

`n` is the number of resolved setups. The study this comes from found 26 setups in 71 days, so the watch needs
roughly three months of forward data before it has 30 outcomes worth reading.

## Validation

Run against the study's own candles (`--backfill all1h.json`), the scanner finds the same setups with the same
per-trade results as the study's S3 candidate: 26 setups, 13 of 25 resolved wins, +0.28% mean net per trade.

## Schedule

`.github/workflows/blowoff-watch.yml`, cron `7 * * * *`, plus manual dispatch.
