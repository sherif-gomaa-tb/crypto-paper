import json, glob, sys, time
sys.path.insert(0, '/tmp/cb/cryptobot')
import engine, app

stop = float(sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 2160
share = 100.0
files = sorted(glob.glob('/tmp/cb/parts12/*.json'))
tot_eq = 0.0; trades = 0; coins = 0; used = 0; dd = []
t0 = time.time()
for f in files:
    sym = f.split('/')[-1].replace('.json', '')
    d = json.load(open(f))['candles']
    if len(d['close']) < N: continue
    c = {k: v[-N:] for k, v in d.items()}
    cfg = dict(app.DEFAULTS)
    cfg.update({"symbol": sym, "budget_usdt": share, "stop_loss_pct": stop, "take_profit_pct": 5.0})
    r = engine.backtest(c, cfg, 0.25)
    tot_eq += share * (1 + r['return_pct'] / 100.0)
    trades += r['trades']; coins += 1
    if r['trades'] > 0: used += 1
    dd.append(r['max_drawdown_pct'])
out = {"stop_pct": stop, "bars_per_coin": N, "coins": coins, "coins_with_trades": used,
       "closed_trades": trades, "total_equity": round(tot_eq, 2),
       "return_pct": round((tot_eq / (share * coins) - 1) * 100, 3),
       "expectancy_usdt_per_trade": round((tot_eq - share * coins) / trades, 4) if trades else None,
       "expectancy_pct_of_position": round((tot_eq - share * coins) / trades / share * 100, 4) if trades else None,
       "median_max_dd_pct": round(sorted(dd)[len(dd)//2], 2) if dd else None,
       "secs": round(time.time() - t0, 1)}
json.dump(out, open('/tmp/cb/replay_%g.json' % stop, 'w'), ensure_ascii=False)
print(json.dumps(out, ensure_ascii=False))

