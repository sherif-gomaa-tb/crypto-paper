"""Close positions on request — the sell button behind the board.

Every click writes its own file into data/requests/<symbol>.json, and this script runs
once per push and executes *every* request file that is present. Each one closes at the
last closed bar's price with the same slip and fee as any other exit, gets a line in
data/close-done.json (symbol, pnl, why), and its file is deleted once it is handled.

Nothing is lost and nothing runs twice:
  * a request that closes is logged ok=true and its file removed;
  * a request for a position that is no longer open (a second click on the same centre)
    is logged ok=false error=no_position and its file removed — it can never close
    something twice;
  * a request that could not be priced stays in place with its reason in close-done.json,
    so the next run retries it and the keepalive alerts on it after 10 minutes.

Entries, stops, the edge gate and the books are untouched.
"""
import glob
import json
import os
import sys
import time

import engine as E

REQ_DIR = "requests"
LEGACY = "close-request.json"
DONE = "close-done.json"


def now_iso():
    return E.iso(int(time.time() * 1000))


def request_paths():
    paths = sorted(glob.glob(os.path.join(E.D, REQ_DIR, "*.json")))
    legacy = os.path.join(E.D, LEGACY)
    if os.path.exists(legacy):
        paths.append(legacy)
    return paths


def record(rec):
    done = E.load(DONE, [])
    if not isinstance(done, list):
        done = []
    done.append(rec)
    E.save(DONE, done[-400:])
    print(json.dumps(rec, ensure_ascii=False))


def close_one(sym, rid):
    """Returns (record, drop_file). drop_file=False keeps the request for a retry."""
    st = E.load("state.json", None)
    if st is None:
        return dict(id=rid, symbol=sym, ok=False, error="no_state", why="manual", at=now_iso()), False
    pos = (st.get("pos") or {}).get(sym)
    if not pos:
        return dict(id=rid, symbol=sym, ok=False, error="no_position", why="manual", at=now_iso()), True
    try:
        bars = E.candles(sym)
    except Exception as ex:
        return dict(id=rid, symbol=sym, ok=False, error="no_price: %s" % str(ex)[:120], why="manual", at=now_iso()), False
    if not bars:
        return dict(id=rid, symbol=sym, ok=False, error="no_price", why="manual", at=now_iso()), False
    t, raw = bars[-1]["t"], bars[-1]["c"]
    qty, entry = pos["qty"], pos["entry"]
    sell = raw * (1 - E.slip_for(qty * raw, bars, t))
    gross = qty * sell
    pnl = gross * (1 - E.FEE) - qty * entry * (1 + E.FEE)
    st["cash"] += gross * (1 - E.FEE)
    st["log"].append(dict(time=E.iso(t), coin=sym, side="SELL", price=sell, qty=qty,
                          fee=gross * E.FEE, why="manual", pnl=pnl))
    del st["pos"][sym]
    E.save("state.json", st)
    return dict(id=rid, symbol=sym, ok=True, qty=qty, entry=entry, price=sell, pnl=pnl,
                why="manual", bar_t=t, at=now_iso()), True


def main():
    paths = request_paths()
    if not paths:
        print("no close requests")
        return 0
    seen = set()
    left = 0
    for path in paths:
        req = E.load(path, None) or {}
        sym = str(req.get("symbol") or "")
        rid = req.get("id")
        if not sym:
            record(dict(id=rid, symbol=None, ok=False, error="no_symbol", why="manual", at=now_iso()))
            os.remove(path)
            continue
        if sym in seen:
            # two clicks on the same centre in one batch: the first one already handled it
            record(dict(id=rid, symbol=sym, ok=False, error="duplicate_in_batch", why="manual", at=now_iso()))
            os.remove(path)
            continue
        seen.add(sym)
        rec, drop = close_one(sym, rid)
        record(rec)
        if drop:
            os.remove(path)
        else:
            left += 1
    if left:
        print("kept %d request(s) for a retry" % left)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
