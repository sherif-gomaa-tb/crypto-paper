"""Advisor log (PAPER ONLY, no orders, no keys, no AI). Runs the rule-based advisors ported from the
Trading Businessman panel (tb/advisors.py, unchanged) on DAILY closes from OKX public candles, logs each
advisor's opinion and the panel's rule decision once per finished UTC day, and scores them later against the
next day's move. It NEVER trades and never changes engine.py / dip.py. Advisors used: crypto_majors, altcoins,
technical, macro (egx/global/fundamental do not apply to crypto). Risk sizing is computed; discipline veto is not
(no panel positions here)."""
import os, sys, json, time, urllib.parse
import engine as E
from tb import advisors as A, config as C

SYMS = sorted({c[:-5] for c in E.COINS} | {"BTC", "ETH", "SOL"})   # the paper universe (data/universe.json) + the coins the panel names
ENGINE = {c[:-5] for c in E.COINS}
C.MARKETS = {"crypto": {"name_ar": "crypto", "currency": "USD", "capital": E.START_CASH, "symbols": [s + "USDT" for s in SYMS]}}
VOTERS = [("crypto_majors", A.advisor_crypto_majors), ("altcoins", A.advisor_altcoins), ("technical", A.advisor_technical), ("macro", A.advisor_macro)]
DEC = C.DECISION

