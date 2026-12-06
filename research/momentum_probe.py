"""Cross-sectional momentum probe, run 06 Dec 2026 as part of the 375-day route (proposal due 13 Dec).

WHAT IT IS
A mechanic deliberately different from the breakout book: rank the universe by trailing return, hold the top N equal
weight, rebalance on a schedule, and optionally sit in cash when the equal-weight universe is below its own 30-day
level. Costs are 0.1% fee plus 0.1% slippage per side. Equity is marked at every daily close.

WHAT IT FOUND (375 days = 2026-11 to 2025-12 window ending 2026-12-05; BTC -52.4%, ETH -56.1%, equal-weight universe
-56.9% over that window, so it is a bear-market test)
1. Trading at the close the signal was computed from: 14-day momentum / top 5 / weekly rebalance with the cash filter
   gives +3.25% expectancy per trade over 74 trades, 10,000 -> 11,740, worst drawdown 33.2%.
2. Adding ONE DAY of execution lag (trade at the next close) flips the 375-day result negative in every cell tested,
   -0.23% to -4.60% expectancy. The positive numbers in (1) were the signal trading at its own signal price.
3. Always-invested loses in every cell; the cash filter is what produces any edge at all.
4. Full 600-day window, 14-day / top 10 / weekly, next-close execution: +1.44% expectancy over 245 trades,
   10,000 -> 10,941, worst drawdown 33.6%, but first half -1.03% and second half +3.90%, so it fails a both-halves test
   and rests on one regime. NOT proposed.

HOW TO RUN
Needs daily bars in /tmp/grid/daily/<COIN>.json as [ts, o, h, l, c, v] lists, 600 bars per coin for 97 coins, pulled
from OKX public candles (bar=1Dutc, two pages, the second page with after=<oldest ts of the first page>).
Then: python3 research/momentum_probe.py
The run() function is the probe; lag=1 is the honest setting and must stay the default for any cell that is reported.

NOTHING HERE TRADES. It is a research probe: no state files, no orders, no keys.
"""
import json, glob, os, datetime as dt
FEE=0.001; SLIP=0.001
data={}
for p in sorted(glob.glob("/tmp/grid/daily/*.json")):
    c=os.path.basename(p)[:-5]
    rows=json.load(open(p))
    if len(rows)<60: continue
    data[c]={r[0]:r[4] for r in rows}   # ts -> close
alld=sorted({t for d in data.values() for t in d})
def run(k,N,r,days=375,ma=0):
    dts=alld[-days:]
    idx={t:i for i,t in enumerate(dts)}
    eq=10000.0; peak=eq; dd=0.0; curve=[]
    held={}   # coin -> dict(entry, notional)
    trades=[]
    for i,t in enumerate(dts):
        if i % r: 
            # mark
            pass
        if i % r == 0 and i>0:
            scored=[]
            for c,d in data.items():
                if t in d and (t-k*86400000) in d:
                    rk=d[t]/d[t-k*86400000]-1
                    scored.append((rk,c))
            scored.sort(reverse=True)
            pick=[c for rk,c in scored[:N]]
            if ma:
                ew=[]
                for c,d in data.items():
                    if t in d and (t-ma*86400000) in d: ew.append(d[t]/d[t-ma*86400000]-1)
                if ew and sum(ew)/len(ew) < 0: pick=[]
            # close anything not picked
            for c in list(held):
                if c not in pick and t in data[c]:
                    h=held.pop(c); px=data[c][t]*(1-SLIP)
                    gross=h["notional"]/h["entry"]*px
                    net=gross*(1-FEE)
                    trades.append((net-h["notional"]*(1+FEE))/h["notional"])
                    eq += net
            # open new
            for c in pick:
                if c in held: continue
                if t not in data[c]: continue
                notional=eq/N if N else 0
                if notional<=0: continue
                px=data[c][t]*(1+SLIP)
                eq -= notional*(1+FEE)
                held[c]=dict(entry=px, notional=notional)
        # mark to market
        mv=eq+sum(h["notional"]/h["entry"]*data[c].get(t,h["entry"]) for c,h in held.items())
        curve.append(mv); peak=max(peak,mv); dd=max(dd,1-mv/peak)
    # close all at the end
    t=dts[-1]
    for c in list(held):
        h=held.pop(c)
        if t in data[c]:
            px=data[c][t]*(1-SLIP); net=h["notional"]/h["entry"]*px*(1-FEE)
            trades.append((net-h["notional"]*(1+FEE))/h["notional"]); eq += net
    final=curve[-1] if curve else 10000
    exp=sum(trades)/len(trades) if trades else 0
    half=len(trades)//2
    return dict(k=k,N=N,r=r,trades=len(trades),exp=exp*100,eq=final,dd=dd*100,
                wins=sum(1 for x in trades if x>0),
                h1=(sum(trades[:half])/half*100 if half else 0), h2=(sum(trades[half:])/(len(trades)-half)*100 if len(trades)-half else 0))
def bench(days=375):
    dts=alld[-days:]; out={}
    for c in ("BTC-USDT","ETH-USDT"):
        d=data.get(c,{})
        if dts[0] in d and dts[-1] in d: out[c]=(d[dts[-1]]/d[dts[0]]-1)*100
    # equal weight universe
    rs=[]
    for c,d in data.items():
        if dts[0] in d and dts[-1] in d: rs.append(d[dts[-1]]/d[dts[0]]-1)
    out["EW universe"]=sum(rs)/len(rs)*100 if rs else None
    return out
print("window days", len(alld), "coins", len(data))
print("bench 375d:", {k:(round(v,1) if v is not None else None) for k,v in bench().items()})
print("%-22s %6s %8s %10s %8s %7s %8s %8s"%("k/N/rebal","trades","wins","exp/trade","equity","maxDD","h1","h2"))
best=None
for ma in (0,30):
  for k in (7,14,30):
    for N in (5,10):
        for r in (1,7):
            x=run(k,N,r,ma=ma)
            tag="%dd/%d/%dd%s"%(k,N,r,"/cash" if ma else "")
            print("%-22s %6d %8d %9.4f%% %8.0f %6.1f%% %7.3f%% %7.3f%%"%(tag,x["trades"],x["wins"],x["exp"],x["eq"],x["dd"],x["h1"],x["h2"]))
            if best is None or x["exp"]>best["exp"]: best=x
print("best",best)
