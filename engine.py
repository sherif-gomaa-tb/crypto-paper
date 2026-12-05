"""Paper trading engine. PAPER ONLY: no keys, no orders, public prices only.
Reads closed 1h candles from OKX (public), simulates long-only spot trades,
keeps state in data/*.json. Safe to run any number of times (idempotent)."""
import json, os, sys, time, urllib.request, urllib.parse, datetime as dt

ORIG_COINS = ["DOGE-USDT", "PEPE-USDT", "BONK-USDT"]   # the original 3: kept always, used for the "hold the original 3" benchmark
START_CASH = 10000.0       # paper money (restarted at 10,000 on Dec 3; the old 15 USD books are archived in data/archive_15usd)
MAX_PART = 0.005           # realism guard: one order is at most 0.5% of the coin's 24h turnover
IMPACT = 0.5               # extra slippage = IMPACT x (order size / 24h turnover)
FEE = 0.001                # 0.1% per side (spot taker)
SLIP = 0.001               # 0.1% worse fill on every market fill
ALLOC = 0.10               # share of equity per position (was 0.33 with 3 coins; 10% so up to 10 positions fit)
MAX_POS = 10               # max positions open or pending at once (was 3 by cash size)
DAILY_CAP = 20             # max new entries per UTC day (a ceiling, signals still decide)
LOOKBACK = 12              # breakout window, hours (was 24; loosened Dec 3 at the owner's request)
VOL_MULT = 1.2             # (was 1.5; loosened Dec 3 at the owner's request)
HARD_STOP = 0.03
TRAIL = 0.04
MAX_HOURS = 48
MAX_DRAWDOWN = 0.20        # engine halts itself at -20% from peak
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def _universe():
    """Coin list written by universe.py (top liquid OKX spot USDT pairs). Falls back to the original 3."""
    try: return json.load(open(os.path.join(D, "universe.json")))["coins"]
    except Exception: return list(ORIG_COINS)
COINS = _universe()

def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paper-engine"}), timeout=20) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2)
    raise err

CACHE = "/tmp/okx_cache"
def cached_get(url, ttl=240, pause=0.12):
    """Public OKX GET with a short disk cache (shared by the steps of one workflow run) and a pause between
    live requests (OKX allows 20 requests / 2 s per IP; we stay near 8 / s)."""
    import hashlib
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest())
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < ttl:
        return json.load(open(p))
    time.sleep(pause)
    j = get(url)
    json.dump(j, open(p, "w"))
    return j

def fetch_all(coins):
    """Hourly candles for each coin, in the given order. A coin that fails is skipped this run, never fatal."""
    out = {}
    for c in coins:
        try:
            bars = candles(c)
            if bars: out[c] = bars
        except Exception as ex:
            print("skip", c, ex)
    return out

def candles(inst, limit=100):
    j = cached_get("https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode({"instId": inst, "bar": "1H", "limit": limit}))
    rows = [r for r in j["data"] if r[8] == "1"]  # confirmed (closed) only
    rows.sort(key=lambda r: int(r[0]))
    return [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5])) for r in rows]

LOG_SKIPS = True          # review.py turns this off for its what-if replays (they were writing 78k log lines per run)
GATED = False              # True only for the gated books (gated.py): skip an entry when the advisor panel says SELL
_PANEL = None
def panel_for(c):
    """Advisor panel action (BUY/SELL/HOLD) for a coin from the last finished UTC day (data/panel_now.json), or NA."""
    global _PANEL
    if _PANEL is None: _PANEL = load("panel_now.json", {}).get("panel", {})
    return _PANEL.get(c[:-5], {}).get("action", "NA")

_AVOID = None
def avoid(rule, c):
    """Do-not-repeat check. Uses ONLY patterns the user approved (data/learn/avoid.json, empty by default). Any error means no skip."""
    global _AVOID
    try:
        if _AVOID is None: _AVOID = load("learn/avoid.json", [])
        p = panel_for(c)
        for a in _AVOID:
            if a.get("panel") is None and a.get("coin") is None: continue
            if a.get("rule") in (None, rule) and a.get("panel") in (None, p) and a.get("coin") in (None, c):
                if LOG_SKIPS:
                    os.makedirs(os.path.join(D, "learn"), exist_ok=True)
                    open(os.path.join(D, "learn", "skipped.jsonl"), "a").write(json.dumps(dict(logged=iso(int(time.time() * 1000)), rule=rule, coin=c, pattern=a)) + "\n")
                return True
    except Exception:
        return False
    return False

def load(name, default):
    p = os.path.join(D, name)
    return json.load(open(p)) if os.path.exists(p) else default

def save(name, obj):
    os.makedirs(D, exist_ok=True)
    json.dump(obj, open(os.path.join(D, name), "w"), indent=1)

def iso(ms): return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")

def liq(bars, t):
    """24h turnover in USDT from the last 24 hourly bars up to and including t (price x base volume)."""
    h = [x for x in bars if x["t"] <= t][-24:]
    return max(sum(x["v"] * x["c"] for x in h), 1.0)

def slip_for(notional, bars, t):
    return SLIP + IMPACT * notional / liq(bars, t)

def maybe_restart(state_names, summary_names, start):
    """One-time archive: if the saved book was started with a different paper amount, move it to data/archive_15usd
    so old and new results are never mixed. Safe to run any number of times."""
    import shutil
    st = load(state_names[0], None)
    if st is None or st.get("start_cash") == start: return False
    arch = os.path.join(D, "archive_15usd"); os.makedirs(arch, exist_ok=True)
    for n in list(state_names) + list(summary_names):
        p = os.path.join(D, n)
        if os.path.exists(p): shutil.move(p, os.path.join(arch, n))
    open(os.path.join(arch, "README.txt"), "w").write("Old paper books that started with 15 USD (Dec 2-3, 2026). Archived when the paper money was raised to 10,000 USD. Not comparable with the new books.\n")
    print("archived old books:", state_names); return True

