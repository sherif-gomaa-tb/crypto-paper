"""Journal: records, for every closed hourly candle and coin, the signal numbers of BOTH strategies
and why each one did not buy. Also keeps the candle history for later review. PAPER ONLY, read-only
with respect to the strategies: it never changes engine.py or dip.py state."""
import os, sys, json
import engine as E, dip as D

def metrics(bars, i):
    b = bars[i]; hist = bars[:i + 1]
    last24 = bars[max(0, i - 24):i]; hi = max(x["h"] for x in last24); av = sum(x["v"] for x in last24) / len(last24)
    closes = [x["c"] for x in hist]
    r = [D.rsi(closes[:len(closes) - k]) for k in range(3)]
    rv = [x for x in r if x is not None]
    rng = sum((x["h"] - x["l"]) / x["c"] for x in bars[max(0, i - 24):i + 1]) / len(bars[max(0, i - 24):i + 1])
    m = dict(close=b["c"], chg24=round((b["c"] / bars[max(0, i - 24)]["c"] - 1) * 100, 2), range24=round(rng * 100, 2),
             gap_hi=round((b["c"] / hi - 1) * 100, 2), volx=round(b["v"] / av, 2),
             rsi=round(r[0], 1) if r[0] is not None else None, rsi_min3=round(min(rv), 1) if rv else None,
             green=b["c"] > b["o"] and i > 0 and b["c"] > bars[i - 1]["c"])
    bk = {"price_above_24h_high": m["gap_hi"] > 0, "volume_1.5x": m["volx"] > E.VOL_MULT}
    dp = {"down_6pct_from_24h_high": m["gap_hi"] <= -D.DROP * 100, "rsi_oversold": m["rsi_min3"] is not None and m["rsi_min3"] <= D.RSI_MAX,
          "turning_green": m["green"], "not_crash_candle": (b["o"] / b["c"] - 1) > -D.CRASH_BAR}
    m["bk_block"] = [k for k, v in bk.items() if not v]; m["dip_block"] = [k for k, v in dp.items() if not v]
    return m

def main():
    store = E.load("candles.json", {})
    series = {}
    for c, fetched in E.fetch_all(E.COINS).items():
        for b in fetched:
            store.setdefault(c, {})[str(b["t"])] = [b["o"], b["h"], b["l"], b["c"], b["v"]]
        keep = sorted(store[c], key=int)[-720:]; store[c] = {k: store[c][k] for k in keep}   # at most 30 days per coin
        series[c] = [dict(t=int(t), o=v[0], h=v[1], l=v[2], c=v[3], v=v[4]) for t, v in sorted(store[c].items(), key=lambda kv: int(kv[0]))]
    E.save("candles.json", store)
    js = E.load("journal_state.json", None)
    ts = sorted({b["t"] for bars in series.values() for b in bars})
    if js is None: js = {"done_t": ts[-1]}; new = []   # start now, like the strategies
    else: new = [t for t in ts if t > js["done_t"]]
    p = os.path.join(E.D, "journal.jsonl"); os.makedirs(E.D, exist_ok=True)
    with open(p, "a") as f:
        for t in new:
            for c, bars in series.items():
                idx = next((i for i, x in enumerate(bars) if x["t"] == t), None)
                if idx is None or idx < 40: continue
                f.write(json.dumps(dict(t=t, time=E.iso(t), coin=c, **metrics(bars, idx))) + "\n")
            js["done_t"] = t
    E.save("journal_state.json", js)
    print("journal rows added for", len(new), "bars")

if __name__ == "__main__":
    main()
