# Claude V5 (cryptobot) - handover package

Collected 2026-12-06 13:00 UTC / 15:00 Cairo, read-only, from the live Railway container.

## 1. What this ZIP is

- Source: the running container of deployment `e1dd972b-9a71-44f4-bbab-d273f8f5dc7c`, path `/app`, tarred over Railway SSH at 12:55 UTC on 2026-12-06. This is the code that is serving right now, not a source snapshot.
- There is no git repository behind it and no commit hash. Railway records the deploy as `reason=deploy` with an empty `commitHash`: the code was pushed with the Railway CLI from a working directory (CLI session `60c0805a-9db1-4618-b0f2-292a7b76b53f`). This ZIP is therefore the only copy of the running source.
- Checked against the copy the process actually imports: every `.py` file and `index.html` in `/app` is byte-identical (md5) to `/data/app`, the directory the app runs from. `railway_start.py` exists only in `/app`; it is the launcher that copies the code to the volume and starts the app.

## 2. Deployment

- Current: `e1dd972b-9a71-44f4-bbab-d273f8f5dc7c`, created 2026-12-06T11:26:50Z, status SUCCESS, instance `a4c455d5-af11-41ed-a687-bac917544851`, RUNNING.
  File times inside the image: `index.html` 11:26Z (the dashboard restyle), `app.py` 10:36Z, everything else 10:32Z.
- Recent deploys (Railway API, newest first): `e1dd972b` 11:26:50Z SUCCESS; `b9afcd66` 10:40:59Z removed; `c1cf348b` 10:39:54Z removed; `7079e738` 10:37:38Z removed; `eac4bc97` 03:07:34Z removed (the known-good rollback target).
- Run config: `Procfile` -> `web: python railway_start.py`; `railway.json` -> same start command, `restartPolicyType: ALWAYS`. Python 3.12, builder RAILPACK, region `iad`, 1 replica, no healthcheck path.
- Volume `cryptobot-volume` (`b07232f7-75f9-449d-8790-603c9dfe1af9`) mounted at `/data`; the app's state and `config.json` live there, not in this ZIP.

## 3. Endpoints

Base: `https://cryptobot-production-ccc40b25.up.railway.app`

- `GET /` -> the dashboard (`index.html`).
- `GET /api/status` -> portfolio status. Requires the session token, sent as an `X-Token` header or a `cb_session` cookie; otherwise 401.
- `POST /api/login` with `{"password": "..."}` -> `{"token": "..."}` plus the `cb_session` cookie. Rate-limited: 15 minute lockout after too many attempts.
- `POST /api/pause`, `POST /api/resume`, `POST /api/sell` -> any `POST /api/<name>` is dispatched to `Portfolio.command`; `pause`, `resume` and `sell` are the three implemented, anything else returns 400 with "unknown command".
- Every other path returns 404. There is no `/health` endpoint.
- Inside the container the app binds `127.0.0.1:8081`; `railway_start.py` listens on `0.0.0.0:$PORT` and proxies to it.

## 4. Variables

`railway-variables.txt`: all 18 names, with the two secrets (`DASH_PASSWORD`, `STATE_BACKUP_TOKEN`) redacted and their lengths stated. Non-secret values (volume path, project and service ids, public domain, state backup repo) are shown as they are.

## 5. Logs

`logs-last100.txt`: the last 100 runtime lines (consecutive duplicates collapsed), window 11:47:00Z to 12:55:11Z on 2026-12-06, 2000 lines fetched, 1979 info and 21 error.
The only error in the window is one `BrokenPipeError` at 12:00:09Z writing an `/api/status` response to a client that had already disconnected.
The dominant line is a repeated warning that most per-symbol bots cannot open a trade: minimum notional 5.67 USDT against 0.20 USDT allowed. It repeats every cycle.

## 6. What was deliberately left out

- Everything on the `/data` volume: `config.json` (holds the password hash and, if set, a Telegram token), `session_secret`, `equity_paper.json`, `alloc_paper.json`, `heartbeat.json`, and the 100 `state_paper_*.json` files. They are state, not code.
- State is also pushed to the private repo `sherif-gomaa-tb/cryptobot-state` (`state/latest.json`) by `backup.py`, using `STATE_BACKUP_TOKEN`.
- No token, key, password or password hash appears anywhere in this ZIP. Checked by pattern scan and by reading every file.

## 7. Notes for whoever picks this up

- `HANDOFF.md` in the tree is the operational note written 2026-12-06 01:16 UTC. Its "current deployment id" (`a4d2c5c3...`) is out of date; the live deployment is `e1dd972b`.
- Nothing was changed on the service while collecting this: no restart, no redeploy, no variable or config edit.
