# DeepSeek simulation - closed 7 December 2026

The fifth unified system ran as a paper-trading simulation from 6 December 2026 16:05Z to 7 December 2026 08:32Z.
Entries were frozen at the owner's instruction, the book was diagnosed, and the owner approved closing it.

Final state: 163 closed trades, 48 wins / 115 losses (29.4%), net -$332.45, fees $136.13, equity $9,667.55,
0 open positions, nothing halted. No real money was ever involved: mode simulation, venue simulation.

Why it closed: the diagnosis found the loss came from entry selection, not exit management. At a 0.85% stop
with 0.3% round-trip friction the book needs a 52.5% hit rate to break even; the entries delivered 29.4%,
which is 6.4 points worse than random entries with the same bracket over the same window. No bracket variant
on the same 163 entries turned positive.

## Files

- `summary.json` - the engine's final /api/summary snapshot, taken at close.
- `health.json` - the engine's final /health, including the five gates.
- `trades.csv` - all 163 closed trades: entry/exit, stop, target, R multiple, MFE and MAE from 1-minute
  candles, council score at entry, hold time, exit reason.
- `diagnosis.md` - the full diagnosis: reconciliation, R distribution, excursions, splits, the random-entry
  control, the bracket grid, and the conclusion.
- `log.jsonl` - the engine's own log at close (fills, exits, gate rows, freezes, decisions, snapshots),
  newest first per kind, capped by the engine at 500 rows per kind.

The engine's code and its Railway deployment are separate from this archive. The service was stopped, the
entries stay frozen permanently, and the 14-day test was never started. Reopening this book would need a new
entry idea tested on paper elsewhere, not a tweak to this one.

Its place in the five systems was taken by the blow-off recorder (`blowoff_watch.py` in this repo, log at
`data/blowoff.jsonl`), which records setups and hypothetical outcomes with no capital at risk.
