"""Strategy 2: DIP BUYING, PAPER ONLY. No keys, no orders. Separate account from engine.py.
Reads closed 1h candles from OKX (public). State in data/dip_state.json, data/dip_summary.json.

Rules (all must be true on a CLOSED 1h candle to buy; fill at NEXT candle open):
  1. Price fell: close is at least 4% below the highest price of the last 24h (was 6%).
  2. Oversold: RSI(14) on 1h closes is 35 or lower (was 30) at some point in the last 3 candles.
  3. Falling has paused: this candle is green (close > open) and closed above the previous close.
  4. Not a crash: the candle itself did not fall more than 10% in one hour.
  5. Cool-down: no new buy in the same coin within 12h of selling it.
Position: 10% of paper equity per coin, one position per coin, at most 10 at once, at most 20 new entries per UTC day.
Exit (checked every candle, stop wins if both hit in one candle):
  stop loss -4% from entry | take profit +3% | time limit 24h (sell at close).
Costs: 0.1% fee + 0.1% slippage per fill. Self-halts at -20% from peak equity.
"""
import os, sys, time
import engine as E

COINS = E.COINS
START_CASH = E.START_CASH
FEE, SLIP = E.FEE, E.SLIP
ALLOC = 0.10            # was 0.20 with max 3; now 10% so up to 10 positions fit
MAX_POS = 10            # was 3
DAILY_CAP = E.DAILY_CAP
DROP = 0.04               # was 0.06; loosened Dec 3 at the owner's request
RSI_MAX = 35              # was 30; loosened Dec 3 at the owner's request
STOP, TP = 0.04, 0.03
MAX_HOURS = 24
COOLDOWN_H = 12
CRASH_BAR = 0.10
MAX_DD = 0.20
H = 3600000
DIP_ENTRIES_ENABLED = False   # owner decision 2026-12-06: no new dip entries; open positions keep their normal exits
DISABLE_NOTE = "dip entries disabled by owner 2026-12-06"

def rsi(closes, n=14):
    if len(closes) < n + 1: return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)

def equity(st, px): return st["cash"] + sum(p["qty"] * px[c] for c, p in st["pos"].items())


def contributed(st):
    """Money actually put into this book: starting cash plus every transfer in, minus every transfer out.
    A transfer moves capital between books, so it is not profit and not a loss."""
    c = float(st.get("start_cash") or START_CASH)
    for e in st.get("capital_events") or []:
        a = float(e.get("amount") or 0)
        if e.get("action") == "transfer_in":
            c += a
        elif e.get("action") == "transfer_out":
            c -= a
    return c


def transfer_totals(st):
    """Total moved in and out of this book, so a transfer is never counted as profit or as a loss."""
    ins = sum(float(e.get("amount") or 0) for e in (st.get("capital_events") or []) if e.get("action") == "transfer_in")
    outs = sum(float(e.get("amount") or 0) for e in (st.get("capital_events") or []) if e.get("action") == "transfer_out")
    return ins, outs


def book_status(st, eq):
    """Distinguish a book whose capital was moved out from one that lost everything.
    Returns (status, arabic label or None, date of the transfer or None)."""
    outs = [e for e in (st.get("capital_events") or []) if e.get("action") == "transfer_out"]
    if eq <= 0 and outs:
        return "capital_moved", "رأس المال اتحول للكتاب الرئيسي", outs[-1].get("date")
    if eq <= 0:
        return "wiped_out", "خسر رأس المال بالكامل", None
    if st.get("halted"):
        return "stopped", None, None
    return "running", None, None

