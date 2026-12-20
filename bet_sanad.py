"""The second bet book: the same model-driven gamble, run on Sanad's crypto equity.

Owner's instruction, 20 Dec 2026, relayed by main: apply the bet agent to Sanad's crypto
balance, 10x in 30 days, as a SECOND isolated book. Sanad's own books are not touched: his
crypto book carries 96 measured trades and is the only real evidence we have.

Differences from the first bet book (bet.py), and only these:
  * the reference is not a constant: it is Sanad's crypto equity read live at the book's first
    bar (tb-cloud-advisors, state/live.json, .markets.crypto.equity), then frozen in this book's
    own state. If it cannot be read, no cycle runs and nothing is written, so the 30-day clock
    never starts on a guessed number.
  * the size is different, so the snapshot the model sees carries the size: the dollar value of
    a slot, each candidate's hard realism cap (one order <= 0.5% of that coin's 24h turnover)
    and what the round trip actually costs at the size it would get. At ~2,000 dollars a slot
    the market-impact term is no longer theoretical.

Everything the model cannot touch is the same and is enforced in code: two slots at 50% each,
hard stop 8%, target 16%, maximum hold 48 hours, one model call per cycle, the same cost model
(engine.slip_for: 0.1% base slippage plus impact), no floor and no daily cap.

ISOLATION. Own state (data/bet_sanad_state.json), own summary, own log, own workflow. Not in
engine.BOOK_FILES, not in EPOCH_BOOKS, so it never reaches portfolio_guard.json,
combined_equity or the learner. tests/test_bet_sanad.py asserts that. Its return must never be
quoted as evidence that anything works: it is a gamble, and the card says so.

Run: python bet_sanad.py --once            one cycle (newest closed bar)
     python bet_sanad.py --once --dry      build the prompt, call the model, print, write nothing
"""
import json
import os
import sys
import urllib.request
import datetime as dt

import engine as E
import bet as B

D = E.D
STATE = "bet_sanad_state.json"
SUMMARY = "bet_sanad_summary.json"
LOG = "bet_sanad_log.jsonl"

# Where the seed comes from: Sanad's own live state, read once, at this book's first bar.
SEED_URL = "https://raw.githubusercontent.com/sherif-gomaa-tb/tb-cloud-advisors/main/state/live.json"
SEED_FIELD = ".markets.crypto.equity"
SEED_TIMEOUT = 30

MULTIPLE = 10.0               # the target: 10x the seeded equity
DAYS = 30
SLOTS = 2
SLOT_FRACTION = 0.50          # of equity per slot, so two filled slots deploy the whole book
HARD_STOP = 0.08
TARGET_PCT = 0.16
MAX_HOURS = 48
CANDIDATES = 10
LOOKBACK = 12

