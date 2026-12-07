# cryptobot v5 - handoff

## DO THIS FIRST (next four hours)
Run the signal study, not another stop sweep. Build a daily-bar, regime-filtered, low-frequency entry (buy things that have fallen, hold for days, stay out when the whole market is below its own average) and measure it on the same honest-stop harness as replay_stops.py: stops filling at the trigger, 0.15% per side fees, execution lag included. Pass bar: positive expectancy on the 90-day window AND on the longest window available, with trade count and worst drawdown stated. If nothing clears, say so plainly - the book parks. Deadline 13 December. Do not touch live sizing or the 12-15% band; the book runs at 15-20 USD per position as a control until a mechanic clears.

Written 2026-12-06 01:16 UTC by the task agent, updated 01:26 UTC.

Read this before touching anything. It records what the running container actually loads, not what was intended.

## Live deployment
- Railway project 18e0f73a-a66a-48f2-b8b0-733e91853bc2, service 59b7e44e-d381-401e-9980-c6bc3d36c46c, env production, volume at /data.
- Current deployment id: a4d2c5c3-a0a5-4b6e-9854-7218a28b633a (lookback stop + level fills + live-control sizing).
- App URL: https://cryptobot-production-ccc40b25.up.railway.app . /api/status needs the dashboard session; a plain unauthenticated fetch returns 401. Use the signed-in cloud browser and fetch('/api/status') from the app origin.
- Deploy recipe: create a token at railway.com/account/tokens, then `export HOME=/tmp/rwhome RAILWAY_API_TOKEN=... ; npx @railway/cli up --detach -p <project> -s <service> -e production` from this directory, then delete the token. The app binds inner port 8081; railway_start.py owns $PORT.

