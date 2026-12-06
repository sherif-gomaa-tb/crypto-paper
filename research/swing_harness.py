"""Strategy 5: DEEP-DIP SWING, PAPER ONLY. No keys, no orders. Separate account from engine.py.
Funded 2026-12-06 with 5,000 taken proportionally from the breakout and gated breakout books.
State in data/swing_state.json, summary in data/swing_summary.json.

This book runs on a DAILY clock, not the hourly clock the other books use, because the rule it implements was
measured on daily closes: signal at a daily close, fill at the NEXT daily close. One step per UTC day.

Rules (all must be true at a daily close):
  1. The coin fell 15% or more from its close three days earlier.
  2. The equal-weight universe is above its own 50-day average (its close today is above the mean of its last 50
     closes). If it is not, no entries that day at all.
Position: 10% of book equity per name, equal weight, at most 6 names, so at most 60% deployed. No leverage.
Exit (checked at every daily close, stop wins if both hit on the same day):
  stop -6% from entry | target +10% | hold 20 days then sell at that close.
Costs: 0.1% fee + 0.1% slippage per fill.
Capital events are recorded in the state so the transfer in and any later transfer out is visible and reversible.
"""
import json, os, time, urllib.parse, urllib.request

FEE, SLIP = 0.001, 0.001
START_CASH = 5000.0
ALLOC = 0.10
MAX_POS = 6
DEPLOY_CAP = 0.60
DROP = 0.15
LOOKBACK_D = 3
REGIME_MA = 50
STOP, TARGET = 0.06, 0.10
HOLD_DAYS = 20
LAG = 1                  # 1 = signal at a close, fill at the NEXT close (the honest setting). 0 = fill at the signal close.
REGIME_UNIVERSE = True   # True = equal-weight universe above its own 50-day average. False = each coin above its own.
REGIME_BOTH = False      # True = require BOTH the universe regime and the coin above its own 50-day average.
DAY = 86400000
STATE = "data/swing_state.json"
SUMMARY = "data/swing_summary.json"
CACHE_DIR = "/tmp/swingcache"
COINS_FILE = "data/universe.json"


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def universe():
    """Same universe as the other books, so the equal-weight regime is the same universe they trade."""
    try:
        with open(COINS_FILE) as f:
            u = json.load(f)
            if isinstance(u, dict):
                for k in ("coins", "universe", "list"):
                    if isinstance(u.get(k), list):
                        return u[k]
            if isinstance(u, list):
                return u
    except Exception:
        pass
    return ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XRP-USDT", "DOGE-USDT"]


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "crypto-paper-swing"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def daily_bars(coin, day_key, limit=100):
    """Closed daily candles for one coin, cached once per UTC day. Returns [{t,o,h,l,c,v}] oldest first."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, "%s_%s.json" % (coin, day_key))
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except Exception:
            pass
    url = "https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode(
        {"instId": coin, "bar": "1Dutc", "limit": limit})
    try:
        j = _get(url)
        rows = [r for r in j.get("data", []) if r[8] == "1"]      # confirmed (closed) candles only
        rows.sort(key=lambda r: int(r[0]))
        bars = [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5])) for r in rows]
    except Exception as ex:
        print("skip", coin, ex)
        return []
    with open(path, "w") as f:
        json.dump(bars, f)
    return bars


def load_series(coins, day_key):
    return {c: b for c in coins for b in [daily_bars(c, day_key)] if b}


def regime_ok(series, i):
    """Equal-weight universe above its own 50-day average: mean over coins of (close / own 50-day mean close) > 1."""
    vals = []
    for c, bars in series.items():
        if i < REGIME_MA - 1:
            continue
        win = bars[i - REGIME_MA + 1:i + 1]
        if len(win) < REGIME_MA:
            continue
        m = sum(b["c"] for b in win) / REGIME_MA
        if m:
            vals.append(bars[i]["c"] / m)
    return bool(vals) and (sum(vals) / len(vals)) > 1.0


def equity(st, px):
    return st["cash"] + sum(p["qty"] * px.get(c, p["entry"]) for c, p in st["pos"].items())


def apply_capital(st, amount, from_books, note):
    st["cash"] += amount
    st.setdefault("capital_events", []).append(dict(
        time=iso(int(time.time() * 1000)), amount=round(amount, 2), from_books=from_books,
        cash_after=round(st["cash"], 2), note=note))
    return st


def step(st, series, day_ts):
    """One daily step: exits first at this day's close, then entries that fill at this same close
    (the signal was the PREVIOUS close, carried in st['pending'])."""
    px = {c: bars[-1]["c"] for c, bars in series.items() if bars and bars[-1]["t"] == day_ts}
    # exits
    for c in list(st["pos"]):
        p = st["pos"][c]
        if c not in px:
            continue
        p["days"] = p.get("days", 0) + 1
        r = px[c] / p["entry"] - 1
        why = "stop" if r <= -STOP else ("target" if r >= TARGET else ("time" if p["days"] >= HOLD_DAYS else None))
        if why:
            gross = p["qty"] * px[c] * (1 - SLIP)
            st["cash"] += gross * (1 - FEE)
            st["log"].append(dict(time=iso(day_ts), coin=c, side="SELL", price=round(px[c] * (1 - SLIP), 6),
                                  qty=p["qty"], fee=round(gross * FEE, 6), why=why, days=p["days"],
                                  pnl=round(gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE), 6)))
            del st["pos"][c]
    if LAG == 0:
        # research mode: raise and fill at the same close (NOT honest; only for measuring the lag's cost)
        idx0 = {c: len(bars) - 1 for c, bars in series.items() if bars and bars[-1]["t"] == day_ts}
        if idx0:
            i0 = max(idx0.values())
            ok0 = regime_ok(series, i0) if REGIME_UNIVERSE else True
            for c, i in idx0.items():
                bars = series[c]
                if i < max(LOOKBACK_D, REGIME_MA) or c in st["pos"]:
                    continue
                if (not REGIME_UNIVERSE) or REGIME_BOTH:
                    win = [b["c"] for b in bars[i - REGIME_MA + 1:i + 1]]
                    ok0 = bars[i]["c"] > sum(win) / len(win)
                if ok0 and bars[i]["c"] / bars[i - LOOKBACK_D]["c"] - 1 <= -DROP:
                    st.setdefault("pending", {})[c] = day_ts
    # entries: signals raised at the previous close, filled at this close
    for c in list(st.get("pending", {})):
        if c in st["pos"] or c not in px:
            continue
        if day_ts - st["pending"][c] < LAG * DAY:      # not yet time to fill under this lag
            continue
        eq = equity(st, px)
        notional = eq * ALLOC
        held = sum(p["qty"] * px.get(k, p["entry"]) for k, p in st["pos"].items())
        if len(st["pos"]) >= MAX_POS or held + notional > eq * DEPLOY_CAP + 1e-9:
            continue
        fill = px[c] * (1 + SLIP)
        qty = notional / fill
        st["cash"] -= notional * (1 + FEE)
        st["pos"][c] = dict(qty=qty, entry=fill, t=day_ts, days=0)
        st["log"].append(dict(time=iso(day_ts), coin=c, side="BUY", price=round(fill, 6), qty=qty,
                              fee=round(notional * FEE, 6), why="deep_dip"))
        del st["pending"][c]
    st["pending"] = {c: d for c, d in st.get("pending", {}).items() if day_ts - d < LAG * DAY}
    # signals for the NEXT close, raised from this close
    if len(st["pos"]) < MAX_POS:
        idx = {c: len(bars) - 1 for c, bars in series.items() if bars and bars[-1]["t"] == day_ts}
        reg = regime_ok(series, max(idx.values()) if idx else 0) if REGIME_UNIVERSE else None
        if REGIME_UNIVERSE and not reg:
            pass
        else:
            for c, i in idx.items():
                bars = series[c]
                if i < max(LOOKBACK_D, REGIME_MA) or c in st["pos"]:
                    continue
                drop = bars[i]["c"] / bars[i - LOOKBACK_D]["c"] - 1
                if (not REGIME_UNIVERSE) or REGIME_BOTH:
                    win = [b["c"] for b in bars[i - REGIME_MA + 1:i + 1]]
                    if not bars[i]["c"] > sum(win) / len(win):
                        continue
                if drop <= -DROP:
                    st["pending"].setdefault(c, day_ts)
    st["last"] = px
    return equity(st, px)


def run(series=None, write=True, coins=None):
    coins = coins or universe()
    day_key = time.strftime("%Y%m%d", time.gmtime())
    series = series or load_series(coins, day_key)
    if not series:
        print("no data")
        return None
    days = sorted({b["t"] for bars in series.values() for b in bars})
    st = None
    if write and os.path.exists(STATE):
        with open(STATE) as f:
            st = json.load(f)
    if st is None:
        st = dict(cash=START_CASH, pos={}, pending={}, last={}, log=[], curve=[], started=iso(days[0]),
                  start_cash=START_CASH, capital_events=[], done_t=None)
    todo = [d for d in days if st.get("done_t") is None or d > st["done_t"]]
    for d in todo:
        sub = {c: [b for b in bars if b["t"] <= d] for c, bars in series.items()}
        sub = {c: b for c, b in sub.items() if b}
        if not sub:
            continue
        eq = step(st, sub, d)
        st["curve"].append(dict(time=iso(d), equity=round(eq, 4)))
        st["done_t"] = d
    if write:
        st["curve"] = st["curve"][-2000:]
        os.makedirs("data", exist_ok=True)
        with open(STATE, "w") as f:
            json.dump(st, f)
        eq = equity(st, st["last"]) if st["last"] else START_CASH
        closes = [x for x in st["log"] if x["side"] == "SELL"]
        pnls = [x["pnl"] for x in closes]
        with open(SUMMARY, "w") as f:
            json.dump(dict(updated=iso(int(time.time() * 1000)), mode="PAPER ONLY", strategy="deep_dip_swing",
                           started=st["started"], equity=round(eq, 4), start_cash=START_CASH,
                           pnl_pct=round((eq / START_CASH - 1) * 100, 2),
                           deployed_pct=round(sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items()) / eq * 100, 1) if eq else 0.0,
                           capital_events=st.get("capital_events", []), open_positions=st["pos"],
                           closed=len(closes), realized=round(sum(pnls), 4),
                           expectancy_pct=round(sum(pnls) / len(pnls) / (START_CASH * ALLOC) * 100, 4) if pnls else None,
                           trades=st["log"][-100:], curve=st["curve"][-500:], days_processed=len(todo)), f)
    return st


if __name__ == "__main__":
    run()
