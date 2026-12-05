"""Universe builder (PAPER ONLY, public data). Picks the most liquid OKX spot USDT pairs for the paper strategies.
Rules: quote USDT, 24h turnover >= FLOOR_USDT (so paper fills are realistic), not a stablecoin / wrapped / leveraged token,
top TOP_N by turnover. Membership is sticky: a coin stays unless its turnover falls under HALF the floor, and coins with
open paper positions or pending entries are always kept. The original 3 coins always stay (benchmark continuity).
Recomputed at most once per 24h. Writes data/universe.json."""
import os, sys, json, time
import engine as E

TOP_N = 100
FLOOR_USDT = 1_100_000
STABLE = {"USDC", "USDT", "DAI", "TUSD", "FDUSD", "USDE", "PYUSD", "USDD", "USDP", "EURT", "EUR", "GUSD", "USDG", "XUSD", "UST", "USTC", "BUSD", "RLUSD", "XAUT", "PAXG", "USD1", "USDS", "BFUSD"}
WRAPPED = {"WBTC", "WETH", "STETH", "WSTETH", "WBETH", "BETH", "CBBTC", "CBETH", "RETH", "METH", "SUSDE", "WEETH", "EZETH", "RSETH"}

def bad(base):
    return (base.startswith("X") and len(base) >= 4) or base in STABLE or base in WRAPPED or (base.endswith(("3L", "3S", "5L", "5S")) and len(base) > 3)

def main(force=False):
    p = os.path.join(E.D, "universe.json"); prev = E.load("universe.json", None)
    if prev and not force and time.time() - prev.get("ts", 0) < 24 * 3600 and prev.get("top_n") == TOP_N and prev.get("floor_usdt") == FLOOR_USDT:
        print("universe fresh:", len(prev["coins"]), "coins"); return
    j = E.get("https://www.okx.com/api/v5/market/tickers?instType=SPOT")
    vol = {}
    for r in j["data"]:
        iid = r["instId"]
        if not iid.endswith("-USDT"): continue
        base = iid[:-5]
        if bad(base): continue
        try: vol[iid] = float(r["volCcy24h"])   # volCcy24h on spot = turnover in quote (USDT)
        except Exception: continue
    ranked = sorted(vol, key=lambda k: -vol[k])
    coins = [c for c in ranked if vol[c] >= FLOOR_USDT][:TOP_N]
    keep = []
    if prev:
        for c in prev["coins"]:
            if c not in coins and vol.get(c, 0) >= FLOOR_USDT / 2: keep.append(c)
    must = set(E.ORIG_COINS)
    for nm in ("state.json", "dip_state.json", "state_g.json", "dip_g_state.json"):
        st = E.load(nm, None) or {}
        must |= set(st.get("pos", {})) | set(st.get("pending", {}))
    coins = coins + [c for c in keep if c not in coins]
    coins += [c for c in must if c not in coins]
    out = dict(ts=int(time.time()), updated=E.iso(int(time.time() * 1000)), floor_usdt=FLOOR_USDT, top_n=TOP_N,
               coins=coins, turnover_24h_usdt={c: round(vol.get(c, 0)) for c in coins},
               note="PAPER ONLY. Most liquid OKX spot USDT pairs by 24h turnover; stablecoins, wrapped and leveraged tokens excluded.")
    E.save("universe.json", out)
    print("universe:", len(coins), "coins; added", sorted(set(coins) - set((prev or {}).get("coins", []))))

if __name__ == "__main__":
    main(force=bool(os.environ.get("FORCE_UNIVERSE")))