## Parameters in force (read back from /api/status at 01:15 UTC)
- mode paper, 100 symbols, budget_usdt 10000 (per-symbol slice 100)
- trade_fraction 0.0015, max_trade_fraction 0.002 (15-20 USD per entry: the executive manager's live-control size, in force from 2026-12-06 01:20 UTC. The 12-15% band is NOT in force and does not go on this book until the signal shows positive expectancy after costs.)
- max_open_positions 6, max_deployment_pct 0.85
- take_profit_pct 5.0, stop_loss_pct 3.0
- stop_equity 8500.74, profit_target_equity 12001.05, profit_start_equity 10000.87, profit_deadline 2026-12-31
- step_entries 0, step_size_usd 0 (the 2 x 500 stepping is retired with the 12-15% band)
- halt_test false (set true only when proving the latch with a forced stop)

## How a cycle runs
1. check_halt() at the top.
2. Pass one, guard(): price every pair, reconcile, protect, then the stop check on every open position. This pass takes about 2 seconds for all 100 pairs.
3. Pass two, scan(): candles, experts, entry decisions. This pass takes about 150 seconds; with the 60-second sleep a full cycle is about 3.5 minutes.
4. check_halt() again, snapshot(), heartbeat.

## Stop behaviour (enforced in code, not watched)
- Stop and target are TRIGGERS only. When the sampled check price is at or through entry*(1-3%) or entry*(1+5%), or a 1-minute low since the last check traded through entry*(1-0.03), the exit fills at that cycle's sampled check price. Changed 2026-12-06 22:50 UTC: the 01:20 UTC level-fill rule is retired.
- Every sell record carries fill: "check_price" (new) or fill: "level" (closed before 2026-12-06 22:50 UTC). Do not mix the two series.
- Each open position stores stop_check_at. The stop check reads every 1-minute bar since that timestamp (3-4 bars typically, capped at 10). A new position starts its window at its own fill.
- check_halt trips when portfolio equity <= stop_equity: it pauses every bot, writes the halt record and an append-only entry in the "pauses" list of /data/app/equity_paper.json, alerts, and sets paused_at plus a notice in /api/status. Nothing is force-closed.
- The latch survives restart. Only an explicit POST /api/resume clears it, and that appends a resume record to the same pauses list. Trip records carry test: true when halt_test was on.

## Alerts and phone notifications (2026-12-06 23:20 UTC)
Phone alerts are off until TELEGRAM_TOKEN and TELEGRAM_CHAT exist in the environment; both are read in load_config, and config.json on the volume holds neither. When they are set, one message per alert type per UTC day is sent, deduplicated in notices_paper.json on the volume: halted (auto-stop on equity stop), capital (markets stopped for insufficient capital, aggregated with a count and the first five symbols), exit_failure (a position that could not be closed, or a market failing repeatedly), plus one heartbeat line after 06:00 UTC. Per-market sends were removed: 79 markets tripped the same capital message in one pass, which is the flood this replaces. notify.once sends only after Telegram accepts the message, so a failed send is retried on the next cycle instead of being counted as sent.

## BREAK IN THE SERIES - 2026-12-06 22:50 UTC (second break, current rule)
Exits fill at the sampled check price again, with the stop and target as triggers only. Reason: level fills recorded a constant -3.1455% or +4.8426% on every close, so the realised return carried no information about the exit and the learning loop was reading a manufactured number. Closes before 22:50 UTC carry fill "level" and are a different rule again; the three segments (before 01:20, 01:20-22:50, after 22:50) are not comparable. The replay harness (engine.backtest) still fills stops at the trigger level - that is a deliberate research assumption, not the live rule.

## BREAK IN THE SERIES - 2026-12-06 01:20 UTC (retired rule)
Every trade closed before deployment a4d2c5c3 (01:20 UTC) filled its exit at the sampled scan price, not at the stop or target level. STRK closed at +9.57% against a 5% target for exactly that reason. From that deployment on, stops fill at entry x 0.97 and targets at entry x 1.05. Trades closed before and after this line are NOT comparable: the earlier realised history is flattered, so a curve that looks like it degraded after this point is showing a rule change, not a strategy change. Do not compare the two.

## Replay harness
- replay_stops.py in this directory (also /tmp/cb/replay_stops.py). Data: /tmp/cb/parts12/*.json, 100 coins, 1-hour Binance bars, 8,784 each.
- Cost basis, verified by round-trip test on 2026-12-06: 0.10% fee + 0.05% modelled slippage per side = 0.15% per side, 0.30% per round trip. A buy and an immediate sell at the same price returned 99.700350 of 100.00, so the harness charges both legs. Any study must beat 0.30% per round trip, not 0.15%.
- Basis: last 2,160 bars per coin (90 days), threshold 0.25, TP 5%, fees 0.15% per side, stop fills at the trigger when the bar low trades through it (engine.backtest), sizing at engine defaults 0.2/0.5 of a 100 USDT share.
- Live note 2026-12-06 01:17: STRK took profit and exited at +9.57% because the take profit filled at the sampled price, which is why the level-fill rule above was added.
- Result 2026-12-06: 3% stop 1,428 trades, equity 9,665.08, -1.377%, expectancy -0.0945/trade; 5% 1,357 trades, 9,605.75, -1.982%, -0.1431; 7% 1,318 trades, 9,540.87, -2.644%, -0.1966. Wider stops are worse and all three lose: the entry signal is what costs money, not the stop distance.

## Live expectancy metric (what the executive manager reads)
- Every sell record now carries notional (cost basis of the part sold) and pnl_pct (realised pnl as a percentage of that basis), written inside engine.apply_sell. Deployed 2026-12-06 03:06 UTC, deployment fee2155a.
- Live expectancy = mean of pnl_pct over closes AFTER 2026-12-06 01:20 UTC only. Closes before that filled at sampled prices and are a different rule; mixing them produces a meaningless number.
- Report it at 25 and at 50 closes, always with the sample size, next to the replay figure of -0.0945% per closed trade over 1,428 trades.
- Baseline at 03:05 UTC: 7 closes, 6 usable (HBAR predates recorded buy sizes), mean -0.1569%; the comparable post-01:20 series was 2 closes at +0.849%. Both are noise at those sizes.

## Open questions
1. The entry signal has negative expectancy at every stop distance tested. Finding an entry with positive expectancy under the same enforced-stop harness is the next piece of work.
2. Sizing is ruled: live control at 15-20 USD per position until the signal has positive expectancy after costs. Do not widen it unilaterally. The research brief (mechanic with positive expectancy after 0.15% per side, execution lag included, stops at the trigger, both halves positive on 90 days and on the longest window, trade count and worst drawdown stated with every result) runs to 13 December; if nothing clears, the book parks.
3. No new entry had filled at 01:15 UTC (entries_done 0). Under the live-control size an entry is 15-20 USD, subject to the 5 USDT minimum notional floor.
4. budget_usdt still 10000 while start equity is 10000.87. Do NOT re-slice it while positions are open: apply_allocation rewrites each bot's cash to pool/len and would double-count open positions' cost.
5. This task agent expires 10:34 EET 2026-12-06. Wakes alive: hourly health check, 180-minute equity watch, one-shot 06:00 EET review.