def step(st, series, t, allow_new=True):
    for _c, _bars in series.items():
        if _bars and _bars[-1]["t"] > t:
            raise SystemExit("bar-order violation: step(%s) given %s bar at %s" % (E.iso(t), _c, E.iso(_bars[-1]["t"])))
    px = {}
    if not DIP_ENTRIES_ENABLED and not any(e.get("why") == DISABLE_NOTE for e in st.setdefault("events", [])):
        st["events"].append(dict(time=E.iso(t), why=DISABLE_NOTE))
    for c, bars in series.items():
        b = next((x for x in bars if x["t"] == t), None)
        if not b: continue
        px[c] = b["c"]
        if c in st["pending"]:
            if DIP_ENTRIES_ENABLED and len(st["pos"]) < MAX_POS:
                spend = min(st["cash"], ALLOC * equity(st, st["last"])) / (1 + FEE)
                spend = min(spend, E.MAX_PART * E.liq(bars, b["t"]))      # realism guard for thin coins
                fill = b["o"] * (1 + E.slip_for(spend, bars, b["t"]))
                if spend > START_CASH * 0.001:
                    qty = spend / fill
                    st["cash"] -= spend * (1 + FEE)
                    st["pos"][c] = dict(qty=qty, entry=fill, t=b["t"])
                    st["log"].append(dict(time=E.iso(b["t"]), coin=c, side="BUY", price=fill, qty=qty, fee=spend * FEE, why="dip", panel=E.panel_for(c)))
            del st["pending"][c]
        p = st["pos"].get(c)
        if p and b["t"] >= p["t"]:      # entry bar included, same reason as engine.py: the fill was at that bar's open
            stop, tp = p["entry"] * (1 - STOP), p["entry"] * (1 + TP)
            xp = why = None
            same = b["t"] == p["t"]
            if b["l"] <= stop: xp, why = (stop if same else min(stop, b["o"])), "stop"
            elif b["h"] >= tp: xp, why = (tp if same else max(tp, b["o"])), "target"
            elif b["t"] - p["t"] >= MAX_HOURS * H: xp, why = b["c"], "time"
            if xp:
                sell = xp * (1 - E.slip_for(p["qty"] * xp, bars, b["t"])); gross = p["qty"] * sell
                st["cash"] += gross * (1 - FEE)
                st["log"].append(dict(time=E.iso(b["t"]), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why=why,
                                      pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
                st["cool"][c] = b["t"]
                del st["pos"][c]
        if allow_new and DIP_ENTRIES_ENABLED and c not in st["pos"] and c not in st["pending"] and not st["halted"] and len(st["pos"]) + len(st["pending"]) < MAX_POS and E.entries_today(st, t) < DAILY_CAP:
            hist = [x for x in bars if x["t"] <= t]
            if len(hist) >= 40 and t - st["cool"].get(c, 0) >= COOLDOWN_H * H:
                last24 = hist[-25:-1]; hi = max(x["h"] for x in last24); prev = hist[-2]
                closes = [x["c"] for x in hist]
                r3 = [rsi(closes[:len(closes) - k]) for k in range(3)]
                if (not (E.GATED and E.panel_for(c) == "SELL") and not E.avoid("dip", c) and b["c"] <= hi * (1 - DROP) and any(r is not None and r <= RSI_MAX for r in r3)
                        and b["c"] > b["o"] and b["c"] > prev["c"] and b["c"] >= prev["c"] * (1 - 0) and (b["o"] / b["c"] - 1) > -CRASH_BAR):
                    st["pending"][c] = b["t"]
    E.guard_missing(st, px, t, st["cool"])
    st["last"].update(px)
    eq = equity(st, st["last"]); st["peak_equity"] = max(st["peak_equity"], eq)
    if eq < st["peak_equity"] * (1 - MAX_DD): st["halted"] = True
    return eq

def run(series=None, name="dip_state.json", write=True, summary_name="dip_summary.json"):
    series = series or E.fetch_all(COINS)
    if write: E.maybe_restart([name], [summary_name], START_CASH)
    st = E.load(name, None); first = st is None
    ts = sorted({b["t"] for bars in series.values() for b in bars})
    if first:
        base = E.load("state.json", {}).get("bench_start") or {c: [b for b in bars if b["t"] == ts[-1]][0]["c"] for c, bars in series.items()}
        st = dict(cash=START_CASH, pos={}, pending={}, last={}, cool={}, log=[], halted=False, peak_equity=START_CASH,
                  started=E.iso(ts[-1]), done_t=ts[-1], bench_start=base, curve=[], start_cash=START_CASH)
        new = []
    else:
        new = [t for t in ts if t > st["done_t"]]
    latest = ts[-1]
    prev = st["done_t"]
    if len(new) > 1:
        print("BACKFILL", len(new), "bars", E.iso(new[0]), "to", E.iso(new[-1]), "- new entries only on the newest closed bar", E.iso(latest))
    for t in new:
        if t <= prev:
            raise SystemExit("bar-order violation: %s after %s" % (E.iso(t), E.iso(prev)))
        if t - prev > 3600000:
            print("WARN gap of", (t - prev) // 3600000, "hours before", E.iso(t))
        prev = t
        eq = step(st, {c: [x for x in bars if x["t"] <= t] for c, bars in series.items()}, t, allow_new=(t == latest))
        hold = START_CASH * sum(st["last"][c] / st["bench_start"][c] for c in st["bench_start"] if c in st["last"]) / len(st["bench_start"])
        st["curve"].append(dict(time=E.iso(t), equity=round(eq, 4), hold=round(hold, 4)))
        st["done_t"] = t
    if write:
        st["curve"] = st["curve"][-2000:]
        E.save(name, st)
        eq = equity(st, st["last"]) if st["last"] else START_CASH
        contrib = contributed(st)
        status, label, moved_on = book_status(st, eq)
        E.save(summary_name, dict(updated=E.iso(int(time.time() * 1000)), mode="PAPER ONLY", strategy="dip", started=st["started"],
               equity=round(eq, 4), start_cash=START_CASH, contributed_capital=round(contrib, 4),
               pnl_pct=(None if status == "capital_moved" else round((eq / START_CASH - 1) * 100, 2)),
               pnl_pct_since_start=(None if (transfer_totals(st)[1] > 0 or contrib <= 0) else round((eq / contrib - 1) * 100, 2)),
               pnl_pct_lifetime=round((eq + transfer_totals(st)[1] - transfer_totals(st)[0] - START_CASH) / START_CASH * 100, 2),
               capital_transferred_out=round(transfer_totals(st)[1], 4),
               status=status, status_label=label, capital_moved_on=moved_on,
               deployed_pct=round(sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items()) / eq * 100, 1) if eq else 0.0,
               capital_events=st.get("capital_events", []), halted=st["halted"],
               open_positions=st["pos"], trades=st["log"][-100:], curve=st["curve"], bars_processed=len(new),
               # real counters over the whole log; "trades" above is only a display window
               closed_trades_total=sum(1 for x in st["log"] if x["side"] == "SELL"),
               closed_wins_total=sum(1 for x in st["log"] if x["side"] == "SELL" and (x.get("pnl") or 0) > 0),
               closed_trades_epoch=sum(1 for x in st["log"] if x["side"] == "SELL"),
               closed_wins_epoch=sum(1 for x in st["log"] if x["side"] == "SELL" and (x.get("pnl") or 0) > 0)))
    return st

if __name__ == "__main__":
    if os.path.exists(os.path.join(E.D, "HALT")):
        print("HALT file present: not trading"); sys.exit(0)
    s = run()
    print("dip equity", round(equity(s, s["last"]), 4), "open", list(s["pos"]), "trades", len(s["log"]), "halted", s["halted"])
