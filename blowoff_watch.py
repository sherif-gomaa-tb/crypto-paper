#!/usr/bin/env python3
"""Blow-off short watch (S3 recorder).

Records every blow-off setup on the engine's 100 OKX 1H symbols, the hypothetical
short it implies, and the outcome when it resolves. No orders, no capital, no
connection to any trading engine or its log.

Setup (fixed in advance, exactly as tested in the 7 Dec study):
  over the last 24h the close is up >= 12%, volume is >= 4x its 20-bar average,
  and the bar closes in the lower 40% of its own range.

Trade (hypothetical): short at the next bar's open, stop +2 ATR, target -3 ATR,
max hold 24 bars, stop checked before target, gap-aware fills.
Costs: 0.05% slippage each side, 0.1% fee each side, $425 notional.
Also recorded: the equal-weight basket's move over the same holding period, so
excess vs market = trade net + basket move.

Stdlib only. Writes append-only JSONL. Safe to re-run: rows are keyed and deduped.
"""
import json, os, sys, time, urllib.request, statistics, datetime

SYMBOLS = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XRP-USDT", "ZEC-USDT", "BNB-USDT", "NEAR-USDT", "HYPE-USDT", "DOGE-USDT", "PEPE-USDT", "UNI-USDT", "SUI-USDT", "TRX-USDT", "LINK-USDT", "ADA-USDT", "ENA-USDT", "STRK-USDT", "LTC-USDT", "TAO-USDT", "ALGO-USDT", "AVAX-USDT", "WLD-USDT", "XPL-USDT", "XLM-USDT", "AAVE-USDT", "HBAR-USDT", "PUMP-USDT", "ASTER-USDT", "GRAM-USDT", "INJ-USDT", "TRUMP-USDT", "BCH-USDT", "ARB-USDT", "ZRO-USDT", "DOT-USDT", "COMP-USDT", "FIL-USDT", "MEME-USDT", "ONDO-USDT", "ICP-USDT", "FET-USDT", "WLFI-USDT", "AERO-USDT", "PENDLE-USDT", "TIA-USDT", "RENDER-USDT", "NIGHT-USDT", "DASH-USDT", "APT-USDT", "PARTI-USDT", "SHIB-USDT", "PENGU-USDT", "POL-USDT", "ACT-USDT", "OP-USDT", "ZK-USDT", "ETHFI-USDT", "MMT-USDT", "JUP-USDT", "ETC-USDT", "MON-USDT", "ZAMA-USDT", "AR-USDT", "RAY-USDT", "MORPHO-USDT", "LDO-USDT", "CRV-USDT", "SKY-USDT", "WIF-USDT", "KITE-USDT", "ZEN-USDT", "VIRTUAL-USDT", "SEI-USDT", "BONK-USDT", "CHIP-USDT", "ORDI-USDT", "ATOM-USDT", "CHZ-USDT", "BOME-USDT", "PYTH-USDT", "EIGEN-USDT", "GALA-USDT", "APE-USDT", "MEGA-USDT", "TRB-USDT", "OKB-USDT", "LIT-USDT", "PONS-USDT", "MET-USDT", "VVV-USDT", "DATA-USDT", "PI-USDT", "MERL-USDT", "CT-USDT", "PNUT-USDT", "CC-USDT", "GRASS-USDT", "IOTA-USDT", "ZETA-USDT", "STX-USDT"]
SYMBOLS = list(dict.fromkeys(SYMBOLS))

BAR = "1H"
SL = 0.0005
FEE = 0.001
NOTIONAL = 425.0
MAXHOLD = 24
SCAN_BARS = 24         # how many recent closed bars to scan for new setups (covers a late or skipped run)
DATA = os.environ.get("BLOWOFF_DATA", "data/blowoff.jsonl")


def fetch(sym, limit=200):
    url = ("https://www.okx.com/api/v5/market/candles?instId=%s&bar=%s&limit=%d" % (sym, BAR, limit))
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "blowoff-watch/1.0"})
            r = json.load(urllib.request.urlopen(req, timeout=20))
            if r.get("code") == "0":
                rows = []
                for x in r["data"]:
                    if len(x) > 8 and x[8] != "1":
                        continue          # keep confirmed bars only
                    rows.append([int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])])
                rows.sort(key=lambda z: z[0])
                return rows
        except Exception:
            time.sleep(1 + attempt)
    raise RuntimeError("fetch failed: %s" % sym)


def atr14(bars):
    """EMA(14) of true range, adjust=False, from the start of the series (mirrors the study)."""
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b[2] - b[3])
        else:
            pc = bars[i - 1][4]
            trs.append(max(b[2] - b[3], abs(b[2] - pc), abs(b[3] - pc)))
    k = 2.0 / 15.0
    v = None
    for i, t in enumerate(trs):
        v = t if v is None else v + k * (t - v)
        if i < 13:
            pass
    return v


