import engine, json
# Offline backtest on the last ~100h of real candles + synthetic checks. Not evidence of future results.
series = {c: engine.candles(c) for c in engine.COINS}
ts = sorted({b["t"] for b in next(iter(series.values()))})
st = dict(cash=15.0,pos={},pending={},last={},log=[],halted=False,peak_equity=15.0,started="x",done_t=0,bench_start=None,curve=[])
for t in ts: engine.step(st, series, t)
print("backtest ~100h: trades", len(st["log"]), "equity", round(engine.equity(st, st["last"]),4))
# synthetic: breakout then stop
def bar(t,o,h,l,c,v): return dict(t=t*3600000,o=o,h=h,l=l,c=c,v=v)
b=[bar(i,1,1.01,0.99,1,100) for i in range(30)]
b.append(bar(30,1,1.10,1,1.08,500)); b.append(bar(31,1.08,1.09,1.07,1.08,100)); b.append(bar(32,1.08,1.08,0.9,0.95,100))
s2=dict(cash=15.0,pos={},pending={},last={},log=[],halted=False,peak_equity=15.0)
for i in range(len(b)): engine.step(s2,{"X":b},b[i]["t"])
print([ (x["side"],round(x["price"],4),x["why"]) for x in s2["log"]], "cash", round(s2["cash"],4))
assert s2["log"][0]["side"]=="BUY" and s2["log"][1]["why"]=="stop" and not s2["pos"]
print("synthetic OK")
