"""Close one position on request — the single-position sell behind the board button.

Reads data/close-request.json ({symbol, id, at}), closes that one position at the last
closed bar's price with the same slip and fee as any other exit, writes the trade into
the same log, and records the outcome in data/close-done.json. Nothing else changes:
entries, stops, the edge gate and the books stay exactly as they are.
"""
import json
import os
import sys
import time

import engine as E

REQ = "close-request.json"
DONE = "close-done.json"


def now_iso():
    return E.iso(int(time.time() * 1000))


def finish(rec):
    done = E.load(DONE, [])
    if not isinstance(done, list):
        done = []
    done.append(rec)
    E.save(DONE, done[-200:])
    try:
        os.remove(os.path.join(E.D, REQ))
    except FileNotFoundError:
        pass
    print(json.dumps(rec, ensure_ascii=False))


def main():
    req = E.load(REQ, None)
    if not req:
        print("no close-request.json")
        return 0
    sym = str(req.get("symbol") or "")
    rid = req.get("id")
    st = E.load("state.json", None)
    if st is None:
        finish(dict(id=rid, symbol=sym, ok=False, error="no_state", at=now_iso()))
        return 1
    pos = (st.get("pos") or {}).get(sym)
    if not pos:
        finish(dict(id=rid, symbol=sym, ok=False, error="no_position", at=now_iso()))
        return 0
    try:
        bars = E.candles(sym)
    except Exception as ex:
        finish(dict(id=rid, symbol=sym, ok=False, error="no_price: %s" % str(ex)[:120], at=now_iso()))
        return 1
    if not bars:
        finish(dict(id=rid, symbol=sym, ok=False, error="no_price", at=now_iso()))
        return 1
    t, raw = bars[-1]["t"], bars[-1]["c"]
    qty, entry = pos["qty"], pos["entry"]
    sell = raw * (1 - E.slip_for(qty * raw, bars, t))
    gross = qty * sell
    st["cash"] += gross * (1 - E.FEE)
    st["log"].append(dict(time=E.iso(t), coin=sym, side="SELL", price=sell, qty=qty, fee=gross * E.FEE,
                          why="manual", pnl=gross * (1 - E.FEE) - qty * entry * (1 + E.FEE)))
    del st["pos"][sym]
    E.save("state.json", st)
    finish(dict(id=rid, symbol=sym, ok=True, qty=qty, entry=entry, price=sell, bar_t=t, at=now_iso()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