def is_setup(bars, i):
    """Blow-off at bar i: +12% over 24h, volume >= 4x the 20-bar average, close in lower 40% of range.

    The 24h lookback must be exactly 24 hours (a data gap means no setup, same as the study,
    which saw a missing row as a failed condition).
    """
    if i < 25:
        return False
    if bars[i][0] - bars[i - 24][0] != 86400000:
        return False
    c, h, l, v = bars[i][4], bars[i][2], bars[i][3], bars[i][5]
    c24 = bars[i - 24][4]
    if c24 <= 0:
        return False
    r24 = c / c24 - 1.0
    if r24 <= 0.12:
        return False
    vols = [bars[j][5] for j in range(i - 19, i + 1)]
    vm = sum(vols) / len(vols)
    if vm <= 0 or v < 4 * vm:
        return False
    rng = h - l
    if rng <= 0:
        return False
    if (c - l) / rng >= 0.40:
        return False
    return True


def load_rows(path):
    rows = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        pass
    return rows


STATUS = os.path.join(os.path.dirname(DATA) or ".", "blowoff-status.json")


def iso_ms(ms):
    return datetime.datetime.utcfromtimestamp(ms / 1000.0).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_status(rows, pending=None):
    """Machine-readable summary for the five-system page. Recorder only: no capital, no orders."""
    setups = {r["id"]: r for r in rows if r.get("kind") == "setup"}
    res = [r for r in rows if r.get("kind") == "resolve"]
    nets = [r["net"] for r in res if r.get("net") is not None]
    ex = [r["excess"] for r in res if r.get("excess") is not None]
    newest = max([r.get("detected_at") or "" for r in setups.values()] or [""]) or None
    st = {
        "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "setups_recorded": len(setups),
        "setups_resolved": len({r["id"] for r in res}),
        "open_setups": len(setups) - len({r["id"] for r in res}),
        "wins": sum(1 for x in nets if x > 0),
        "losses": sum(1 for x in nets if x <= 0),
        "average_excess_vs_market_pct": None if not ex else round(100 * sum(ex) / len(ex), 3),
        "average_net_pct": None if not nets else round(100 * sum(nets) / len(nets), 3),
        "newest_setup_at": newest,
        "open_detail": pending or [],
        "next_deadline_utc": min([p["deadline_utc"] for p in (pending or [])] or [None], key=lambda x: x or "9999") if pending else None,
        "note": "Recorder only: hypothetical short setups on real OKX prices. Holds no capital and places no orders.",
    }
    os.makedirs(os.path.dirname(STATUS) or ".", exist_ok=True)
    with open(STATUS, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)
        f.write("\n")
    return st