MODEL_BASE = os.environ.get("BET_MODEL_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
MODEL_NAME = os.environ.get("BET_MODEL_NAME", "gemini-3.5-flash-lite")
MODEL_KEY = os.environ.get("BET_MODEL_API_KEY", "")

LABEL = "رهان — هدفه 10× في 30 يوم"
HONEST_NOTE = "هذا الكتاب gamble مقصود: المتوقع أن يصل للصفر أكتر بكتير من وصوله للهدف."


# --------------------------------------------------------------------- the seed
def seed_equity(url=SEED_URL, timeout=SEED_TIMEOUT):
    """Sanad's crypto equity, read live. Returns (equity, error). Never a fallback number."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            live = json.loads(r.read().decode())
        eq = float(live["markets"]["crypto"]["equity"])
        if eq <= 0:
            return None, "seeded equity is not positive: %r" % (eq,)
        return eq, None
    except Exception as ex:  # noqa: BLE001
        return None, "seed read failed: %s" % str(ex)[:200]


# --------------------------------------------------------------------- the prompt
def system_prompt(reference, target, slot_usd):
    return """You are the only decision maker for a paper bet that is meant to be reckless.

This is not advice and no real money is involved. A book of %.2f dollars is trying to reach
%.2f dollars in %d days, which is ten times the money. It is expected to reach zero far more
often than it reaches the target. Your job is to give it the best honest chance, not to look
careful.

Rules you cannot change, all enforced in code after you answer:
- two slots, each 50%% of the book's current equity: about %.0f dollars per slot at today's equity
- hard stop 8%% below the entry, target 16%% above it, maximum hold 48 hours
- costs: 0.1%% fee each side, 0.1%% base slippage, plus market impact that grows with the size of
  the order relative to that coin's 24-hour turnover
- one position per symbol, spot, long only

Size matters at this book's scale, so read these two fields on every candidate:
- max_position_usd: the hard realism cap. One order can never be more than 0.5%% of that coin's
  24-hour turnover. When it is below the slot size, you get a smaller position than you asked
  for, and a 16%% target on a smaller position moves the book less.
- round_trip_cost_pct_at_slot: what the fees, the slippage and the impact cost you, in percent,
  at the size you would actually get. Compare it with the 16%% target before you take a trade.
  A candidate whose round trip costs a large share of the target cannot pay, however good the
  breakout looks.

You decide only this:
- with no open position: enter one symbol, enter two symbols, or stay flat
- with an open position: hold it, or exit it early

Decide only from the snapshot given. Prefer symbols where a breakout has volume behind it and
the round trip is small enough that it does not eat the move. Say plainly when nothing is worth
taking: staying flat is a valid answer and costs nothing.

Answer with JSON only, no prose around it:
{"action": "flat" | "enter" | "hold" | "exit",
 "symbols": ["SYMBOL-USDT", ...],
 "reason": "one to three plain sentences, naming the evidence you used"}""" % (
        reference, target, DAYS, slot_usd)


def slot_usd(eq):
    return max(eq, 0.0) * SLOT_FRACTION / (1 + E.FEE)


def candidates(candles_by_coin, now_t, eq):
    """The ten strongest candidates, each with the size it would actually get and its cost."""
    want = slot_usd(eq)
    rows = []
    for coin, bars in candles_by_coin.items():
        bars = [b for b in bars if b["t"] <= now_t]
        if len(bars) < 40:
            continue
        b = bars[-1]
        hist = bars[-LOOKBACK - 1:-1]
        if len(hist) < LOOKBACK:
            continue
        hi = max(x["h"] for x in hist)
        avg = sum(x["v"] for x in hist) / LOOKBACK
        vol20 = sum(x["v"] for x in bars[-21:-1]) / 20 if len(bars) > 21 else avg
        ret24 = (b["c"] / bars[-25]["c"] - 1) * 100 if len(bars) > 25 else 0.0
        ret1 = (b["c"] / bars[-2]["c"] - 1) * 100 if len(bars) > 2 else 0.0
        relvol = (b["v"] / vol20) if vol20 else 0.0
        rng = (b["h"] - b["l"]) / b["c"] * 100 if b["c"] else 0.0
        turnover = E.liq(bars, now_t)
        cap = E.MAX_PART * turnover
        effective = min(want, cap)
        slip = E.slip_for(effective, bars, now_t)
        rows.append(dict(
            symbol=coin, last=round(b["c"], 8), ret_1bar_pct=round(ret1, 2),
            ret_24bar_pct=round(ret24, 2), rel_volume=round(relvol, 2),
            bar_range_pct=round(rng, 2), above_12bar_high=bool(b["c"] > hi),
            distance_to_12bar_high_pct=round((b["c"] / hi - 1) * 100, 2),
            turnover_usd_24h=round(turnover, 0),
            max_position_usd=round(cap, 0),
            effective_slot_usd=round(effective, 0),
            round_trip_cost_pct_at_slot=round((2 * E.FEE + 2 * slip) * 100, 3)))
    rows.sort(key=lambda r: (r["above_12bar_high"], r["rel_volume"], r["ret_24bar_pct"]), reverse=True)
    return rows[:CANDIDATES]


def build_prompt(state, rows, now_t, days_left):
    eq = equity(state, state.get("last") or {})
    pos = [dict(symbol=c, entry=round(p["entry"], 8), hours_held=round((now_t - p["t"]) / 3600000.0, 1),
                size_usd=round(p["qty"] * p["entry"], 2),
                pnl_pct=round((state["last"].get(c, p["entry"]) / p["entry"] - 1) * 100, 2),
                stop=round(p["entry"] * (1 - HARD_STOP), 8), target=round(p["entry"] * (1 + TARGET_PCT), 8))
           for c, p in state["pos"].items()]
    ref = state["reference"]
    body = {
        "book_equity_usd": round(eq, 2),
        "reference_usd": round(ref, 2),
        "target_usd": round(ref * MULTIPLE, 2),
        "days_left": days_left,
        "slots": {"count": SLOTS, "fraction_of_equity_each": SLOT_FRACTION,
                  "slot_size_usd": round(slot_usd(eq), 0)},
        "open_positions": pos,
        "candidates": rows,
        "note": ("bar_range_pct is the bar's high-low range as a percent of its close, used as a spread proxy; "
                 "there is no order book here. max_position_usd is the realism cap, effective_slot_usd is the "
                 "size you would actually get, round_trip_cost_pct_at_slot is what the round trip costs there."),
    }
    return "Snapshot (JSON):\n" + json.dumps(body, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------- the book
def equity(state, px):
    return state["cash"] + sum(p["qty"] * px.get(c, p["entry"]) for c, p in state["pos"].items())


def load_state(now_t, reference):
    p = os.path.join(D, STATE)
    if os.path.exists(p):
        return json.load(open(p))
    return dict(cash=reference, pos={}, last={}, log=[], pending={}, started=E.iso(now_t),
                done_t=None, peak=reference, curve=[], model_failures=0, cycles=0,
                reference=reference, target=reference * MULTIPLE,
                seed=dict(equity=reference, source=SEED_URL, field=SEED_FIELD, at=E.iso(now_t)))


def exit_position(state, coin, price, why, t, bars):
    p = state["pos"][coin]
    sell = price * (1 - E.slip_for(p["qty"] * price, bars, t))
    gross = p["qty"] * sell
    state["cash"] += gross * (1 - E.FEE)
    pnl = gross * (1 - E.FEE) - p["qty"] * p["entry"] * (1 + E.FEE)
    state["log"].append(dict(time=E.iso(t), coin=coin, side="SELL", price=sell, qty=p["qty"],
                             fee=gross * E.FEE, why=why, pnl=pnl))
    del state["pos"][coin]
    return pnl


def enter_position(state, coin, price, t, bars, px):
    eq = equity(state, px)
    spend = min(state["cash"], SLOT_FRACTION * eq) / (1 + E.FEE)
    spend = min(spend, E.MAX_PART * E.liq(bars, t))
    fill = price * (1 + E.slip_for(spend, bars, t))
    if spend <= 0 or fill <= 0:
        return None
    qty = spend / fill
    state["cash"] -= spend * (1 + E.FEE)
    state["pos"][coin] = dict(qty=qty, entry=fill, t=t, peak=fill)
    state["log"].append(dict(time=E.iso(t), coin=coin, side="BUY", price=fill, qty=qty,
                             fee=spend * E.FEE, why="model"))
    return spend


def run_once(dry=False):
    if not MODEL_KEY:
        print("BET_MODEL_API_KEY is not set: no cycle, nothing written")
        return 1
    candles_by_coin = E.fetch_all(E.COINS)
    if not candles_by_coin:
        print("no candles")
        return 1
    newest = max(b["t"] for bars in candles_by_coin.values() for b in bars)
    have_state = os.path.exists(os.path.join(D, STATE))
    reference = None
    seed_err = None
    if have_state:
        reference = json.load(open(os.path.join(D, STATE))).get("reference")
    if not have_state or not reference:
        reference, seed_err = seed_equity()
        if reference is None:
            # No seed, no book: a guessed starting balance would make every later number wrong.
            print(json.dumps(dict(seed_error=seed_err, wrote=False), ensure_ascii=False))
            return 1
    state = load_state(newest, reference)
    if state.get("done_t") == newest and not dry:
        print("bar %s already processed" % E.iso(newest))
        return 0
    started = dt.datetime.strptime(state["started"], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
    days_left = max(0, DAYS - int((newest - int(started.timestamp() * 1000)) / 86400000))
    px = {c: bars[-1]["c"] for c, bars in candles_by_coin.items() if bars}

    forced = []
    for coin in list(state["pos"]):
        bars = candles_by_coin.get(coin)
        if not bars:
            continue
        p = state["pos"][coin]
        last = px[coin]
        p["peak"] = max(p["peak"], last)
        if last <= p["entry"] * (1 - HARD_STOP):
            forced.append((coin, last, "stop"))
        elif last >= p["entry"] * (1 + TARGET_PCT):
            forced.append((coin, last, "target"))
        elif newest - p["t"] >= MAX_HOURS * 3600000:
            forced.append((coin, last, "time"))

    eq_now = equity(state, state["last"] or px)
    rows = candidates(candles_by_coin, newest, eq_now)
    system = system_prompt(reference, reference * MULTIPLE, slot_usd(eq_now))
    user = build_prompt(state, rows, newest, days_left)
    text, err = B.call_model(system, user)
    decision, perr = B.parse_decision(text)

    actions = []
    if not dry:
        for coin, price, why in forced:
            pnl = exit_position(state, coin, price, why, newest, candles_by_coin[coin])
            actions.append(dict(kind="forced_exit", coin=coin, why=why, pnl=round(pnl, 4)))
        if err is None and decision["action"] == "exit":
            for coin in list(state["pos"]):
                if coin in candles_by_coin:
                    pnl = exit_position(state, coin, px[coin], "model_exit", newest, candles_by_coin[coin])
                    actions.append(dict(kind="model_exit", coin=coin, pnl=round(pnl, 4)))
        elif err is None and decision["action"] == "enter":
            for coin in decision["symbols"]:
                if coin in state["pos"] or coin not in candles_by_coin:
                    continue
                if len(state["pos"]) >= SLOTS:
                    actions.append(dict(kind="skipped", coin=coin, why="no free slot"))
                    continue
                spend = enter_position(state, coin, px[coin], newest, candles_by_coin[coin], px)
                if spend:
                    actions.append(dict(kind="enter", coin=coin, spend=round(spend, 4)))

        state["last"].update(px)
        eq = equity(state, state["last"])
        state["peak"] = max(state.get("peak") or reference, eq)
        state["curve"].append(dict(t=newest, eq=round(eq, 4)))
        state["done_t"] = newest
        state["cycles"] = state.get("cycles", 0) + 1
        if err:
            state["model_failures"] = state.get("model_failures", 0) + 1
        os.makedirs(D, exist_ok=True)
        E.write_json(os.path.join(D, STATE), state, indent=1)
        with open(os.path.join(D, LOG), "a") as fh:
            fh.write(json.dumps(dict(
                ts=E.iso(newest), bar=newest, prompt=user, system=system,
                model=MODEL_NAME, model_error=err, raw=text, parse_error=perr,
                decision=decision, actions=actions, equity=round(eq, 4),
                reference=round(reference, 2), slot_size_usd=round(slot_usd(eq), 0),
                cash=round(state["cash"], 4), open_positions=list(state["pos"])), ensure_ascii=False) + "\n")
        E.write_json(os.path.join(D, SUMMARY), dict(
            equity=round(eq, 4), reference=round(reference, 2), target=round(reference * MULTIPLE, 2),
            multiple=round(eq / reference, 4) if reference else None,
            started=state["started"], done_t=newest, days_left=days_left, cycles=state["cycles"],
            model_failures=state.get("model_failures", 0), open_positions=list(state["pos"]),
            closed_trades=sum(1 for x in state["log"] if x["side"] == "SELL"),
            seed=state.get("seed"), label=LABEL, honest_note=HONEST_NOTE,
            isolated="not in combined_equity, BOOK_FILES, the guard or the learner"), indent=1)

    out = dict(dry=dry, bar=E.iso(newest), reference=round(reference, 2),
               target=round(reference * MULTIPLE, 2), days_left=days_left, model_error=err,
               decision=decision, forced=forced, actions=actions,
               equity=round(equity(state, state["last"] or px), 4),
               slot_size_usd=round(slot_usd(eq_now), 0),
               open_positions=list(state["pos"]), prompt=user)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    dry = "--dry" in sys.argv
    sys.exit(run_once(dry=dry))