def entries_today(st, t):
    d = iso(t)[:10]
    return sum(1 for x in st["log"] if x["side"] == "BUY" and x["time"][:10] == d) + len(st["pending"])

def equity(st, px):
    return st["cash"] + sum(p["qty"] * px[c] for c, p in st["pos"].items())

def guard_missing(st, px, t, cool=None):
    """Safety net (a bug fix, not a trading rule): an open position whose coin has had no price for 3 hours is closed at the
    last known price (normal fee, base slippage) with why="no_price_3h", so a position can never sit unmanaged."""
    seen = st.setdefault("seen", {})
    for c in px: seen[c] = t
    for c in list(st["pos"]):
        if c not in seen: seen[c] = t          # first time this code sees the position: the 3 hours start now
    for c, p in list(st["pos"].items()):
        if c in px or t - seen.get(c, t) < 3 * 3600000: continue
        lp = st["last"].get(c, p["entry"])
        sell = lp * (1 - SLIP); gross = p["qty"] * sell
        st["cash"] += gross * (1 - FEE)
        st["log"].append(dict(time=iso(t), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why="no_price_3h",
                              pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
        if cool is not None: cool[c] = t
        del st["pos"][c]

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
            eq = equity(st, st["last"])
            if len(st["pos"]) >= MAX_POS: del st["pending"][c]; continue
            spend = min(st["cash"], ALLOC * eq) / (1 + FEE)
            spend = min(spend, MAX_PART * liq(bars, b["t"]))      # realism guard for thin coins
            fill = b["o"] * (1 + slip_for(spend, bars, b["t"]))
            if spend > START_CASH * 0.001:
                qty = spend / fill
                st["cash"] -= spend * (1 + FEE)
                st["pos"][c] = dict(qty=qty, entry=fill, t=b["t"], peak=fill)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="BUY", price=fill, qty=qty, fee=spend * FEE, why="breakout", panel=panel_for(c)))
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
                sell = exit_px * (1 - slip_for(p["qty"] * exit_px, bars, b["t"]))
                gross = p["qty"] * sell
                st["cash"] += gross * (1 - FEE)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why=why,
                                      pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
                del st["pos"][c]
        # 3) look for a new signal on this closed bar
        if c not in st["pos"] and c not in st["pending"] and not st["halted"] and len(st["pos"]) + len(st["pending"]) < MAX_POS and entries_today(st, t) < DAILY_CAP:
            hist = [x for x in bars if x["t"] < t][-LOOKBACK:]
            if len(hist) == LOOKBACK:
                hi = max(x["h"] for x in hist); av = sum(x["v"] for x in hist) / LOOKBACK
                if b["c"] > hi and b["v"] > VOL_MULT * av and not (GATED and panel_for(c) == "SELL") and not avoid("breakout", c):
                    st["pending"][c] = b["t"]
    guard_missing(st, px, t)
    st["last"].update(px)
    eq = equity(st, st["last"])
    st["peak_equity"] = max(st["peak_equity"], eq)
    if eq < st["peak_equity"] * (1 - MAX_DRAWDOWN):
        st["halted"] = True
    return eq

def run(series=None, state_name="state.json", write=True, summary_name="summary.json"):
    series = series or fetch_all(COINS)
    if write: maybe_restart([state_name], [summary_name], START_CASH)
    st = load(state_name, None)
    first = st is None
    ts = sorted({b["t"] for bars in series.values() for b in bars})
    if first:
        st = dict(cash=START_CASH, pos={}, pending={}, last={}, log=[], halted=False, peak_equity=START_CASH,
                  started=iso(ts[-1]), done_t=ts[-1], bench_start=None, curve=[], start_cash=START_CASH)
        # start from the latest closed bar: no hindsight
        st["bench_start"] = {c: [b for b in bars if b["t"] == ts[-1]][0]["c"] for c, bars in series.items()}
        new = []
    else:
        new = [t for t in ts if t > st["done_t"]]
    for t in new:
        eq = step(st, series, t)
        bench = START_CASH * sum(st["last"][c] / st["bench_start"][c] for c in st["bench_start"] if c in st["last"]) / len(st["bench_start"])
        if "bench_all" not in st: st["bench_all"] = dict(st["last"])   # all coins at the moment the universe was widened
        ba = START_CASH * sum(st["last"][c] / st["bench_all"][c] for c in st["bench_all"] if c in st["last"]) / len(st["bench_all"])
        st["curve"].append(dict(time=iso(t), equity=round(eq, 4), hold=round(bench, 4), hold_all=round(ba, 4)))
        st["done_t"] = t
    if first or not st["curve"]:
        pass
    if write:
        st["curve"] = st["curve"][-2000:]
        save(state_name, st)
        eq = equity(st, st["last"]) if st["last"] else START_CASH
        save(summary_name, dict(updated=iso(int(time.time() * 1000)), mode="PAPER ONLY", started=st["started"],
             equity=round(eq, 4), start_cash=START_CASH, pnl_pct=round((eq / START_CASH - 1) * 100, 2),
             halted=st["halted"], open_positions=st["pos"], trades=st["log"][-100:], curve=st["curve"], coins=len(COINS),
             bars_processed=len(new)))
    return st

if __name__ == "__main__":
    if os.path.exists(os.path.join(D, "HALT")):
        print("HALT file present: not trading"); sys.exit(0)
    s = run()
    print("equity", round(equity(s, s["last"]), 4), "open", list(s["pos"]), "trades", len(s["log"]), "halted", s["halted"])
