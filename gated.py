"""GATED books (PAPER ONLY): same rules, sizing and costs as engine.py / dip.py, but an entry is skipped when the advisor panel
says SELL for that coin (panel_now.json). Separate state (state_g.json, dip_g_state.json). Compare with the ungated books."""
import os, sys
import engine as E, dip as D

if __name__ == "__main__":
    if os.path.exists(os.path.join(E.D, "HALT")):
        print("HALT file present: not trading"); sys.exit(0)
    E.GATED = True
    s = E.run(state_name="state_g.json", summary_name="summary_g.json")
    print("gated breakout equity", round(E.equity(s, s["last"]), 2), "open", list(s["pos"]), "trades", len(s["log"]))
    s = D.run(name="dip_g_state.json", summary_name="dip_g_summary.json")
    print("gated dip equity", round(D.equity(s, s["last"]), 2), "open", list(s["pos"]), "trades", len(s["log"]))
    E.portfolio_guard()
