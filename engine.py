"""Paper trading engine. PAPER ONLY: no keys, no orders, public prices only.
Reads closed 1h candles from OKX (public), simulates long-only spot trades,
keeps state in data/*.json. Safe to run any number of times (idempotent)."""
import json, os, sys, time, urllib.request, urllib.parse, datetime as dt

COINS = ["DOGE-USDT", "PEPE-USDT", "BONK-USDT"]
START_CASH = 15.0          # same as CAPITAL in his .env.example
FEE = 0.001                # 0.1% per side (spot taker)
SLIP = 0.001               # 0.1% worse fill on every market fill
ALLOC = 0.33               # share of equity per position
LOOKBACK = 24              # breakout window, hours
VOL_MULT = 1.5
HARD_STOP = 0.03
TRAIL = 0.04
MAX_HOURS = 48
MAX_DRAWDOWN = 0.20        # engine halts itself at -20% from peak
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paper-engine"}), timeout=20) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2)
    raise err

def candles(inst, limit=100):
    j = get("https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode({"instId": inst, "bar": "1H", "limit": limit}))
    rows = [r for r in j["data"] if r[8] == "1"]  # confirmed (closed) only
    rows.sort(key=lambda r: int(r[0]))
    return [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5])) for r in rows]

def load(name, default):
    p = os.path.join(D, name)
    return json.load(open(p)) if os.path.exists(p) else default

def save(name, obj):
    os.makedirs(D, exist_ok=True)
    json.dump(obj, open(os.path.join(D, name), "w"), indent=1)

def iso(ms): return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")

def equity(st, px):
    return st["cash"] + sum(p["qty"] * px[c] for c, p in st["pos"].items())

def step(st, series, t):
    """Process the bar that closed at index time t for every coin. Decisions use bars <= t,
    entries fill at the NEXT bar open (handled when that bar is processed via pending)."""
    px = {}
    for c, bars in series.items():
        b = next((x for x in bars if x["t"] == t), None)
        if not b: continue
        px[c] = b["c"]
        # 1) fill pending entry at this bar's open
        if c in st["pending"]:
            fill = b["o"] * (1 + SLIP)
            eq = equity(st, st["last"])
            spend = min(st["cash"], ALLOC * eq) / (1 + FEE)
            if spend > 0.5:
                qty = spend / fill
                st["cash"] -= spend * (1 + FEE)
                st["pos"][c] = dict(qty=qty, entry=fill, t=b["t"], peak=fill)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="BUY", price=fill, qty=qty, fee=spend * FEE, why="breakout"))
            del st["pending"][c]
        # 2) manage open position on this bar
        p = st["pos"].get(c)
        if p and b["t"] > p["t"] - 1:
            exit_px = why = None
            stop = max(p["entry"] * (1 - HARD_STOP), p["peak"] * (1 - TRAIL))
            if b["t"] > p["t"] and b["l"] <= stop:
                exit_px, why = min(stop, b["o"]), "stop"
            elif b["t"] - p["t"] >= MAX_HOURS * 3600000:
                exit_px, why = b["c"], "time"
            p["peak"] = max(p["peak"], b["h"])
            if exit_px:
                sell = exit_px * (1 - SLIP)
                gross = p["qty"] * sell
                st["cash"] += gross * (1 - FEE)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why=why,
                                      pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
                del st["pos"][c]
        # 3) look for a new signal on this closed bar
        if c not in st["pos"] and c not in st["pending"] and not st["halted"]:
            hist = [x for x in bars if x["t"] < t][-LOOKBACK:]
            if len(hist) == LOOKBACK:
                hi = max(x["h"] for x in hist); av = sum(x["v"] for x in hist) / LOOKBACK
                if b["c"] > hi and b["v"] > VOL_MULT * av:
                    st["pending"][c] = b["t"]
    st["last"].update(px)
    eq = equity(st, st["last"])
    st["peak_equity"] = max(st["peak_equity"], eq)
    if eq < st["peak_equity"] * (1 - MAX_DRAWDOWN):
        st["halted"] = True
    return eq

def run(series=None, state_name="state.json", write=True):
    series = series or {c: candles(c) for c in COINS}
    st = load(state_name, None)
    first = st is None
    ts = sorted({b["t"] for bars in series.values() for b in bars})
    if first:
        st = dict(cash=START_CASH, pos={}, pending={}, last={}, log=[], halted=False, peak_equity=START_CASH,
                  started=iso(ts[-1]), done_t=ts[-1], bench_start=None, curve=[])
        # start from the latest closed bar: no hindsight
        st["bench_start"] = {c: [b for b in bars if b["t"] == ts[-1]][0]["c"] for c, bars in series.items()}
        new = []
    else:
        new = [t for t in ts if t > st["done_t"]]
    for t in new:
        eq = step(st, series, t)
        bench = START_CASH * sum(st["last"][c] / st["bench_start"][c] for c in COINS if c in st["last"]) / len(COINS)
        st["curve"].append(dict(time=iso(t), equity=round(eq, 4), hold=round(bench, 4)))
        st["done_t"] = t
    if first or not st["curve"]:
        pass
    if write:
        st["curve"] = st["curve"][-2000:]
        save(state_name, st)
        eq = equity(st, st["last"]) if st["last"] else START_CASH
        save("summary.json", dict(updated=iso(int(time.time() * 1000)), mode="PAPER ONLY", started=st["started"],
             equity=round(eq, 4), start_cash=START_CASH, pnl_pct=round((eq / START_CASH - 1) * 100, 2),
             halted=st["halted"], open_positions=st["pos"], trades=st["log"][-100:], curve=st["curve"],
             bars_processed=len(new)))
    return st

if __name__ == "__main__":
    if os.path.exists(os.path.join(D, "HALT")):
        print("HALT file present: not trading"); sys.exit(0)
    s = run()
    print("equity", round(equity(s, s["last"]), 4), "open", list(s["pos"]), "trades", len(s["log"]), "halted", s["halted"])
