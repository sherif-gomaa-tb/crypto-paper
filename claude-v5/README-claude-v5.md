# Claude v5 (cryptobot) — live snapshot

This folder is a snapshot of the live Claude v5 cryptobot source from Railway
deployment `e1dd972b-9a71-44f4-bbab-d273f8f5dc7c`, taken 2026-12-06 12:55 UTC.

It is the only copy of that source. The tree was copied out of the running
Railway container, so there is no earlier git history for it.

Nothing here runs as part of the paper-trading workflow in the repository root.
`data/` and the publishing workflow are untouched.

## What is here

- `app.py` — dashboard and trading API (the bulk of the app)
- `engine.py`, `agents.py`, `validation.py`, `validate.py` — decision engine, agents, validation gates
- `binance.py`, `bybit.py`, `check_exchange.py` — exchange clients
- `railway_start.py`, `railway.json`, `Procfile`, `deploy.json` — Railway/runtime wiring and deployment parameters
- `backup.py`, `watchdog.py`, `notify.py`, `backtest.py`, `replay_stops.py` — backup, watchdog, alerts, backtests
- `index.html` — dashboard front end
- `tests/test_bot.py` — test suite
- `HANDOFF.md`, `دليل_التشغيل.md` — handoff notes and run guide (Arabic)
- `HANDOVER/` — manifest with per-file sha256, last 100 log lines, Railway variable names (values redacted)

## Secrets

No credentials are stored here. The app reads them from environment variables on
the Railway service and from `config.json` on the attached volume (`DATA_DIR`).
`HANDOVER/railway-variables.txt` lists variable names only.

## Runtime

Python (see `.python-version`). `railway_start.py` reads `PORT` (default 8080)
and proxies to the app on 127.0.0.1:8081.
