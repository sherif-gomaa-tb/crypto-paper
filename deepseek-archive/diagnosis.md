# DeepSeek sim: diagnosis of the 163 closed trades (7 Dec 2026)

Book: 163 closed, all long, traded 2026-12-06 16:05Z -> 2026-12-07 08:32Z (~16h of wall clock, all in one session).
Source: the live log (fill + exit rows) joined on trade_id, price paths from OKX 1m and 5m candles.

## 1. Reconciliation - exact

| | |
|---|---|
| trades | 163 (48 wins / 115 losses, 29.4%) |
| net | -$332.45 (matches the page to the cent) |
| fees | $136.13 (41% of the loss) |
| gross before fees | -$196.33 (-$1.20/trade, -0.29%) |
| avg win | $4.30 = +1.10R |
| avg loss | -$4.68 = -1.22R |
| payoff | 0.92 on dollars, 0.90 on R |
| sum of R | -87.15 (-0.535R per trade) |
| hit rate needed to break even at these payoffs | 52.5% |

R = the engine's own risk_usd per trade (median $3.77, the entry-to-stop distance).

## 2. R distribution - binary, no middle

| R bucket | trades |
|---|---|
| -1.5 to -1.2 | 107 |
| -1.2 to -1.0 | 8 |
| +1.0 to +1.5 | 48 |
| between -1.0 and +1.0 | 0 |

Every trade ended at a full stop or a full target. There are no small losses and no breakeven trades to
fix, because the mechanic has no other exit: no time exit ever fired (median hold 21 min, 90th pct 119 min).
A stop-out costs 1.22R rather than 1.00R: fees (0.24R) plus slippage beyond the stop.

## 3. Excursions (1-minute candles, measured from the actual fill)

Losers (115): median MFE +0.29R, median MAE 1.26R.
- 64 of 115 (56%) were in profit after costs at some point.
- 44 (38%) reached +0.5R, 26 (23%) reached +0.75R, 19 (17%) reached +1.0R.
- 51 of 163 trades (31%) never got as far as +0.25R.

Winners (48): median MFE +1.78R against median realised +1.09R, so a winner gives back about 0.70R
from its peak. 24 of 48 winners were 0.5R or more against them before they won.

## 4. Splits

By council score third at entry: low 34.5% win / -0.42R, mid 17.6% / -0.81R, high 35.2% / -0.40R. No
monotonic signal; the score does not rank these trades.

By symbol: 71 symbols traded, 16 profitable. Worst XPL (0/5), STRK (2/8), ZETA (4/12), INJ (0/4).
Best are single-trade symbols at +$4.

By direction: all long. The book never shorts.

By market: over the book's own window BTC rose 3.93% and the median coin rose 0.25%, 38 of 71 coins up.
The book lost 0.49% per trade in a rising window.

## 5. The two decisive tests

**Random-entry control, same window, same bracket (0.85% stop / 1.23% target, 0.3% round trip):**
2,840 random long entries, hit rate 35.8%, mean -0.365% per trade.
The live entry's 29.4% is 6.4 points BELOW random, and a driftless walk would give 40.9%.

**Same 163 entries, every bracket variant (5m bars, 24h max hold):**

| stop x S / target x S | hit% | mean per trade | total |
|---|---|---|---|
| 1.0x / 1.45x (current) | 32.5 | -0.536% | -$365 |
| 1.0x / 2.0x | 29.4 | -0.477% | -$325 |
| 1.0x / 3.0x | 22.1 | -0.540% | -$368 |
| 1.5x / 3.0x | 33.7 | -0.423% | -$291 |
| 2.0x / 3.0x | 42.9 | -0.350% | -$243 |
| 3.0x / 4.0x | 51.5 | -0.158% | -$115 |
| 2.0x / 3.0x, 24h | 36.2 | -0.467% | -$321 |
| 3.0x / 6.0x, 24h | 28.8 | -0.829% | -$570 |

The grid runs on 5m bars, so its current-bracket row reads 32.5% rather than the book's 29.4%: it is precise
enough to rank brackets, not to reproduce the book. The 1m replay in section 3 is the accurate one.

No bracket makes these entries profitable. The best (3x/4x) still loses, and it fails the two-half test
(first half -0.94%, second +0.22%).

**Breakeven-stop counterfactual:** moving the stop to entry after +0.5R turns -$332.45 into -$289.63
(+$43, 13% of the loss) and hurts 32 winners. At +0.75R it is -$330.74, at +1.0R -$333.00. The exit is
not where the money is.

## Conclusion

The loss comes from entry selection, not from exit management. The entries produce a 29.4% hit rate where
the bracket needs 52.5% and where random entries in the same window produce 35.8%. The exit cannot rescue
that: losers rarely travel (median peak +0.29R, only 17% reach +1R), so there is nothing for a smarter exit
to protect, and every bracket variant on the same entries stays negative.

The single change the evidence supports is on the bracket, not the rule: friction is 35% of one R at a
0.85% stop, so widening the stop and target to 3x and 4x cuts the loss by two thirds and lifts the hit rate
to 51.5%. It still loses money, and it fails the two-half test. It is damage control, not a fix.

Data: deepseek_trade_diagnosis.csv - all 163 trades with R, MFE, MAE, score, hold and exit reason.