def main():
    backfill = None
    if len(sys.argv) > 2 and sys.argv[1] == "--backfill":
        backfill = sys.argv[2]

    if backfill:
        blob = json.load(open(backfill))
        series = {s: [[int(r[0])] + [float(x) for x in r[1:6]] for r in v] for s, v in blob.items()}
        rows = []
    else:
        series, errors = {}, []
        for s in SYMBOLS:
            try:
                series[s] = fetch(s)
            except Exception as e:
                errors.append("%s: %s" % (s, str(e)[:80]))
            time.sleep(0.05)
        rows = load_rows(DATA)

    seen = set(r.get("id") for r in rows if r.get("kind") == "setup")
    resolved = set(r.get("id") for r in rows if r.get("kind") == "resolve")
    new, done = [], []

    # close matrix for the basket benchmark
    closes = {}
    for s, bars in series.items():
        for b in bars:
            closes.setdefault(b[0], []).append(b[4])

    for s, bars in series.items():
        n = len(bars)
        start = max(25, n - SCAN_BARS) if not backfill else 500
        for i in range(start, n - 1):          # need a bar after i for the entry
            if not is_setup(bars, i):
                continue
            sid = "%s@%d" % (s, bars[i][0])
            if sid in seen:
                continue
            atr = atr14(bars[:i + 1])
            if not atr or atr <= 0:
                continue
            e = i + 1
            ep = bars[e][1] * (1 - SL)
            new.append({"kind": "setup", "id": sid, "sym": s, "bar_t": bars[i][0],
                        "detected_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "r24": round(bars[i][4] / bars[i - 24][4] - 1, 4), "atr": round(atr, 8),
                        "entry_bar_t": bars[e][0], "entry": round(ep, 8),
                        "stop": round(bars[i][4] + 2 * atr, 8), "target": round(bars[i][4] - 3 * atr, 8),
                        "notional": NOTIONAL,
                        "deadline_bar_t": bars[e][0] + MAXHOLD * 3600000})
            seen.add(sid)

    allsetups = {r["id"]: r for r in rows if r.get("kind") == "setup"}
    for r in new:
        allsetups[r["id"]] = r

    for sid, st in sorted(allsetups.items(), key=lambda kv: kv[1]["bar_t"]):
        if sid in resolved:
            continue
        bars = series.get(st["sym"])
        if not bars:
            continue
        idx = {b[0]: k for k, b in enumerate(bars)}
        e = idx.get(st["entry_bar_t"])
        if e is None:
            continue
        ep = st["entry"]
        stop, tgt = st["stop"], st["target"]
        deadline = bars[e][0] + MAXHOLD * 3600000
        out = None
        last = None
        for j in range(e, len(bars)):
            if bars[j][0] > deadline:
                break
            o, h, l, c = bars[j][1], bars[j][2], bars[j][3], bars[j][4]
            last = j
            if h >= stop:
                out = (j, max(stop, o) * (1 + SL), "stop")
                break
            if l <= tgt:
                out = (j, min(tgt, o) * (1 + SL), "tgt")
                break
        if out is None:
            now = bars[-1][0]
            if now < deadline:
                continue                       # 24h not elapsed yet; stay open
            j = last if last is not None else e
            out = (j, bars[j][4] * (1 + SL), "time")
        j, xp, why = out
        net = (ep - xp) / ep - 2 * FEE
        c0 = closes.get(bars[e][0], [])
        c1 = closes.get(bars[j][0], [])
        mkt = None
        if c0 and c1:
            m = [c1[k] / c0[k] - 1 for k in range(min(len(c0), len(c1))) if c0[k] > 0]
            if m:
                mkt = statistics.median(m)
        done.append({"kind": "resolve", "id": sid, "sym": st["sym"], "exit_bar_t": bars[j][0],
                     "exit": round(xp, 8), "reason": why, "hold": j - e + 1,
                     "net": round(net, 6), "mkt": None if mkt is None else round(mkt, 6),
                     "excess": None if mkt is None else round(net + mkt, 6),
                     "pnl_usd": round(net * NOTIONAL, 4),
                     "resolved_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")})

    # Pending detail: every setup still open, with its deadline and how far price is from stop/target.
    # Recorder only. This is what makes a quiet log legible: it shows the setup is alive and when it must close.
    pending = []
    if not backfill:
        done_ids = set(r["id"] for r in done)
        for sid, st in sorted(allsetups.items(), key=lambda kv: kv[1]["bar_t"]):
            if sid in resolved or sid in done_ids:
                continue
            bars = series.get(st["sym"])
            if not bars:
                continue
            deadline = st.get("deadline_bar_t") or (st["entry_bar_t"] + MAXHOLD * 3600000)
            lastb = bars[-1]
            held = max(0, (lastb[0] - st["entry_bar_t"]) // 3600000 + 1)
            last = lastb[4]
            pending.append({"id": sid, "sym": st["sym"], "entry_bar_t": st["entry_bar_t"],
                            "deadline_utc": iso_ms(deadline), "held_bars": held,
                            "max_hold_bars": MAXHOLD, "last": round(last, 8),
                            "stop": st["stop"], "target": st["target"],
                            "to_stop_pct": round((st["stop"] / last - 1) * 100, 2) if last else None,
                            "to_target_pct": round((last / st["target"] - 1) * 100, 2) if st["target"] else None,
                            "closes_at_latest": "on stop, on target, or at the deadline, whichever comes first"})

    rows = rows + new + done
    if not backfill:
        rows.append({"kind": "run", "ts": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "symbols_ok": len(series), "symbols_err": len(errors),
                     "new_setups": len(new), "resolved": len(done),
                     "n_setups": len(allsetups), "n_resolved": len(set(resolved) | set(r['id'] for r in done)),
                     "open_setups": pending[:20],
                     "errors": errors[:10]})
        os.makedirs(os.path.dirname(DATA) or ".", exist_ok=True)
        with open(DATA, "a") as f:
            for r in new + done + rows[-1:]:
                f.write(json.dumps(r, sort_keys=True) + "\n")

    write_status(rows, pending)
    nres = [r for r in rows if r.get("kind") == "resolve"]
    nset = [r for r in rows if r.get("kind") == "setup"]
    print("setups=%d resolved=%d open=%d symbols_ok=%d errors=%d" %
          (len({r['id'] for r in nset}), len(nres), len({r['id'] for r in nset}) - len(nres),
           len(series), 0 if backfill else len(errors)))
    if nres:
        nets = [r["net"] for r in nres]
        ex = [r["excess"] for r in nres if r.get("excess") is not None]
        print("net mean %+.4f%%  excess mean %+.4f%%  wins %d/%d" %
              (100 * sum(nets) / len(nets), 100 * sum(ex) / len(ex) if ex else 0,
               sum(1 for x in nets if x > 0), len(nets)))


if __name__ == "__main__":
    main()