def fetch_daily(sym, limit=300):
    j = E.cached_get("https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode({"instId": sym + "-USDT", "bar": "1Dutc", "limit": limit}), ttl=3600)
    rows = sorted([r for r in j["data"] if r[8] == "1"], key=lambda r: int(r[0]))
    return [dict(date=E.iso(int(r[0]))[:10], close=float(r[4])) for r in rows]

def opinions(snap):
    out = {}
    for name, fn in VOTERS:
        out[name] = fn(snap, {})
    return out

def learned():
    try: return E.load("advisor_weights.json", None) or {}
    except Exception: return {}

def decide(snap, ops, sym, weighted=False):
    s = sym + "USDT"; net = mass = 0.0; votes = []
    LW = learned() if weighted else {}; W = LW.get("weights", {}); TH = DEC["min_net_score"] + (LW.get("threshold_offset", 0.0) if weighted else 0.0)
    for adv, items in ops.items():
        for o in items:
            if o.symbol == s and o.active:
                wt = W.get(adv, 1.0); net += wt * o.stance * o.confidence; mass += wt * abs(o.confidence); votes.append(o)
    raw = net / mass if mass else 0.0
    adj, agree, _ = A.reviewer_adjust(raw, votes)
    act = "HOLD"
    if len(votes) >= DEC["min_votes"] and agree >= DEC["min_agreement"] and abs(adj) >= TH:
        act = "BUY" if adj > 0 else "SELL"
    stop = None
    if act != "HOLD":
        rv = A.risk_verdict(snap, {}, "crypto", s, E.START_CASH, E.START_CASH); stop = round(rv.stop_pct * 100, 1)
        if not rv.approved: act = "HOLD"
    return dict(net=round(adj, 3), agree=round(agree, 2), votes=len(votes), action=act, stop_pct=stop)

def snap_upto(hist, d):
    """Snapshot as of date d (YYYY-MM-DD): each coin's history up to and including d. Coins with short history abstain."""
    out = {}
    for s, h in hist.items():
        k = sum(1 for x in h if x["date"] <= d)
        if k: out[s + "USDT"] = {"history": h[:k]}
    return {"symbols": out}

def day_rows(hist, d):
    snap = snap_upto(hist, d); ops = opinions(snap); rows = []
    for s in SYMS:
        h = [x for x in hist[s] if x["date"] <= d]
        if not h or h[-1]["date"] != d: continue
        adv = {}
        for name, items in ops.items():
            for o in items:
                if o.symbol == s + "USDT": adv[name] = dict(stance=round(o.stance, 3), conf=round(o.confidence, 2))
        rows.append(dict(date=d, coin=s, engine_coin=s in ENGINE, close=h[-1]["close"], advisors=adv, panel=decide(snap, ops, s, weighted=True)))
    return rows

def backtest(hist):
    """Rules fixed in advance (not tuned). Stance vs next-day move over the stored history. A BACKTEST, not live."""
    dates = [x["date"] for x in hist["BTC"]]; n = len(dates); stats = {}; up = tot = 0; pan = {"BUY": [0, 0, 0.0], "SELL": [0, 0, 0.0]}
    px = {s: {x["date"]: x["close"] for x in h} for s, h in hist.items()}
    for i in range(60, n - 1):
        dd, d1 = dates[i], dates[i + 1]
        snap = snap_upto(hist, dd); ops = opinions(snap)
        for s in SYMS:
            if dd not in px[s] or d1 not in px[s]: continue
            mv = px[s][d1] / px[s][dd] - 1
            if abs(mv) < 0.0005: continue
            up += mv > 0; tot += 1
            for name, items in ops.items():
                for o in items:
                    if o.symbol == s + "USDT" and o.active:
                        r = stats.setdefault(name, [0, 0]); r[0] += 1; r[1] += (mv > 0) == (o.stance > 0)
            d = decide(snap, ops, s)
            if d["action"] in pan:
                p = pan[d["action"]]; p[0] += 1; p[1] += (mv > 0) == (d["action"] == "BUY"); p[2] += mv if d["action"] == "BUY" else -mv
    return dict(days=n - 61, samples=tot, coins=len(hist), base_up_rate=round(up / tot, 3) if tot else None,
                advisors={k: dict(n=v[0], hits=v[1], rate=round(v[1] / v[0], 3)) for k, v in stats.items() if v[0]},
                panel={k: dict(n=v[0], hits=v[1], rate=round(v[1] / v[0], 3) if v[0] else None, avg_next_day_pct=round(v[2] / v[0] * 100, 2) if v[0] else None) for k, v in pan.items()},
                note="BACKTEST on stored daily history with fixed rules. Not live. Different market periods can behave differently.")

def main():
    hist = {}
    for s in SYMS:
        try: hist[s] = fetch_daily(s)
        except Exception as ex: print("advisor skip", s, ex)
    if "BTC" not in hist: print("no BTC data"); return
    st = E.load("advisor_state.json", None)
    last = hist["BTC"][-1]["date"]
    bt = E.load("advisor_backtest.json", None)
    if st is None or not bt or bt.get("coins") != len(hist):   # (re)run the backtest when the universe size changed
        E.save("advisor_backtest.json", dict(generated=E.iso(int(time.time() * 1000)), **backtest(hist)))
        print("advisor backtest written")
    if st is None:
        st = dict(last_date=hist["BTC"][-2]["date"] if len(hist["BTC"]) > 1 else last, pending=[], live={})
    if last > st["last_date"]:
        rows = day_rows(hist, last)
        # score yesterday's pending opinions against today's close
        px = {r["coin"]: r["close"] for r in rows}; outs = []
        for p in st["pending"]:
            if p["coin"] in px and p["close"]:
                mv = px[p["coin"]] / p["close"] - 1
                if abs(mv) >= 0.0005:
                    r = st["live"].setdefault(p["advisor"], [0, 0]); hit = (mv > 0) == (p["stance"] > 0); r[0] += 1; r[1] += hit
                    o = dict(date=last, coin=p["coin"], advisor=p["advisor"], stance=p["stance"], move_pct=round(mv * 100, 3), hit=bool(hit))
                    if not hit and p.get("votes"): o["wrong_voters"] = [a for a, sv in p["votes"].items() if (sv > 0) != (mv > 0)]
                    outs.append(o)
        st["pending"] = [dict(coin=r["coin"], close=r["close"], advisor=a, stance=v["stance"]) for r in rows for a, v in r["advisors"].items() if abs(v["stance"]) > 0.05] + \
                        [dict(coin=r["coin"], close=r["close"], advisor="PANEL_" + r["panel"]["action"], stance=1 if r["panel"]["action"] == "BUY" else -1, votes={a: v["stance"] for a, v in r["advisors"].items() if abs(v["stance"]) > 0.05}) for r in rows if r["panel"]["action"] != "HOLD"]
        with open(os.path.join(E.D, "advisor_outcomes.jsonl"), "a") as f:
            for o in outs: f.write(json.dumps(o, ensure_ascii=False) + "\n")
        with open(os.path.join(E.D, "advisor_log.jsonl"), "a") as f:
            for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        st["last_date"] = last; print("advisor rows:", len(rows), "for", last)
    else: print("advisor log up to date", st["last_date"])
    E.save("advisor_state.json", st)
    try:
        import advisor_learn; advisor_learn.learn()
    except Exception as ex: print("advisor learn skipped:", ex)

if __name__ == "__main__":
    main()
