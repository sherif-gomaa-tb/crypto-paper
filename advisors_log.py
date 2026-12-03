"""Advisor log (PAPER ONLY, no orders, no keys, no AI). Runs the rule-based advisors ported from the
Trading Businessman panel (tb/advisors.py, unchanged) on DAILY closes from OKX public candles, logs each
advisor's opinion and the panel's rule decision once per finished UTC day, and scores them later against the
next day's move. It NEVER trades and never changes engine.py / dip.py. Advisors used: crypto_majors, altcoins,
technical, macro (egx/global/fundamental do not apply to crypto). Risk sizing is computed; discipline veto is not
(no panel positions here)."""
import os, sys, json, time, urllib.parse
import engine as E
from tb import advisors as A, config as C

SYMS = ["BTC", "ETH", "SOL", "XRP", "ADA", "LINK", "AVAX", "DOGE", "PEPE", "BONK"]   # 3 engine coins + panel crypto list
ENGINE = {"DOGE", "PEPE", "BONK"}
C.MARKETS = {"crypto": {"name_ar": "crypto", "currency": "USD", "capital": 15.0, "symbols": [s + "USDT" for s in SYMS]}}
VOTERS = [("crypto_majors", A.advisor_crypto_majors), ("altcoins", A.advisor_altcoins), ("technical", A.advisor_technical), ("macro", A.advisor_macro)]
DEC = C.DECISION

def fetch_daily(sym, limit=300):
    j = E.get("https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode({"instId": sym + "-USDT", "bar": "1Dutc", "limit": limit}))
    rows = sorted([r for r in j["data"] if r[8] == "1"], key=lambda r: int(r[0]))
    return [dict(date=E.iso(int(r[0]))[:10], close=float(r[4])) for r in rows]

def opinions(snap):
    out = {}
    for name, fn in VOTERS:
        out[name] = fn(snap, {})
    return out

def decide(snap, ops, sym):
    s = sym + "USDT"; net = mass = 0.0; votes = []
    for adv, items in ops.items():
        for o in items:
            if o.symbol == s and o.active:
                net += o.stance * o.confidence; mass += abs(o.confidence); votes.append(o)
    raw = net / mass if mass else 0.0
    adj, agree, _ = A.reviewer_adjust(raw, votes)
    act = "HOLD"
    if len(votes) >= DEC["min_votes"] and agree >= DEC["min_agreement"] and abs(adj) >= DEC["min_net_score"]:
        act = "BUY" if adj > 0 else "SELL"
    stop = None
    if act != "HOLD":
        rv = A.risk_verdict(snap, {}, "crypto", s, 15.0, 15.0); stop = round(rv.stop_pct * 100, 1)
        if not rv.approved: act = "HOLD"
    return dict(net=round(adj, 3), agree=round(agree, 2), votes=len(votes), action=act, stop_pct=stop)

def snap_upto(hist, i): return {"symbols": {s + "USDT": {"history": h[:i + 1]} for s, h in hist.items()}}

def day_rows(hist, i):
    snap = snap_upto(hist, i); ops = opinions(snap); rows = []
    for s in SYMS:
        if len(hist[s]) <= i: continue
        adv = {}
        for name, items in ops.items():
            for o in items:
                if o.symbol == s + "USDT": adv[name] = dict(stance=round(o.stance, 3), conf=round(o.confidence, 2))
        rows.append(dict(date=hist[s][i]["date"], coin=s, engine_coin=s in ENGINE, close=hist[s][i]["close"], advisors=adv, panel=decide(snap, ops, s)))
    return rows

def backtest(hist):
    """Rules fixed in advance (not tuned). Stance vs next-day move over the stored history. A BACKTEST, not live."""
    n = min(len(h) for h in hist.values()); stats = {}; up = tot = 0; pan = {"BUY": [0, 0, 0.0], "SELL": [0, 0, 0.0]}
    for i in range(60, n - 1):
        snap = snap_upto(hist, i); ops = opinions(snap)
        for s in SYMS:
            mv = hist[s][i + 1]["close"] / hist[s][i]["close"] - 1
            if abs(mv) < 0.0005: continue
            up += mv > 0; tot += 1
            for name, items in ops.items():
                for o in items:
                    if o.symbol == s + "USDT" and o.active:
                        r = stats.setdefault(name, [0, 0]); r[0] += 1; r[1] += (mv > 0) == (o.stance > 0)
            d = decide(snap, ops, s)
            if d["action"] in pan:
                p = pan[d["action"]]; p[0] += 1; p[1] += (mv > 0) == (d["action"] == "BUY"); p[2] += mv if d["action"] == "BUY" else -mv
    return dict(days=n - 61, samples=tot, base_up_rate=round(up / tot, 3) if tot else None,
                advisors={k: dict(n=v[0], hits=v[1], rate=round(v[1] / v[0], 3)) for k, v in stats.items() if v[0]},
                panel={k: dict(n=v[0], hits=v[1], rate=round(v[1] / v[0], 3) if v[0] else None, avg_next_day_pct=round(v[2] / v[0] * 100, 2) if v[0] else None) for k, v in pan.items()},
                note="BACKTEST on stored daily history with fixed rules. Not live. Different market periods can behave differently.")

def main():
    hist = {s: fetch_daily(s) for s in SYMS}
    st = E.load("advisor_state.json", None)
    last = hist["BTC"][-1]["date"]
    if st is None:
        E.save("advisor_backtest.json", dict(generated=E.iso(int(time.time() * 1000)), **backtest(hist)))
        st = dict(last_date=hist["BTC"][-2]["date"] if len(hist["BTC"]) > 1 else last, pending=[], live={}); print("advisor backtest written")
    if last > st["last_date"]:
        i = len(hist["BTC"]) - 1; rows = day_rows(hist, i)
        # score yesterday's pending opinions against today's close
        px = {r["coin"]: r["close"] for r in rows}
        for p in st["pending"]:
            if p["coin"] in px and p["close"]:
                mv = px[p["coin"]] / p["close"] - 1
                if abs(mv) >= 0.0005:
                    r = st["live"].setdefault(p["advisor"], [0, 0]); r[0] += 1; r[1] += (mv > 0) == (p["stance"] > 0)
        st["pending"] = [dict(coin=r["coin"], close=r["close"], advisor=a, stance=v["stance"]) for r in rows for a, v in r["advisors"].items() if abs(v["stance"]) > 0.05] + \
                        [dict(coin=r["coin"], close=r["close"], advisor="PANEL_" + r["panel"]["action"], stance=1 if r["panel"]["action"] == "BUY" else -1) for r in rows if r["panel"]["action"] != "HOLD"]
        with open(os.path.join(E.D, "advisor_log.jsonl"), "a") as f:
            for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        st["last_date"] = last; print("advisor rows:", len(rows), "for", last)
    else: print("advisor log up to date", st["last_date"])
    E.save("advisor_state.json", st)

if __name__ == "__main__":
    main()
