"""Writes data/panel_now.json: the advisor panel's action per coin for the last finished UTC day. PAPER ONLY, read-only
advice used by the gated books (gated.py) and to label every entry of the other books. Runs before the engine."""
import time
import engine as E
import advisors_log as L

def main():
    hist = {}
    for s in L.SYMS:
        try: hist[s] = L.fetch_daily(s)
        except Exception as ex: print("panel skip", s, ex)
    if "BTC" not in hist: print("no BTC data, panel_now unchanged"); return
    d = hist["BTC"][-1]["date"]
    rows = L.day_rows(hist, d)
    E.save("panel_now.json", dict(date=d, updated=E.iso(int(time.time() * 1000)),
           panel={r["coin"]: dict(action=r["panel"]["action"], net=r["panel"]["net"], agree=r["panel"]["agree"], votes=r["panel"]["votes"]) for r in rows}))
    from collections import Counter
    print("panel_now", d, dict(Counter(r["panel"]["action"] for r in rows)))

if __name__ == "__main__":
    main()
